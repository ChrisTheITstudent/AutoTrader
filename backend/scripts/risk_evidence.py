"""Save or verify a private M4 recording and both original market archives offline."""

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from app.market_data.models import FeedError, integer
from app.market_data.reference_models import PAIRS
from app.paper.history import LimitDecision, encode
from app.paper.venue import Limit, positive
from scripts.review_evidence import unique
from scripts.review_risk_recording import PrivateParser, compare, read_inputs

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
FORMAT = "autotrader.risk-evidence.v1"
MANIFEST_LIMIT = 2 * 1024 * 1024
RECORDING = "decisions.json"
MANIFEST = "manifest.json"
Row = dict[str, Any]


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("invalid or incomplete paired evidence")


def _folder(run: str, data_dir: Path | None = None) -> Path:
    _require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run) is not None)
    root = DATA_DIR if data_dir is None else data_dir
    _require(not root.is_symlink() and not root.is_junction())
    folder = root / f"m4-{run}"
    _require(not folder.is_symlink() and not folder.is_junction())
    return folder


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _name(index: int) -> str:
    return f"segment-{index:06d}.atmarket"


def _files(raw: bytes, segments: list[bytes]) -> dict[str, bytes]:
    return {RECORDING: raw, **{_name(i): data for i, data in enumerate(segments)}}


