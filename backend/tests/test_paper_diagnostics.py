"""Exercise real paper stop boundaries without owner files, public requests or a dashboard."""

import asyncio
import json
from contextlib import ExitStack
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.forward import provider_gate
from app.forward.provider_gate import GateFault, ProviderBusy
from scripts import continued_paper as child
from scripts import forward_paper as paper
from scripts import paper_diagnostics as diag
from scripts import windows_forward as host


def read_report(capsys, tmp_path):
    out, err = capsys.readouterr()
    assert not err and str(tmp_path) not in out and "PRIVATE" not in out
    lines = out.splitlines()
    assert lines[-2] == "Copy only the following JSON line for troubleshooting."
    line, = [v for v in lines if v.startswith("{")]
    assert line == lines[-1] and len(line) < 1024 and line.isascii()
    data = json.loads(line)
    assert data["scope"] == "m13_paper_stop" and data["version"] == 1
    assert data["restart_authorised"] is False and data["saved_state"] == "unverified"
    return data, out


@pytest.fixture
def lease(tmp_path, monkeypatch):
    root = tmp_path/host.TRIAL_B
    root.mkdir()
    (root/"RUN.lock").write_bytes(b"PRIVATE")
    monkeypatch.setattr(host, "_lease", (root, root.stat(), object(), "PRIVATE"))
    monkeypatch.setattr(diag, "_profile", lambda: tmp_path)
    monkeypatch.setattr(diag.shutil, "disk_usage", lambda _: SimpleNamespace(free=2**31))
    yield root
    assert list(root.iterdir()) == [root/"RUN.lock"]
    assert (root/"RUN.lock").read_bytes() == b"PRIVATE"


@pytest.mark.parametrize("during", [False, True])
def test_real_pools_and_private_copy(lease, tmp_path, monkeypatch, capsys, during):
    monkeypatch.setattr(provider_gate, "WAIT", 0)
    with diag.session("trial_b"), ExitStack() as stack:
        market, depth = [paper._database(stack, tmp_path/name)
                         for name in ("market.db", "depth.db")]
        gate = paper._bind_providers(market, depth)
        diag.current.get().gate = gate
        diag.phase("prices")
        diag.current.get().observed(7)
        with pytest.raises(ProviderBusy) as caught:
            if during:
                with gate.inspect():
                    with pytest.raises(ProviderBusy), market.connect():
                        pytest.fail("Inspection crossed a checkout")
            else:
                with market.connect(), depth.connect(), gate.inspect():
                    pytest.fail("Scan crossed busy databases")
        assert not gate._active
        error = ExceptionGroup("PRIVATE", [caught.value])
        error.add_note("PRIVATE")
        paper.report_stop(error)
    assert diag.current.get() is None
    data, out = read_report(capsys, tmp_path)
    assert data["reason"] == "provider_busy" and data["mode"] == "trial_b"
    assert data["last_published"] == 7 and data["publication_age_ms"] >= 0
    assert data["waited_ms"] >= 0
    if during:
        assert data["gate"] == "checkout_timeout" and data["blocked_store"] == "market"
        assert data["active"] == 0 and data["oldest_ms"] is None
    else:
        assert data["gate"] == "drain_timeout" and data["blocked_store"] is None
        assert data["market_active"] == data["depth_active"] == 1
        assert data["active"] == 2 and data["oldest_ms"] >= 0
    copy, = tmp_path.glob("AutoTrader-M13-Stop-*.txt")
    assert 0 < copy.stat().st_size < 2048
    assert copy.read_text() in out and json.loads(copy.read_text().splitlines()[-1]) == data


