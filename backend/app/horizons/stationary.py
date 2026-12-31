"""Replay one detached, cleanly paused M13-67 copy without opening a writer.

The sink accumulates private research in memory. Discard it on any exception.
Only a successful return permits reporting. The copy does not authorise a restart.
"""

import sys
from contextlib import ExitStack, closing
from pathlib import Path

from app.forward.store import _unpack, require
from app.horizons.interruption import _inspect, _provider
from app.horizons.reader import Follower, Sink, _connect
from scripts.windows_ancestry import hold_file
from scripts.windows_forward import TRIAL_FILES
from scripts.windows_observer import _profile

FOLDER = "Horizon-Offline-C"
REVISION = "405bb9104cfe4514b84e6d1cc6846e0bb656bfbd"


def _paused(root: Path, seals: dict[str, str]) -> int:
    with closing(_connect(root/"ledger.db")) as db:
        require(db.execute("PRAGMA integrity_check(1)").fetchall() == [("ok",)])
        # The polling reader starts at sequence one. Exclude hidden prefixes,
        # extra sessions, empty journals and interrupted suffixes before analysis.
        total, low, high, slots = db.execute(
            "SELECT count(*), min(seq), max(seq), count(slot) FROM events"
        ).fetchone()
        require(total >= 4 and low == 1 and high == total and slots == total-3)
        final, = db.execute("SELECT data FROM events WHERE seq=?", (total,)).fetchone()
        require(_unpack(final) == dict(kind="pause", databases=seals))
        return int(total)


def replay(root: Path, now: int, sink: Sink) -> Follower:
    """Use a fixed Windows location. Tests on other systems use disposable copies."""
    require(type(now) is int and now > 0 and root.is_absolute() and root.name == FOLDER)
    require(".." not in root.parts and not any(
        part.casefold().startswith("autotrader-m13-") for part in root.parts))
    with ExitStack() as stack:
        if sys.platform == "win32":
            require(root == _profile()/FOLDER)
            # Deny write and delete sharing for all files in the copy. Never
            # take the exclusive byte lease or discover the original directory.
            for name in sorted(TRIAL_FILES):
                stack.enter_context(hold_file(root/name))
        before = _inspect(root, REVISION)
        total = _paused(root, {k: before.digests[k] for k in ("market.db", "depth.db")})
        _provider(root/"market.db", depth=False)
        _provider(root/"depth.db", depth=True)
        watch = Follower(root, sink, REVISION)
        while not watch.poll(now):
            require(watch.seq < watch.tail == total)
        require(not watch.active and watch.seq == watch.tail == total == watch.run.count+3)
        require([p.name for p in watch.run.profiles] == ["Baseline", "Stress"])
        require(_inspect(root, REVISION) == before)
        return watch
