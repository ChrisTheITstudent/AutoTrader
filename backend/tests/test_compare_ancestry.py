"""Run the isolated comparison on two synthetic copies, never an owner profile."""

import os
import shutil
import subprocess
import sys
import sysconfig
from contextlib import closing
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import pytest
from provider_rig import BTC, T
from test_forward_accounts import tape

from app.forward.store import Journal
from app.horizons.reader import Follower
from scripts import compare_ancestry as probe
from scripts import windows_observer as guard
from scripts.windows_ancestry import CHECKPOINT, REVISION, SOURCE
from scripts.windows_forward import _pin

NOW = T+100_000


@pytest.fixture(scope="module")
def prepared(tmp_path_factory):
    base = tmp_path_factory.mktemp("replay #100%")
    earlier, checkout = (base/("Forward-"+key*32) for key in "ab")
    for path in (earlier, checkout):
        (path/".git").mkdir(parents=True)
        (path/"backend").mkdir()
        (path/"backend/requirements.lock").write_bytes(b"same dependencies")
    backend = Path(probe.__file__).parents[1]
    for name in ("app", "scripts"):
        for path in (backend/name).rglob("*.py"):
            target = earlier/"backend"/path.relative_to(backend)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    (checkout/"backend/scripts").mkdir()
    shutil.copyfile(probe.__file__, checkout/"backend/scripts/compare_ancestry.py")
    source = base/SOURCE
    source.mkdir()
    (source/"RUN.lock").write_bytes(_pin(REVISION))
    with closing(Journal(source, REVISION, T)) as writer:
        writer.begin()
        for row in tape([100]*4+[101]*24):
            writer.accept(row, lambda *_: [], lambda: None)
    shutil.copytree(source, base/CHECKPOINT)
    reader = Follower(base/CHECKPOINT, lambda *_: None, REVISION)
    while not reader.poll(NOW):
        assert reader.seq < reader.tail
    return earlier, checkout, reader


@pytest.fixture
def pair(prepared, monkeypatch):
    earlier, checkout, reader = prepared
    verify = Mock()
    monkeypatch.setattr(guard, "_verify", verify)
    return earlier, checkout, deepcopy(reader), verify


@pytest.mark.parametrize("alter", [False, True])
def test_two_isolated_readers_compare_private_state(pair, monkeypatch, alter, capsys):
    earlier, checkout, reader, verify = pair
    run = subprocess.run
    monkeypatch.setenv("PRIVATE_SESSION", "never pass this")

    def isolated(args, **kwargs):
        assert args[:4] == [sys.executable, "-I", "-B", "-S"]
        assert args[5] == str(checkout/"backend/.venv/Lib/site-packages")
        assert kwargs["cwd"] == earlier/"backend"
        assert kwargs["env"] == guard._environment() and "PRIVATE_SESSION" not in kwargs["env"]
        assert kwargs["input"] == probe._state(reader)
        assert kwargs["stdout"] == subprocess.PIPE and kwargs["stderr"] == subprocess.DEVNULL
        # The test installation supplies the locked packages, never the parent environment.
        args[5] = sysconfig.get_path("purelib")
        result = run(args, **kwargs)
        assert result.returncode == (2 if alter else 0)
        assert result.stdout == (b"" if alter else b"match")
        return result

    monkeypatch.setattr(subprocess, "run", isolated)
    if alter:
        model = reader.run.profiles[0].signals.study._assets[BTC]
        model.ridge = (model.ridge[0]+1.0, *model.ridge[1:])
        with pytest.raises(ValueError):
            probe.compare(checkout, reader, NOW)
    else:
        assert probe.compare(checkout, reader, NOW) is None
        assert verify.call_count == 2
        verify.assert_called_with(earlier, REVISION, prepared=True)
    assert capsys.readouterr() == ("", "")
    for folder in (SOURCE, CHECKPOINT):
        assert {p.name for p in (checkout.parent/folder).iterdir()} == {
            "ledger.db", "RUN.lock", "ANCHOR",
        }


@pytest.mark.parametrize("fault", [
    "missing", "duplicate", "unverified", "changed", "dependencies", "future", "wrong_copy",
    "wrong_pin", "unexpected_output", "failed_probe",
])
def test_comparison_requires_two_verified_versions(pair, monkeypatch, fault):
    earlier, checkout, reader, verify = pair
    result = Mock(returncode=int(fault == "failed_probe"),
                  stdout=b"match\n" if fault == "unexpected_output" else b"match")
    run = Mock(return_value=result)
    monkeypatch.setattr(subprocess, "run", run)
    if fault == "missing":
        monkeypatch.setattr(Path, "iterdir", lambda _: iter([checkout]))
    if fault == "duplicate":
        monkeypatch.setattr(Path, "iterdir", lambda _: iter([earlier, earlier, checkout]))
    if fault == "unverified":
        verify.side_effect = ValueError
    if fault == "changed":
        verify.side_effect = [None, ValueError]
    if fault == "dependencies":
        original = Path.read_bytes
        lock = earlier/"backend/requirements.lock"
        monkeypatch.setattr(Path, "read_bytes", lambda p: b"old" if p == lock else original(p))
    if fault == "wrong_copy":
        reader.root = checkout.parent/SOURCE
    if fault == "wrong_pin":
        reader.revision = "f"*40
    with pytest.raises(ValueError):
        probe.compare(checkout, reader, T if fault == "future" else NOW)
    assert run.call_count == int(fault in ("changed", "unexpected_output", "failed_probe"))


def test_probe_allows_only_original_ledger_reads(monkeypatch):
    hooks = []
    monkeypatch.setattr(sys, "addaudithook", hooks.append)
    uri = "file:///original/ledger.db?mode=ro"
    probe._offline(uri)
    check, = hooks
    check("sqlite3.connect", (uri,))
    check("open", ("module.py", "rb", os.O_RDONLY))
    for event, args in [
        ("sqlite3.connect", ("file:///other/ledger.db?mode=ro",)),
        ("sqlite3.connect", (uri.replace("mode=ro", "mode=rw"),)),
        ("socket.connect", ()), ("subprocess.Popen", ()), ("os.remove", ()),
        ("open", ("ledger.db", "wb", os.O_TRUNC | os.O_WRONLY)),
    ]:
        with pytest.raises(PermissionError):
            check(event, args)


def test_comparison_retains_type_precision_and_orders_sets():
    assert probe._exact({"s": {1, 2}, "a": 3}) == probe._exact({"a": 3, "s": {2, 1}})
    for a, b in [(True, 1), (1, 1.0), (0.0, -0.0), (Decimal("1.00"), Decimal("1"))]:
        assert probe._exact(a) != probe._exact(b)
    with pytest.raises(ValueError):
        probe._exact(object())