@pytest.mark.parametrize("which", ["untrusted", "invalid", "oversize", "raw", "injected"])
def test_only_fixed_fields_can_reach_the_report(which, capsys, tmp_path):
    error = ProviderBusy("PRIVATE")
    error.add_note("PRIVATE")
    error.fault = {
        "untrusted": SimpleNamespace(reason="PRIVATE", active=2),
        "invalid": GateFault("PRIVATE", 4, None),
        "oversize": GateFault("checkout_timeout", 2**100, -1, blocked_store="PRIVATE"),
        "raw": None,
        "injected": GateFault("drain_timeout", "PRIVATE", "PRIVATE", oldest_ms="PRIVATE"),
    }[which]
    with diag.session("paper"):
        diag.phase("PRIVATE")
        paper.report_stop(error)
    data, _ = read_report(capsys, tmp_path)
    assert data["last_published"] is None and data["phase"] == "startup"
    assert data.get("active") is data.get("waited_ms") is data.get("blocked_store") is None
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("fault", ["collision", "space", "closed", "profile", "save", "render"])
def test_optional_report_failure_does_not_mask_stop(
    fault, lease, tmp_path, capsys, monkeypatch,
):
    clock = datetime(2025, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(diag, "datetime", SimpleNamespace(now=lambda _: clock))
    copy = tmp_path/"AutoTrader-M13-Stop-20250101-000000-000000Z.txt"
    if fault == "collision":
        copy.write_bytes(b"PRIVATE")
    if fault == "space":
        monkeypatch.setattr(diag.shutil, "disk_usage", lambda _: SimpleNamespace(free=host.FREE))
    if fault == "closed":
        monkeypatch.setattr(paper, "print", Mock(side_effect=OSError("PRIVATE")), raising=False)
    if fault == "profile":
        monkeypatch.setattr(diag, "_profile", lambda: lease)
    if fault in ("save", "render"):
        monkeypatch.setattr(diag, fault, Mock(side_effect=RuntimeError("PRIVATE")))
    monkeypatch.setattr(child, "sys", SimpleNamespace(argv=["x"]*4, platform="win32"))
    monkeypatch.setattr(child.logging, "disable", Mock())
    monkeypatch.setattr(host, "_handoff", Mock(side_effect=PermissionError("PRIVATE")))
    assert child.main() == 2
    if fault == "closed":
        assert capsys.readouterr() == ("", "") and b"PRIVATE" not in copy.read_bytes()
        return
    data, out = read_report(capsys, tmp_path)
    assert "Continuation stopped" in out
    assert data["reason"] == ("unknown" if fault == "render" else "access_denied")
    if fault == "collision":
        assert copy.read_bytes() == b"PRIVATE"
    elif fault != "render":
        assert not copy.exists()


def test_wrapped_worker_fault_survives_cleanup(capsys, tmp_path):
    with diag.session("trial_b"):
        gate = paper.ProviderGate()
        diag.current.get().gate = gate
        gate.detach(None, "PRIVATE")
        gate.checkin(None, "PRIVATE")
        paper.report_stop(paper.PublicFeedError("PRIVATE"))
    data, _ = read_report(capsys, tmp_path)
    assert data["reason"] == "public_feed" and data["gate"] == "detached"


def test_failed_publish_keeps_previous_count(monkeypatch, capsys, tmp_path):
    run = SimpleNamespace(count=1, start=0, last=0)
    display = SimpleNamespace(access=SimpleNamespace(remaining=lambda: 1))
    watch = Mock()
    gate = paper.ProviderGate()
    monkeypatch.setattr(host, "guard_state", Mock())
    monkeypatch.setattr(paper, "capture", Mock(return_value={}))
    monkeypatch.setattr(paper, "now_ms", lambda: 2000)
    monkeypatch.setattr(provider_gate, "WAIT", 0)

    def accept(raw, snapshot, guard):
        run.count += 1
        gate.checkout(None, object(), None, store="depth")
        guard()

    journal = SimpleNamespace(run=run, root=tmp_path, accept=accept)
    with diag.session("trial_b"):
        diag.current.get().observed(1)
        with pytest.raises(ProviderBusy) as caught:
            asyncio.run(paper.follow(journal, display, object(), watch, asyncio.Event(), gate))
        paper.report_stop(caught.value)
    data, _ = read_report(capsys, tmp_path)
    assert data["last_published"] == 1 and run.count == 2 and data["depth_active"] == 1


def test_mixed_group_retains_bounded_categories_without_messages(capsys, tmp_path):
    error = ExceptionGroup("PRIVATE", [
        ValueError("PRIVATE"), PermissionError("PRIVATE"), RuntimeError("PRIVATE"),
        paper.ClockChange("PRIVATE"), OSError("PRIVATE"),
    ])
    paper.report_stop(error)
    data, _ = read_report(capsys, tmp_path)
    assert data["stage"] == data["reason"] == "multiple"
    assert data["sites"] == ["unmapped/validation", "unmapped/access_denied",
                             "unmapped/unknown", "unmapped/clock_change"]


@pytest.mark.parametrize("previous", ["ledger", "market.db", "depth.db", "depth.db-journal"])
def test_fresh_writer_rejects_arrivals_without_recovery(lease, monkeypatch, previous):
    monkeypatch.setattr(host, "stopped", lambda _: False)
    evidence = lease/("ledger.db" if previous == "ledger" else previous)
    evidence.write_bytes(b"preserve")
    (lease/"ANCHOR").write_bytes(b"untouched")
    if previous == "ledger":
        (lease/"ANCHOR.next").write_bytes(b"untouched")
    else:
        (lease/"ledger.db").write_bytes(b"untouched")
    before = {p: p.read_bytes() for p in lease.iterdir()}
    recover = Mock(side_effect=AssertionError)
    monkeypatch.setattr(paper.Journal, "_recover", recover)
    with pytest.raises(host.UnexpectedEntry), ExitStack() as stack:
        if previous == "ledger":
            paper._FreshJournal(lease, "a"*40, 1)
        else:
            paper._database(stack, lease/"market.db")
    recover.assert_not_called()
    assert before == {p: p.read_bytes() for p in lease.iterdir()}
    for p in before:
        if p.name != "RUN.lock":
            p.unlink()


@pytest.mark.parametrize("operation", ["lock", "unlock", "replace", "verify", "timeout"])
@pytest.mark.parametrize("mode,release", [("trial_d", "M13-71"), ("trial_e", "M13-72")])
def test_paired_anchor_error_reports_only_operation_and_codes(operation, mode, release):
    error = PermissionError(13, "PRIVATE", "C:/PRIVATE")
    error.winerror = 32
    error.anchor_operation = operation
    error.add_note("PRIVATE")
    wrapper = RuntimeError("PRIVATE")
    wrapper.__cause__ = error
    exc = ExceptionGroup("PRIVATE", [ExceptionGroup("PRIVATE", [wrapper])])
    with diag.session(mode):
        body = diag.render("anchor_publish/access_denied", "other", None, [], exc=exc)
    assert "PRIVATE" not in body and "C:" not in body and len(body) < 3072
    assert diag._ANCHOR[operation] in body
    data = json.loads(body.splitlines()[-1])
    assert data["anchor_operation"] == operation and data["release"] == release
    assert data["mode"] == mode
    assert data["winerror"] == 32 and data["errno"] == 13
    assert data["restart_authorised"] is False and data["saved_state"] == "unverified"


@pytest.mark.parametrize("value", [True, 2**90, 123456, "PRIVATE", object(), ["read"]])
def test_untrusted_io_fields_are_discarded_even_on_a_cycle(value):
    exc = OSError("PRIVATE")
    exc.winerror = exc.errno = exc.anchor_operation = value
    exc.__context__ = exc
    assert diag.io_fields(exc) == {}


def test_disagreeing_file_errors_do_not_mix_unrelated_codes_or_operations():
    left = PermissionError(13, "PRIVATE")
    left.winerror, left.anchor_operation = 5, "replace"
    right = OSError(28, "PRIVATE")
    right.winerror, right.anchor_operation = 112, "stage"
    assert diag.io_fields(ExceptionGroup("PRIVATE", [left, right])) == {}
    assert len(list(diag.failures(ExceptionGroup("PRIVATE", [OSError() for _ in range(50)])))) < 16
