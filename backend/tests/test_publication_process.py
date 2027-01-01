"""Independent marker processes. No service, network, engine or trial directory."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

PIN = "e"*40
BACKEND = Path(__file__).resolve().parents[1]
CHILD = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from scripts.windows_forward import PublicationBusy, publication, require_writer
root = Path(sys.argv[2])
try:
    with publication(root, sys.argv[3], wait=float(sys.argv[4])):
        if sys.platform == 'win32':
            require_writer(root, sys.argv[3])
        print((root/'ANCHOR').read_bytes().decode('ascii'))
except ValueError as exc:
    if str(exc) != 'no active writer':
        raise
    print('no_writer')
except PublicationBusy:
    print('busy')
except TimeoutError as exc:
    if getattr(exc, 'anchor_operation', None) != 'timeout':
        raise
    print('timeout')
"""


def _probe(root, wait):
    command = [sys.executable, "-I", "-B", "-S", "-c", CHILD,
               str(BACKEND), str(root), PIN, str(wait)]
    return subprocess.run(command, timeout=15, check=True, capture_output=True,
                          text=True).stdout.strip()


def test_independent_publication_with_writer_lease():
    from scripts import windows_forward as host

    with TemporaryDirectory() as folder:
        base = Path(folder)
        (base/"AutoTrader-M13-Checkpoint-123").mkdir()
        for name in (*host.ancestors(base), *host._trial_sources(host.TRIAL_E)):
            (base/name).mkdir(exist_ok=True)
        root = base/host.TRIAL_E
        root.mkdir()
        lock, marker, pending = root/"RUN.lock", root/"ANCHOR", root/"ANCHOR.next"
        with lock.open("x+b") as lease:
            if sys.platform == "win32":
                host._lock(lease)
            lease.write(host._pin(PIN))
            lease.flush()
            marker.write_bytes(b"1"*64)
            assert _probe(root, 0) == "1"*64
            with host.publication(root, PIN):
                with marker.open("rb") as current:
                    assert _probe(root, 0) == "busy"
                    assert _probe(root, 0.025) == "timeout"
                    assert current.read() == b"1"*64
                pending.write_bytes(b"2"*64)
                os.replace(pending, marker)
                assert _probe(root, 0) == "busy"
            assert _probe(root, 0) == "2"*64
            with lock.open("rb", buffering=0) as pin:
                assert pin.read(128) == host._pin(PIN)
            assert not pending.exists()
        if sys.platform == "win32":
            assert _probe(root, 0) == "no_writer"
            assert lock.read_bytes() == host._pin(PIN)


if __name__ == "__main__":
    # Optional development check. Run in a clean source tree with -I -B -S.
    result = dict(scope="m13_publication_probe", status="failed",
                  windows=sys.platform == "win32", restart_authorised=False)
    try:
        if (len(sys.argv) != 1 or not __debug__ or not sys.flags.isolated
                or not sys.flags.no_site or not sys.flags.dont_write_bytecode):
            raise ValueError
        sys.path.insert(0, str(BACKEND))
        test_independent_publication_with_writer_lease()
        result["status"] = "passed"
    except Exception:
        pass
    print(json.dumps(result, separators=(",", ":")))
    raise SystemExit(0 if result["status"] == "passed" else 1)
