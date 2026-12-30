"""One supervised paper continuation. No direct entry, original writes or live orders."""

import asyncio
import json
import logging
import os
import re
import secrets
import socket
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from time import monotonic

from app.forward.accounts import VERSION
from app.forward.inputs import Row
from app.forward.linked import LinkedJournal
from app.forward.provider_gate import ProviderGate
from app.forward.store import _write, require
from app.horizons.interruption import Review, verified_pair
from app.horizons.reader import Follower
from app.market_data.source import now_ms
from app.observer.prices import INTERVAL
from app.paper.history import encode
from app.risk.limits import next_boundary_ms
from scripts import forward_paper as paper
from scripts import paper_diagnostics as diagnostics
from scripts import windows_ancestry as history
from scripts import windows_forward as host
from scripts.compare_ancestry import compare


def _expected(mode: str) -> tuple[bool, Review]:
    action, values = mode.split(".")
    require(action in ("first", "paused"))
    require(re.fullmatch(r"[0-9]{1,12}(,[0-9]{1,12}){4}", values) is not None)
    total, eligible, missed, baseline, stress = map(int, values.split(","))
    require(total >= eligible > 0 and min(baseline, stress) > 0)
    return action == "first", Review(total, eligible, missed, baseline, stress)


def _record(path: Path) -> str:
    require(0 < host._plain(path).st_size <= 2048)
    with path.open("rb") as stream:
        data = stream.read(2049)
    require(len(data) <= 2048)
    return data.decode("ascii")


def _claim(path: Path, revision: str, parent: Follower, files: dict[str, str], new: bool) -> Row:
    segment = secrets.token_hex(16) if new else json.loads(_record(path))["segment"]
    require(type(segment) is str and re.fullmatch("[0-9a-f]{32}", segment) is not None
            and segment != parent.identity)
    record = dict(kind="link", version=VERSION, revision=revision, segment=segment,
                  run_id=parent.identity, start=parent.run.start, parent_revision=parent.revision,
                  parent_seq=parent.seq, parent_head=parent.head, files=files)
    if new:
        # Exclusive creation precedes every child write. Preserve even a partial claim.
        _write(path, encode(record))
    require(_record(path) == encode(record))
    return record


@contextmanager
def _segment(
    base: Path, revision: str, new: bool, parent: Follower, files: dict[str, str],
    protect: Callable[[], None],
) -> Iterator[LinkedJournal]:
    root, marker = base/host.LINKED, base/host.CLAIM
    protect()
    require(host._supervised() and not host.stopped(root))
    require(os.path.lexists(root) != new and os.path.lexists(marker) != new)
    require(parent.revision == history.REVISION and parent.revision != revision)
    record = _claim(marker, revision, parent, files, new)
    with history.hold_file(marker):
        original = host._plain(marker)

        def guard() -> None:
            protect()
            require(os.path.samestat(original, host._plain(marker)))
            require(_record(marker) == encode(record) and not host.stopped(root))

        guard()
        if new:
            root.mkdir()
        host._acquire(root, revision, "start" if new else "resume")
        try:
            guard()
            with closing(LinkedJournal(root, revision, now_ms(), parent=parent, claim=record,
                                       new=new)) as journal:
                def inspect() -> None:
                    guard()
                    # The provider gate holds both stores idle at every inspection.
                    names = {"RUN.lock", "ANCHOR", "ledger.db"}
                    if not new or journal.seq > 1:
                        names.update(("market.db", "depth.db"))
                    require({p.name for p in root.iterdir()} == names)
                    require(all(host._plain(root/name).st_size > 0 for name in names))

                host._guard_parent = inspect
                require(not journal.active)
                paper._guard(journal, ProviderGate())
                yield journal
            guard()
        finally:
            host._guard_parent = None


def _session(journal: LinkedJournal, listener: socket.socket) -> None:
    if (any(a.paper.limits.boundary_missing for p in journal.run.profiles
            for a in p.accounts.values()) or now_ms() >= next_boundary_ms(journal.last_time)):
        print("Missing Brisbane midnight valuation. New purchases remain blocked.", flush=True)
    print("Continuing paper accounts. The first new observation marks a gap.", flush=True)
    paper._guard(journal, ProviderGate())
    journal.begin()
    with ExitStack() as stack:
        market = paper._database(stack, journal.root/"market.db")
        depth = paper._database(stack, journal.root/"depth.db")
        gate = paper._bind_providers(market, depth)
        asyncio.run(paper.serve(journal, listener, market, depth, gate))
    paper._guard(journal, gate)
    diagnostics.phase("pause")
    journal.pause()
    paper._guard(journal, gate)


def _run(checkout: Path, revision: str, mode: str, listener: socket.socket) -> None:
    new, expected = _expected(mode)
    base = checkout.parent
    from scripts.continuation_probe import verify_platform

    print("Checking Windows database sharing on temporary files.", flush=True)
    diagnostics.phase("probe")
    verify_platform(base)
    diagnostics.phase("archives")
    with history.protect(base) as protect:
        print("Comparing both saved histories offline. Keep this window open.", flush=True)
        start, clock = now_ms(), monotonic()
        result, parent, files = verified_pair(base/history.SOURCE, base/history.CHECKPOINT,
                                              history.REVISION, start)
        require(result == expected)
        protect()
        print("Checking the original program and all account and model values.", flush=True)
        compare(checkout, parent, start)
        protect()
        elapsed = now_ms()-start
        require(elapsed >= 0 and abs(elapsed-1000*(monotonic()-clock)) <= INTERVAL)
        print("Offline checks passed. The original history and checkpoint stay read-only.",
              flush=True)
        diagnostics.phase("lease")
        with _segment(base, revision, new, parent, files, protect) as journal:
            _session(journal, listener)
    print("Paused. Continuation saved. No qualification credit.", flush=True)


def main() -> int:
    logging.disable(logging.CRITICAL)
    with diagnostics.session("continuation"):
        try:
            if sys.platform != "win32" or len(sys.argv) != 4:
                return 2
            revision = sys.argv[2]
            checkout, mode = host._handoff(revision, "--linked")
            with socket.socket() as listener, socket.socket() as lab:
                # Reserve the lab port without listening. This is a standalone paper trial.
                for sock, port in ((listener, 8765), (lab, 8766)):
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    sock.bind(("127.0.0.1", port))
                _run(checkout, revision, mode, listener)
            return 0
        except paper._EXIT_FAILURES as exc:
            paper.report_stop(exc, continuation=True)
            return 2


if __name__ == "__main__":
    raise SystemExit(main())
