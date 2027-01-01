"""One independent, supervised paper trial. Treat earlier databases as read-only files."""

import json
import logging
import os
import socket
import sys
from contextlib import ExitStack
from pathlib import Path

from scripts import forward_paper as paper
from scripts import paper_diagnostics as diagnostics
from scripts import windows_ancestry as history
from scripts import windows_forward as host
from scripts.continuation_probe import verify_platform
from scripts.windows_forward import _plain, _require

_INITIAL = {"RUN.lock", "ledger.db", "ANCHOR"}
_COMPLETE = host.TRIAL_FILES


def _run(
    base: Path, revision: str, mode: str, listener: socket.socket, option: str,
) -> None:
    root, claim = base/host.TRIALS[option], base/host.CLAIM
    label = root.name.removeprefix("AutoTrader-M13-").replace("-", " ")
    paired = root.name in host.PAIRED_TRIALS
    _require(mode == host._trial_mode(option, _plain(root, directory=True)))
    _require(not host.stopped(root) and not host._files(root))
    diagnostics.phase("probe")
    print("Checking Windows database sharing on temporary files.", flush=True)
    verify_platform(base)
    diagnostics.phase("archives")
    with history.protect(base) as protect, history.hold_file(claim), ExitStack() as stack:
        prior = host._trial_sources(root.name)
        folders, files = {}, {}
        for name in prior:
            folder = base/name
            folders[name] = _plain(folder, directory=True)
            expected = host.archive_files(name)
            _require({p.name for p in folder.iterdir()} == expected)
            for file in sorted(expected if name in host.D_ARCHIVES else {"RUN.lock"}):
                stack.enter_context(history.hold_file(folder/file))
            files[name] = {file: history._stamp(_plain(folder/file)) for file in expected}
        if root.name == host.TRIAL_E:
            host.check_closed_pair(base)
        original_claim = _plain(claim)
        _require(0 < original_claim.st_size <= 2048)
        with claim.open("rb") as stream:
            record = json.loads(stream.read(2049))
        _require(isinstance(record, dict) and record.get("kind") == "link"
                 and record.get("revision") == host.LINKED_PIN
                 and record.get("parent_revision") == history.REVISION)

        def check() -> None:
            protect()
            _require(os.path.samestat(original_claim, _plain(claim)))
            for name, pin in prior.items():
                folder = base/name
                current = _plain(folder, directory=True)
                _require(os.path.samestat(folders[name], current)
                         and folders[name].st_mtime_ns == current.st_mtime_ns)
                _require({p.name for p in folder.iterdir()} == host.archive_files(name))
                _require(all(history._stamp(_plain(folder/file)) == stamp
                             for file, stamp in files[name].items()))
                with (folder/"RUN.lock").open("rb", buffering=0) as lock:
                    _require(lock.read(128) == host._pin(pin))
            _require(host._supervised() and not host.stopped(root))
            _require(mode == host._trial_mode(option, host._safe(root)))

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

        def waiting() -> None:
            _require(not initial and (paired or root.name == host.TRIAL_C))
            check()

        diagnostics.phase("lease")
        check()
        host._acquire(root, revision, "start")
        check()
        _require(host._files(root) == {"RUN.lock"})
        host._guard_parent = inspect
        host._waiting_parent = waiting if (paired or root.name == host.TRIAL_C) else None
        try:
            diagnostics.phase("session")
            notice = ("Start the matching Horizon Lab after updates appear." if paired
                      else "Keep Horizon Lab closed.")
            print(f"{label}. Starting new paper accounts. {notice}", flush=True)
            paper.run_session(root, revision, listener)
            _require(not initial)
            host.guard_state(root)
        finally:
            host._guard_parent = None
            host._waiting_parent = None
    print(f"{label} paused. Keep all files. No qualification credit.", flush=True)


def main() -> int:
    logging.disable(logging.CRITICAL)
    option = sys.argv[3] if len(sys.argv) == 4 else ""
    with diagnostics.session("trial_e" if option == "--trial-e" else
                             "trial_d" if option == "--trial-d" else
                             "trial_c" if option == "--trial-c" else "trial_b"):
        try:
            diagnostics.phase("handoff")
            if sys.platform != "win32" or option not in host.TRIALS:
                raise ValueError("supervised Windows session required")
            revision = sys.argv[2]
            checkout, mode = host._handoff(revision, option)
            diagnostics.phase("ports")
            with socket.socket() as listener, socket.socket() as lab:
                for sock, port in ((listener, 8765), (lab, 8766)):
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    sock.bind(("127.0.0.1", port))
                if host.TRIALS[option] in host.PAIRED_TRIALS:
                    # Check for conflicts at startup, then let only the companion bind 8766.
                    lab.close()
                _run(checkout.parent, revision, mode, listener, option)
            return 0
        except paper._EXIT_FAILURES as exc:
            paper.report_stop(exc)
            return 2


if __name__ == "__main__":
    raise SystemExit(main())
