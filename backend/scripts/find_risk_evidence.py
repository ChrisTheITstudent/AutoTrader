"""List possible local M4 evidence by filename only. No content or provenance checks."""

import argparse
import json
import os
import re
import stat
import sys
from collections import Counter
from pathlib import Path
from typing import NoReturn

MAX_ENTRIES, MAX_FOLDERS, MAX_DEPTH = 20_000, 512, 5
SKIP = {".git", ".venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache"}
PREFIXES = ("autotrader", "m3-hour-", "m4-")
KINDS = ("saved_candidate", "loose_candidate", "partial", "older_summary")


def _kind(names: set[str]) -> str | None:
    decisions = "decisions.json" in names
    segments = sum(bool(re.fullmatch(r"segment-[0-9]+\.atmarket", n)) for n in names)
    symbols = {m[1] for n in names if (m := re.fullmatch(r"(btc|eth)usdt(-[0-9]+)?\.atmarket", n))}
    if "manifest.pending" in names:
        return "partial"
    if decisions and "manifest.json" in names and segments >= 2:
        return "saved_candidate"
    if decisions and len(symbols) == 2:
        return "loose_candidate"
    if decisions or any(n.endswith(".atmarket") for n in names):
        return "partial"
    if names & {"hour-summary.json", "owner-summary.json"}:
        return "older_summary"
    return None


def _linked(info: os.stat_result) -> bool:
    attrs = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _local(folder: Path) -> bool:
    if (folder == folder.parent or ".." in folder.parts or len(folder.parts) > 64
            or str(folder).startswith(("//", "\\\\"))):
        return False
    if sys.platform == "win32":
        import ctypes

        # Reject UNC, mapped network drives and unknown devices before filesystem access.
        if ctypes.windll.kernel32.GetDriveTypeW(folder.anchor) not in (2, 3, 5, 6):
            return False
    # Check parents first so an explicit root cannot enter a linked subtree.
    return not any(_linked(p.lstat()) for p in (*reversed(folder.parents), folder))


class Scan:
    def __init__(self) -> None:
        self.seen: set[Path] = set()
        self.found: dict[Path, str] = {}
        self.entries = self.inaccessible = self.skipped_links = 0
        self.truncated = False

    def visit(
        self, path: Path, *, scope: str = "tree", depth: int = 0, optional: bool = False
    ) -> None:
        folder = path.absolute()
        if folder in self.seen:
            return
        if len(self.seen) >= MAX_FOLDERS or depth > MAX_DEPTH or self.entries >= MAX_ENTRIES:
            self.truncated = True
            return
        names: set[str] = set()
        children = []
        try:
            if not _local(folder):
                self.inaccessible += 1
                return
            device = folder.lstat().st_dev
            with os.scandir(folder) as items:
                self.seen.add(folder)
                for entry in items:
                    if self.entries >= MAX_ENTRIES:
                        self.truncated = True
                        return
                    self.entries += 1
                    name = entry.name.lower()
                    if name in SKIP or (scope == "local" and not name.startswith(PREFIXES)):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        self.inaccessible += 1
                        continue
                    # Windows DirEntry.stat can report a zero device number.
                    if _linked(info) or (os.name != "nt" and info.st_dev != device):
                        self.skipped_links += 1
                    elif stat.S_ISDIR(info.st_mode) and scope != "checkout":
                        children.append(Path(entry.path))
                    elif stat.S_ISREG(info.st_mode) and scope != "local":
                        names.add(name)
        except FileNotFoundError:
            self.inaccessible += int(not optional)
            return
        except (OSError, ValueError):
            self.inaccessible += 1
            return
        if kind := _kind(names):
            self.found[folder] = kind
        if scope == "checkout":
            # Inspect matching AppData folders directly and only their evidence subtrees.
            for base in (folder, folder / "backend"):
                self.backend(base)
        for child in sorted(children):
            if scope == "local":
                self.visit(child, scope="checkout")
            else:
                self.visit(child, depth=depth + 1)

    def backend(self, base: Path) -> None:
        for name in ("data", "logs"):
            self.visit(base / name, optional=True)

    def defaults(self) -> None:
        script = Path(__file__).absolute()
        base = script.parents[1]
        if base.name.lower() != "backend" or script.parent.name.lower() != "scripts":
            base = Path.cwd()
            if base.name.lower() != "backend":
                base /= "backend"
        self.backend(base)
        if local := os.environ.get("LOCALAPPDATA"):
            self.visit(Path(local), scope="local")

    def report(self, show_paths: bool) -> dict[str, object]:
        counts = Counter(self.found.values())
        results = []
        for index, (folder, kind) in enumerate(sorted(self.found.items()), 1):
            row = {"id": f"C{index:03d}", "kind": kind}
            if show_paths:
                row["path"] = str(folder)
            results.append(row)
        return {
            "scope": "filenames_only", "counts": {k: counts[k] for k in KINDS},
            "folders_scanned": len(self.seen), "inaccessible_or_refused": self.inaccessible,
            "skipped_links_or_mounts": self.skipped_links, "truncated": self.truncated,
            "results": results,
        }


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, "Invalid arguments. Use --help for instructions.\n")


def main() -> int:
    parser = Parser(prog="find_risk_evidence", description=__doc__, allow_abbrev=False)
    parser.add_argument("roots", type=Path, nargs="*", help="local folders instead of defaults")
    parser.add_argument("--show-paths", action="store_true", help="private local display only")
    args = parser.parse_args()
    if len(args.roots) > 16:
        parser.error("Too many roots")
    scan = Scan()
    if args.roots:
        for root in args.roots:
            scan.visit(root)
    else:
        scan.defaults()
    print(json.dumps(scan.report(args.show_paths), indent=2))
    return int(bool(scan.inaccessible or scan.truncated))


if __name__ == "__main__":
    raise SystemExit(main())
