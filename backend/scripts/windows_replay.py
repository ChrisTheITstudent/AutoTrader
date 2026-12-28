"""Local comparison of one finished Market watch run. Never start a collector."""

import hashlib
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

SCRIPT = Path(__file__).absolute()
ORIGINAL = "5e44a19f92cd45768534dff4a4ea36e32bdc202b"
MARKER = "AutoTrader-M13-Windows-Observation.once"
GUARD_SHA256 = "e01f6482b021ff5bda3a957a29f98af38fe4a62e9cfacee445200e10ec8731db"
ACCOUNTS = {
    "cash",
    "btc",
    "eth",
    "momentum",
    "mean",
    "reversal",
    "logistic",
    "ridge",
    "forest",
    "ensemble",
    "consensus",
    "adaptive",
}
FLAGS = ("-I", "-B", "-S")
CHILD = """
import sys
from pathlib import Path
base = Path.cwd()
sys.path.extend([str(base), str(base / '.venv/Lib/site-packages')])
from scripts.windows_replay import _compare
_compare(base.parent)
"""


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("unverified local comparison")


def _plain(path: Path, *, folder: bool = False) -> os.stat_result:
    info = path.lstat()
    _require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    _require(
        stat.S_ISDIR(info.st_mode)
        if folder
        else (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    )
    return info


def _bootstrap() -> ModuleType:
    """Pin the original checkout guard before importing any repository code."""
    _require(sys.platform == "win32" and sys.pycache_prefix is None)
    for directory in reversed(SCRIPT.parents):
        _plain(directory, folder=True)
    _plain(SCRIPT)
    path = SCRIPT.with_name("windows_observer.py")
    _require(_plain(path).st_size <= 32_768 and not os.path.lexists(path.parent / "__pycache__"))
    _require(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == GUARD_SHA256)
    spec = importlib.util.spec_from_file_location("_verified_guard", path)
    if not spec or not spec.loader:
        raise ValueError("missing guard")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    return guard


def _recording(local: Path) -> tuple[Path, bytes, bytes]:
    """Read only the original marker and bounded metadata during discovery."""
    marker = local / MARKER
    _require(0 < _plain(marker).st_size <= 96)
    claim = marker.read_bytes()
    stamp = re.fullmatch(ORIGINAL.encode() + rb" [1-9][0-9]{0,19} ([1-9][0-9]{0,19})\n", claim)
    if not stamp:
        raise ValueError("unknown observation")
    found = []
    for item in local.iterdir():
        if re.fullmatch("M13-[0-9a-f]{32}", item.name):
            path = item / "logs/market-watch"
            try:
                for folder in (item, item / "logs", path):
                    _plain(folder, folder=True)
            except FileNotFoundError:
                continue  # An earlier isolated setup never reached recording.
            found.append(path)
    if len(found) != 1:
        raise ValueError("missing or ambiguous observation")
    root = found[0]
    _require({p.name for p in root.iterdir()} == {"public.db", "samples.ndjson", "result.json"})
    for name in ("public.db", "samples.ndjson", "result.json"):
        _require(_plain(root / name).st_size > 0)
    with (root / "result.json").open("rb") as stream:
        data = stream.read(2049)
    _require(len(data) <= 2048)
    result = json.loads(data)
    _require(
        result["scope"] == "m13_price_observation"
        and result["revision"] == ORIGINAL
        and result["status"] in ("complete", "stopped")
        and result["local_reopen_verified"] is True
        and type(result["samples"]) is int
        and 0 < result["samples"] <= 900
    )
    with (root / "samples.ndjson").open("rb") as stream:
        header = json.loads(stream.readline(32_768))
    _require(
        header["revision"] == ORIGINAL
        and type(header["start_ms"]) is int
        and 0 <= header["start_ms"] - int(stamp[1]) // 1_000_000 < 1_800_000
    )
    return root, claim, data


def _safe(report: dict[str, Any], receipt: bytes) -> str:
    """Never echo paths, source values, model inputs or exception text."""
    result = json.loads(receipt)
    _require(set(report) == {"scope", "status", "samples", "eligible", "credit", "profiles"})
    _require(
        report["scope"] == "m13_private_comparison"
        and report["status"] == result["status"] in ("complete", "stopped")
        and report["samples"] == result["samples"]
        and all(type(report[k]) is int for k in ("samples", "eligible", "credit"))
        and 0 < report["samples"] <= 900
        and 0 <= report["eligible"] <= report["samples"]
        and report["credit"] == 0
        and set(report["profiles"]) == {"Baseline", "Stress"}
    )
    decimal = r"[0-9]{1,24}(?:\.[0-9]{1,160})?"
    for accounts in report["profiles"].values():
        _require(set(accounts) == ACCOUNTS)
        for account in accounts.values():
            _require(set(account) == {"buys", "sells", "net_aud", "fees_aud", "comparable"})
            _require(
                all(
                    type(account[k]) is int and 0 <= account[k] <= 100_000
                    for k in ("buys", "sells")
                )
                and type(account["comparable"]) is bool
            )
            net = account["net_aud"]
            _require(re.fullmatch(decimal, account["fees_aud"]) is not None)
            _require(
                (net is None and not account["comparable"])
                or isinstance(net, str)
                and re.fullmatch("-?" + decimal, net) is not None
            )
    return json.dumps(report, allow_nan=False, separators=(",", ":"))


def _offline(event: str, args: tuple[Any, ...], output: Path, uri: str) -> None:
    # Guard against accidental I/O in the reviewed reader, not hostile native code.
    if (
        event.startswith(("socket.", "subprocess.", "os.startfile"))
        or event
        in {
            "os.system",
            "os.exec",
            "os.posix_spawn",
            "os.mkdir",
            "os.rmdir",
            "os.remove",
            "os.rename",
            "os.truncate",
            "os.link",
            "os.symlink",
            "os.utime",
            "os.chmod",
            "os.chown",
        }
        or event == "sqlite3.connect"
        and args[0] != uri
    ):
        raise PermissionError("offline comparison")
    if event == "open" and args[2] & (
        os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_RDWR | os.O_APPEND
    ):
        _require(args[0] == str(output) and bool(args[2] & os.O_EXCL))


def _compare(root: Path) -> None:
    source, claim, data = _recording(root.parent)
    output = root / "logs/comparison.html"
    _plain(output.parent, folder=True)
    _require(not os.path.lexists(output))
    uri = (source / "public.db").as_uri() + "?mode=ro&immutable=1"
    sys.addaudithook(lambda event, args: _offline(event, args, output, uri))
    from app.watch_replay.report import run

    report = run(source, output)
    _require(_recording(root.parent) == (source, claim, data) and _plain(output).st_size > 0)
    print(_safe(report, data))


def launch(revision: str) -> int:
    stage = "checkout"
    try:
        _require(re.fullmatch("[0-9a-f]{40}", revision) is not None)
        guard = _bootstrap()
        local: Path = guard._profile()
        root = SCRIPT.parents[2]
        _require(
            root.parent == local
            and re.fullmatch("Replay-[0-9a-f]{32}", root.name) is not None
            and SCRIPT == root / "backend/scripts/windows_replay.py"
        )
        _plain(root / ".git", folder=True)
        guard._verify(root, revision, prepared=False)
        stage = "missing, unfinished or conflicting recording"
        original = _recording(local)
        backend = root / "backend"
        env = guard._environment()

        def setup(*args: str, timeout: int) -> None:
            subprocess.run(
                args,
                cwd=backend,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=True,
            )

        stage = "dependency setup"
        (root / "logs").mkdir()
        (backend / ".venv").mkdir()
        print("Preparing locked packages in a fresh checkout.", flush=True)
        setup(sys.executable, *FLAGS, "-m", "venv", ".venv", timeout=180)
        setup(
            str(backend / ".venv/Scripts/python.exe"),
            "-I",
            "-B",
            "-m",
            "pip",
            "--isolated",
            "install",
            "--no-input",
            "--disable-pip-version-check",
            "--no-cache-dir",
            "--retries",
            "0",
            "--require-hashes",
            "--only-binary=:all:",
            "--no-deps",
            "-r",
            "requirements.lock",
            timeout=900,
        )
        stage = "recheck"
        guard._verify(root, revision, prepared=True)
        _require(_recording(local) == original)
        stage = "offline comparison"
        print("Checking the saved observation offline.", flush=True)
        raw = subprocess.check_output(
            [sys.executable, *FLAGS, "-c", CHILD],
            cwd=backend,
            env=env,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=300,
        )
        _require(
            len(raw) <= 16_384
            and _recording(local) == original
            and _plain(root / "logs/comparison.html").st_size > 0
        )
        print(_safe(json.loads(raw), original[2]))
        return 0
    except (Exception, KeyboardInterrupt, SystemExit):
        print(f"Comparison stopped at {stage}. Preserve all files. Do not start another observer.")
        return 2


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] != "--revision":
        return 2
    return launch(sys.argv[2])


if __name__ == "__main__":
    raise SystemExit(main())