def _describe(
    raw: bytes, segments: list[bytes], source: str, revision: str,
    requests: frozenset[int] | None = None,
) -> tuple[bytes, Row]:
    _require(source in ("synthetic", "historical"))
    _require(isinstance(revision, str) and re.fullmatch("[0-9a-f]{40}", revision) is not None)
    _require(type(raw) is bytes and all(type(s) is bytes for s in segments))
    # Every segment needs at least two 64-character digests in the manifest.
    _require(2 <= len(segments) <= MANIFEST_LIMIT // 128)
    # This validates the recording, both complete windows and every archive
    # before the headers are used. Preserve disagreements for diagnosis.
    result = compare(raw, segments, requests=requests)
    archives = []
    for i, data in enumerate(segments):
        header = json.loads(data[:data.index(b"\n")])
        archives.append({
            "file": _name(i), "size": len(data), "file_sha256": _digest(data),
            "body_sha256": result["archive_sha256"][i], "symbol": header["symbol"],
            "start_ms": header["start_ms"], "end_ms": header["end_ms"],
        })
    manifest = encode({
        "format": FORMAT, "declared_source": source, "declared_revision": revision,
        "start_ms": min(a["start_ms"] for a in archives),
        "end_ms": max(a["end_ms"] for a in archives),
        "recording": {"file": RECORDING, "size": len(raw), "file_sha256": _digest(raw)},
        "archives": archives,
    }).encode("ascii")
    _require(len(manifest) <= MANIFEST_LIMIT)
    return manifest, {
        "manifest_sha256": _digest(manifest), "declared_source": source,
        "declared_revision": revision, "comparison": result,
    }


def _write(path: Path, data: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags, 0o600), "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _check_members(folder: Path, expected: set[str]) -> None:
    _require(not folder.parent.is_symlink() and not folder.parent.is_junction())
    _require(not folder.is_symlink() and not folder.is_junction())
    remaining = expected.copy()
    for path in folder.iterdir():
        _require(path.name in remaining and path.is_file() and not path.is_symlink())
        _require(path.stat().st_nlink == 1)
        remaining.remove(path.name)
    _require(not remaining)


def _check_bytes(path: Path, data: bytes) -> None:
    with path.open("rb") as stream:
        _require(stream.read(len(data) + 1) == data)


def _readback(folder: Path, files: dict[str, bytes]) -> None:
    _check_members(folder, set(files))
    for name, data in files.items():
        _check_bytes(folder / name, data)


def _publish(folder: Path, manifest: bytes) -> None:
    # Link the finished file atomically, without replacing an existing marker.
    pending = folder / "manifest.pending"
    _write(pending, manifest)
    _check_bytes(pending, manifest)
    os.link(pending, folder / MANIFEST)
    pending.unlink()


def save(run: str, raw: bytes, segments: list[bytes], *, source: str, revision: str) -> Row:
    """Keep originals unchanged. Never reuse a run directory, even after interruption."""
    segments = list(segments)
    manifest, report = _describe(raw, segments, source, revision)
    folder = _folder(run)
    DATA_DIR.mkdir(mode=0o700, exist_ok=True)
    folder.mkdir(mode=0o700)
    files = _files(raw, segments)
    for name, data in files.items():
        _write(folder / name, data)
    _readback(folder, files)
    _publish(folder, manifest)
    _readback(folder, {**files, MANIFEST: manifest})
    return report


def load_pair(
    run: str, expected_sha256: str, *, requests: frozenset[int] | None = None,
    data_dir: Path | None = None,
) -> tuple[bytes, list[bytes], Row]:
    """Rebuild the pinned manifest and compare the original bytes before returning them."""
    _require(re.fullmatch("[0-9a-f]{64}", expected_sha256) is not None)
    folder = _folder(run, data_dir)
    path = folder / MANIFEST
    _require(path.is_file() and not path.is_symlink())
    with path.open("rb") as stream:
        manifest = stream.read(MANIFEST_LIMIT + 1)
    _require(len(manifest) <= MANIFEST_LIMIT and _digest(manifest) == expected_sha256)
    meta = json.loads(manifest)
    _require(isinstance(meta, dict) and meta.get("format") == FORMAT)
    _require(isinstance(meta.get("archives"), list))
    _require(2 <= len(meta["archives"]) <= MANIFEST_LIMIT // 128)
    _require(all(isinstance(entry, dict) for entry in meta["archives"]))
    # Never open a path supplied by the manifest. Derive the entire inventory.
    names = [_name(i) for i in range(len(meta["archives"]))]
    members = {MANIFEST, RECORDING, *names}
    _check_members(folder, members)
    raw, segments = read_inputs(folder / RECORDING, [folder / name for name in names])
    rebuilt, report = _describe(
        raw, segments, meta.get("declared_source"), meta.get("declared_revision"), requests
    )
    _require(manifest == rebuilt)
    _readback(folder, {**_files(raw, segments), MANIFEST: manifest})
    return raw, segments, report


def _request_times(raw: bytes) -> frozenset[int]:
    """Read the existing limit plan format. Reject ambiguous or unsupported input."""
    rows = json.loads(raw, object_pairs_hook=unique)
    _require(isinstance(rows, list) and 1 <= len(rows) <= 10_000)
    times: list[int] = []
    for row in rows:
        _require(isinstance(row, dict) and isinstance(row.get("limit"), dict))
        order = LimitDecision(**{**row, "limit": Limit(**row["limit"])})
        _require(re.fullmatch("[A-Za-z0-9_-]{1,64}", order.order_id) is not None)
        _require(order.symbol in PAIRS and order.side in ("buy", "sell"))
        positive(order.quantity)
        if order.limit.cancel_ms is not None:
            integer(order.limit.cancel_ms)
        now = integer(order.decision_ms)
        _require(not times or now > times[-1])
        times.append(now)
    return frozenset(times)


def review_plan(
    run: str, expected_sha256: str, *, source: str, revision: str,
    plan: Path, plan_sha256: str,
) -> Row:
    """Compare independently pinned inputs. No database, execution or inferred samples."""
    _require(source in ("synthetic", "historical"))
    _require(re.fullmatch("[0-9a-f]{40}", revision) is not None)
    _require(re.fullmatch("[0-9a-f]{64}", plan_sha256) is not None)
    _require(not plan.is_symlink() and plan.is_file())
    with plan.open("rb") as stream:
        raw = stream.read(1_000_001)
    _require(len(raw) <= 1_000_000 and _digest(raw) == plan_sha256)
    requests = _request_times(raw)
    _, _, report = load_pair(run, expected_sha256, requests=requests)
    _check_bytes(plan, raw)
    comparison = report["comparison"]
    gaps = []
    if source != report["declared_source"]:
        gaps.append("source_mismatch")
    if revision != report["declared_revision"]:
        gaps.append("revision_mismatch")
    if comparison["status"] != "consistent":
        gaps.append("archive_differences")
    if comparison["request_coverage"]["matched"] != len(requests):
        gaps.append("request_differences")
    return {
        **report, "scope": "recording_and_request_times_only",
        "plan_sha256": plan_sha256, "differences": gaps,
        "status": "differences" if gaps else "consistent",
    }


def main() -> int:
    parser = PrivateParser(prog="risk_evidence", description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    writer = commands.add_parser("save", help="save original inputs together under backend/data")
    writer.add_argument("run")
    writer.add_argument("--source", choices=("synthetic", "historical"), required=True)
    writer.add_argument("--revision", required=True, help="full original capture commit")
    writer.add_argument("recording", type=Path)
    writer.add_argument("segments", nargs="+", type=Path)
    reader = commands.add_parser("verify", help="compare saved inputs against the retained digest")
    reader.add_argument("run")
    reader.add_argument("--sha256", required=True, help="manifest SHA-256 from the original save")
    review = commands.add_parser("review", help="compare a saved pair to the original limit plan")
    review.add_argument("run")
    review.add_argument("--sha256", required=True, help="separately retained manifest digest")
    review.add_argument("--source", choices=("synthetic", "historical"), required=True)
    review.add_argument("--revision", required=True, help="expected capture commit")
    review.add_argument("--plan", type=Path, required=True)
    review.add_argument("--plan-sha256", required=True, help="original limit plan digest")
    args = parser.parse_args()
    try:
        if args.action == "review":
            report = review_plan(
                args.run, args.sha256, source=args.source, revision=args.revision,
                plan=args.plan, plan_sha256=args.plan_sha256,
            )
            print(json.dumps(report, indent=2, allow_nan=False))
            return int(report["status"] != "consistent")
        if args.action == "save":
            raw, segments = read_inputs(args.recording, args.segments)
            report = save(args.run, raw, segments, source=args.source, revision=args.revision)
        else:
            _, _, report = load_pair(args.run, args.sha256)
    except (OSError, ValueError, TypeError, FeedError, RecursionError, OverflowError):
        print("Evidence check incomplete. Keep the originals. Never reuse a run directory.")
        return 2
    status = "saved" if args.action == "save" else "verified"
    print(json.dumps({"storage": status, **report}, indent=2, allow_nan=False))
    return int(report["comparison"]["status"] != "consistent")


if __name__ == "__main__":
    raise SystemExit(main())
