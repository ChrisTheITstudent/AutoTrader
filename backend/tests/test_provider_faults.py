"""First-fault evidence must survive worker returns and guard cleanup."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from threading import Event
from typing import cast

import pytest

from app.forward import provider_gate
from app.forward.provider_gate import GateFault, JournalPresent, ProviderBusy, ProviderGate


def test_arguments_are_not_evidence() -> None:
    assert ProviderBusy().fault is None
    assert ProviderBusy("arbitrary text").fault is None
    assert ProviderBusy(GateFault("detached", 1, None)).fault is None
    gate = ProviderGate()
    record = object()
    gate.checkout(None, record, None)
    gate.checkin(None, record)
    with gate.inspect():
        assert gate.fault is None
    assert gate.fault is None


def _timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    # Inject the observed interval independently of the deadline. Never sleep to race a worker.
    ticks = iter((1_000_000_000, 1_263_999_999))
    monkeypatch.setattr(provider_gate, "monotonic_ns", lambda: next(ticks, 2_000_000_000))
    monkeypatch.setattr(provider_gate, "WAIT", 0)


def _still_closed(gate: ProviderGate, fault: GateFault) -> None:
    gate.checkin(None, object())
    with pytest.raises(ProviderBusy) as attempt:
        gate.checkout(None, object(), None)
    with pytest.raises(ProviderBusy) as inspection, gate.inspect():
        pytest.fail("A latched gate admitted a scan")
    assert gate.fault is attempt.value.fault is inspection.value.fault is fault
    assert attempt.value.args == inspection.value.args == ()


def test_drain_fault_remembers_count_before_returns(monkeypatch: pytest.MonkeyPatch) -> None:
    gate = ProviderGate()
    when = 400_000_000
    monkeypatch.setattr(provider_gate, "monotonic_ns", lambda: when)
    returned, first, second, third = object(), object(), object(), object()
    gate.checkout(None, returned, None, store="depth")
    when = 700_000_000
    gate.checkout(None, first, None, store="market")
    gate.checkin(None, returned)
    when = 900_000_000
    gate.checkout(None, second, None, store="depth")
    gate.checkout(None, third, None, store="market")
    _timeout(monkeypatch)
    with pytest.raises(ProviderBusy) as stopped, gate.inspect():
        pytest.fail("Inspection overlapped a loan")
    for record in (first, second, third):
        gate.checkin(None, record)
    fault = stopped.value.fault
    assert fault == GateFault(
        "drain_timeout", 3, 263, market_active=2, depth_active=1, oldest_ms=563,
    )
    with pytest.raises(FrozenInstanceError):
        fault.active = 0  # type: ignore[misc]
    _still_closed(gate, fault)


@pytest.mark.parametrize("store", ["market", "depth", None])
def test_checkout_timeout_reaches_both_threads(
    monkeypatch: pytest.MonkeyPatch, store: provider_gate.Store | None,
) -> None:
    gate = ProviderGate()
    with ThreadPoolExecutor(1) as pool, pytest.raises(ProviderBusy) as guard, gate.inspect():
        _timeout(monkeypatch)
        job = pool.submit(gate.checkout, None, object(), None, store=store)
        with pytest.raises(ProviderBusy) as worker:
            job.result(timeout=3)
    fault = guard.value.fault
    assert fault == GateFault("checkout_timeout", 0, 263, blocked_store=store)
    assert worker.value.fault is fault
    _still_closed(gate, fault)


def test_unknown_store_is_not_copied_into_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    gate = ProviderGate()
    with pytest.raises(ProviderBusy) as stopped, gate.inspect():
        _timeout(monkeypatch)
        gate.checkout(None, object(), None, store=cast(provider_gate.Store, "private text"))
    assert stopped.value.fault == GateFault("checkout_timeout", 0, 263)


@pytest.mark.parametrize("reason", ["unknown_checkin", "detached", "duplicate_checkout"])
def test_pool_faults_do_not_record_a_wait(
    reason: provider_gate.FaultReason, monkeypatch: pytest.MonkeyPatch,
) -> None:
    gate = ProviderGate()
    monkeypatch.setattr(provider_gate, "monotonic_ns", lambda: 100)
    record = object()
    gate.checkout(None, record, None, store="depth")
    if reason == "unknown_checkin":
        gate.checkin(None, object())
    elif reason == "detached":
        gate.detach(None, record)
    else:
        with pytest.raises(ProviderBusy) as duplicate:
            gate.checkout(None, record, None)
        assert duplicate.value.fault is gate.fault
    fault = gate.fault
    assert fault == GateFault(reason, 1, None, depth_active=1, oldest_ms=0)
    gate.checkin(None, record)
    _still_closed(gate, fault)


def test_tracking_fault_wakes_inspector_without_reporting_a_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gate = ProviderGate()
    monkeypatch.setattr(provider_gate, "monotonic_ns", lambda: 100)
    gate.checkout(None, object(), None)
    waiting = Event()
    wait = gate._condition.wait

    def signal(timeout: float | None = None) -> bool:
        waiting.set()
        return wait(timeout)

    def inspect() -> None:
        with gate.inspect():
            pytest.fail("A tracking fault allowed the scan")

    monkeypatch.setattr(provider_gate, "WAIT", 5)
    monkeypatch.setattr(gate._condition, "wait", signal)
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(inspect)
        assert waiting.wait(3)
        gate.checkin(None, object())
        with pytest.raises(ProviderBusy) as guard:
            job.result(timeout=3)
    assert guard.value.fault == GateFault("unknown_checkin", 1, None, oldest_ms=0)


def test_nested_inspection_stays_latched() -> None:
    gate = ProviderGate()
    with pytest.raises(ProviderBusy) as outer, gate.inspect():
        with pytest.raises(ProviderBusy) as inner, gate.inspect():
            pytest.fail("Nested inspection was admitted")
    fault = outer.value.fault
    assert fault == GateFault("nested_inspection", 0, None)
    assert inner.value.fault is fault
    _still_closed(gate, fault)


def test_scan_error_propagates_unchanged() -> None:
    gate = ProviderGate()
    error = JournalPresent("private detail")
    with pytest.raises(JournalPresent) as stopped, gate.inspect():
        raise error
    assert stopped.value is error
    fault = gate.fault
    assert fault == GateFault("inspection_failed", 0, None)
    _still_closed(gate, fault)
