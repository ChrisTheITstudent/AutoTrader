"""One independent, supervised paper trial. Never open an earlier SQLite database."""

import json
import logging
import os
import socket
import sys
from pathlib import Path

from scripts import forward_paper as paper
from scripts import paper_diagnostics as diagnostics
from scripts import windows_ancestry as history
from scripts import windows_forward as host
from scripts.continuation_probe import verify_platform
from scripts.windows_forward import _plain, _require

_INITIAL = {"RUN.lock", "ledger.db", "ANCHOR"}
_COMPLETE = _INITIAL | {"market.db", "depth.db"}


def _run(base: Path, revision: str, mode: str, listener: socket.socket) -> None:
    root, linked, claim = base/host.TRIAL_B, base/host.LINKED, base/host.CLAIM
    pin = linked/"RUN.lock"
    _require(mode == host._trial_b_mode(_plain(root, directory=True)))
    _require(not host.stopped(root) and not host._files(root))
    diagnostics.phase("probe")
    print("Checking Windows database sharing on temporary files.", flush=True)
    verify_platform(base)
    diagnostics.phase("archives")
    with history.protect(base) as protect, history.hold_file(pin), history.hold_file(claim):
        previous = _plain(linked, directory=True)
        _require({p.name for p in linked.iterdir()} == _COMPLETE)
        _require(all(_plain(linked/name).st_size > 0 for name in _COMPLETE))
        original_pin, original_claim = _plain(pin), _plain(claim)
        _require(0 < original_claim.st_size <= 2048)
        with claim.open("rb") as stream:
            record = json.loads(stream.read(2049))
        _require(isinstance(record, dict) and record.get("kind") == "link"
                 and record.get("revision") == host.LINKED_PIN
                 and record.get("parent_revision") == history.REVISION)

        def check() -> None:
            protect()
            current = _plain(linked, directory=True)
            _require(os.path.samestat(previous, current)
                     and previous.st_mtime_ns == current.st_mtime_ns)
            _require(os.path.samestat(original_pin, _plain(pin))
                     and os.path.samestat(original_claim, _plain(claim)))
            with pin.open("rb", buffering=0) as lock:
                _require(lock.read(128) == host._pin(host.LINKED_PIN))
            _require(host._supervised() and not host.stopped(root))
            _require(mode == host._trial_b_mode(host._safe(root)))

        # The first inspection precedes provider creation. No later check can
        # accept missing stores, staged files or even a transient sidecar.
        initial = True

        def inspect() -> None:
            nonlocal initial
            check()
            names = _INITIAL if initial else _COMPLETE
            _require({p.name for p in root.iterdir()} == names)
            _require(all(_plain(root/name).st_size > 0 for name in names))
            initial = False

        diagnostics.phase("lease")
        check()
        host._acquire(root, revision, "start")
        check()
        _require(host._files(root) == {"RUN.lock"})
        host._guard_parent = inspect
        try:
            diagnostics.phase("session")
            print("Trial B. Starting new paper accounts. Keep Horizon Lab closed.", flush=True)
            paper.run_session(root, revision, listener)
            _require(not initial)
            host.guard_state(root)
        finally:
            host._guard_parent = None
    print("Trial B paused. Keep all files. No qualification credit.", flush=True)


def main() -> int:
    logging.disable(logging.CRITICAL)
    with diagnostics.session("trial_b"):
        try:
            diagnostics.phase("handoff")
            if sys.platform != "win32" or len(sys.argv) != 4:
                raise ValueError("supervised Windows session required")
            revision = sys.argv[2]
            checkout, mode = host._handoff(revision, "--trial-b")
            diagnostics.phase("ports")
            with socket.socket() as listener, socket.socket() as lab:
                for sock, port in ((listener, 8765), (lab, 8766)):
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    sock.bind(("127.0.0.1", port))
                _run(checkout.parent, revision, mode, listener)
            return 0
        except paper._EXIT_FAILURES as exc:
            paper.report_stop(exc)
            return 2


if __name__ == "__main__":
    raise SystemExit(main())
