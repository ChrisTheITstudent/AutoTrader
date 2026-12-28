"""One explicit offline study. The standalone HTML and its data stay on the owner PC."""

import base64
import hashlib
import json
import re
from pathlib import Path

from app.watch_replay.comparison import Comparison
from app.watch_replay.evidence import load
from app.watch_replay.ledger import Row


def render(report: Row) -> bytes:
    template = Path(__file__).with_name("report.html").read_text("utf-8")
    charset = '<meta charset="utf-8">'
    if template.count("__REPORT__") != 1 or template.count(charset) != 1:
        raise ValueError("invalid report template")

    def permit(tag: str) -> str:
        section, = re.findall(f"<{tag}>(.*?)</{tag}>", template, re.DOTALL)
        digest = base64.b64encode(hashlib.sha256(section.encode()).digest()).decode("ascii")
        return f"{tag}-src 'sha256-{digest}'"

    policy = "; ".join(["default-src 'none'", "base-uri 'none'", "form-action 'none'",
                        "connect-src 'none'", permit("script"), permit("style")])
    csp = f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
    inert = json.dumps(report, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    inert = inert.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return template.replace(charset, charset+"\n"+csp).replace("__REPORT__", inert).encode()


def compare(recording: Path) -> Row:
    summary, frames = load(recording)
    comparison = Comparison(summary["start_ms"])
    for frame in frames:
        comparison.step(frame)
    return comparison.finish(summary)


def aggregate(report: Row) -> Row:
    evidence = report["evidence"]
    profiles: Row = {}
    for profile in report["profiles"]:
        accounts = {}
        for account in profile["accounts"]:
            summary = account["summary"]
            accounts[account["id"]] = dict(
                buys=sum(t["side"] == "buy" for t in account["trades"]),
                sells=summary["closed"], net_aud=summary["net_aud"],
                fees_aud=summary["fees_aud"], comparable=summary["comparable"],
            )
        profiles[profile["name"]] = accounts
    return dict(scope="m13_private_comparison", status=evidence["status"],
                samples=evidence["samples"], eligible=evidence["eligible"], credit=0,
                profiles=profiles)


def run(recording: Path, output: Path) -> Row:
    if recording.resolve() in output.resolve().parents:
        raise ValueError("keep the recording separate")
    result = compare(recording)
    summary = aggregate(result)
    data = render(result)
    with output.open("xb") as stream:
        if stream.write(data) != len(data):
            raise OSError("incomplete report")
    return summary
