"""Prepare a fresh offline reader. Never inspect a live trial or start a service."""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
from pathlib import Path
from time import time_ns
from types import ModuleType

SCRIPT = Path(__file__).absolute()
BOOTSTRAP = "dfd508e4e5b90fdeeedd655bf9de48c4254e4cd35c3f26e3fc51e9d648b0b12a"


def _check(ok: bool) -> None:
    if not ok:
        raise ValueError("offline comparison precondition")


def _prepare(revision: str) -> Path:
    _check(sys.platform == "win32" and bool(sys.flags.isolated and sys.flags.no_site
                                           and sys.dont_write_bytecode))
    _check(re.fullmatch("[0-9a-f]{40}", revision) is not None)
    path = SCRIPT.with_name("windows_forward.py")
    _check(not os.path.lexists(path.parent/"__pycache__") and path.stat().st_size < 32768)
    _check(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == BOOTSTRAP)
    spec = importlib.util.spec_from_file_location("_comparison_verifier", path)
    if spec is None or spec.loader is None:
        raise ValueError("missing verifier")
    forward: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(forward)
    guard = forward._bootstrap()
    checkout = SCRIPT.parents[2]
    _check(checkout.parent == guard._profile() and SCRIPT ==
           checkout/"backend/scripts/windows_comparison.py")
    _check(re.fullmatch("Study-[0-9a-f]{32}", checkout.name) is not None)
    forward._plain(checkout/".git", directory=True)
    guard._verify(checkout, revision, prepared=False)
    _check(shutil.disk_usage(checkout).free >= 2*1024**3)
    forward._plain(checkout.parent/"Horizon-Offline-C", directory=True)
    # Reuse only environment preparation. No writer lease, preflight or launch.
    print("Preparing offline research only. No paper session will start.", flush=True)
    forward._prepare(checkout, revision, guard)
    return checkout


def _offline(event: str, args: tuple[object, ...]) -> None:
    if event.startswith(("socket.", "subprocess.", "os.system", "os.startfile", "os.spawn")):
        raise PermissionError("offline replay only")


def _progress(count: int) -> None:
    print(f"Checked {count} observations. Final checks pending.", flush=True)


def _run(checkout: Path) -> dict[str, object]:
    from app.horizons.report import OUTPUT, TEMPLATE, compare, render
    from app.horizons.stationary import FOLDER
    from scripts.windows_forward import _plain

    # Cache the verified template before replay. Never publish to a replaced folder.
    logs = checkout/"logs"
    folders = {d: _plain(d, directory=True) for d in (*reversed(logs.parents), logs)}
    _plain(TEMPLATE)
    template = TEMPLATE.read_text("utf-8")
    report = compare(checkout.parent/FOLDER, time_ns()//1_000_000, _progress)
    raw = render(report, template)
    for path, stamp in folders.items():
        _check(os.path.samestat(stamp, _plain(path, directory=True)))
    _check(not any(logs.iterdir()))
    with (logs/OUTPUT).open("xb") as file:
        _check(file.write(raw) == len(raw))
    return dict(status="verified", samples=report["samples"], eligible=report["eligible"],
                missed=report["missed"], longest_clean_s=report["longest_clean_s"],
                scored=[[[h["seconds"], *[f["scored"] for f in h["forecasts"]]]
                         for h in p["horizons"]] for p in report["profiles"]])


def main() -> int:
    stage = "checkout_or_setup"
    try:
        _check(len(sys.argv) == 2)
        checkout = _prepare(sys.argv[1])
        stage = "offline_replay_or_report"
        sys.addaudithook(_offline)
        backend = checkout/"backend"
        sys.path.extend([str(backend), str(backend/".venv/Lib/site-packages")])
        print("Checking the detached copy. No simulation will start.", flush=True)
        result = _run(checkout)
        print("Open logs/Horizon-Comparison.html in this study checkout. Keep it private.")
    except (Exception, SystemExit, KeyboardInterrupt):
        print("Offline comparison stopped. Keep all files. Discard any partial report.")
        result = dict(status="blocked", stage=stage)
    print(json.dumps(dict(scope="m13_offline_comparison", restart_authorised=False,
                          credit=0, **result), separators=(",", ":")), flush=True)
    return 0 if result["status"] == "verified" else 2


if __name__ == "__main__":
    raise SystemExit(main())
