"""A delayed write may cost one Trial C observation, never a failed guard or a false fill."""

import asyncio
import json
from contextlib import ExitStack, closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_forward_accounts import T, tape

from app.forward import provider_gate
from app.forward.provider_gate import GateFault, ProviderBusy
from app.forward.store import Journal, _unpack
from scripts import forward_paper as paper
from scripts import paper_diagnostics as diagnostics
from scripts import windows_forward as host

PIN = "c"*40


@pytest.fixture(scope="module")
def inputs():
    return tape([100]*5)


@pytest.fixture
def trial(tmp_path, monkeypatch, inputs):
    root = tmp_path/host.TRIAL_C
    root.mkdir()
    shutdown = asyncio.Event()
    state = SimpleNamespace(at=100, clock=100, blocked=False, captures=[], guards=[], waits=[],
                            stop=shutdown, tick=lambda: None)
    monkeypatch.setattr(paper, "now_ms", lambda: T+state.at)
    monkeypatch.setattr(paper, "monotonic", lambda: state.clock/1000)
    monkeypatch.setattr(host, "stopped", lambda root: (root/"STOP").exists())
    monkeypatch.setattr(host, "guard_state", lambda _: state.guards.append(state.at))
    monkeypatch.setattr(host, "check_waiting", lambda _: state.waits.append(state.at))

    def capture(_, at, rules):
        slot = (at-T)//2000
        state.captures.append(slot)
        if slot:
            shutdown.set()
        return inputs[slot]

    monkeypatch.setattr(paper, "capture", capture)
    with closing(Journal(root, PIN, T)) as journal, ExitStack() as stack:
        journal.begin()
        state.journal = journal
        lease = stack.enter_context((root/"RUN.lock").open("x+b"))
        lease.write(host._pin(PIN))
        lease.flush()
        monkeypatch.setattr(host, "_lease", (root, root.stat(), lease, PIN))
        market, depth = [paper._database(stack, root/name) for name in ("market.db", "depth.db")]
        gate = state.gate = paper._bind_providers(market, depth)
        state.display = SimpleNamespace(access=SimpleNamespace(remaining=lambda: 1))
        state.watch = Mock()
        state.watch.snapshot.return_value = []
        holds = stack.enter_context(ExitStack())
        state.release = holds.close

        async def sleep(stop, seconds):
            assert stop is shutdown
            if not state.blocked:
                state.blocked = True
                for db in (market, depth, market, depth):
                    holds.enter_context(db.connect())
                state.at = state.clock = 2000
            else:
                step = max(1, min(250, round(seconds*1000)))
                state.at += step
                state.clock += step
            assert state.clock <= 4500, "unbounded sample deferral"
            state.tick()

        monkeypatch.setattr(paper, "_sleep_until", sleep)
        state.run = lambda: asyncio.run(
            paper.follow(journal, state.display, object(), state.watch, shutdown, gate)
        )
        with diagnostics.session("trial_c"):
            state.progress = diagnostics.current.get()
            state.progress.gate = gate
            yield state


def test_short_overlap_preserves_the_slot_and_both_inspections(trial):
    trial.tick = lambda: trial.release() if trial.at >= 2070 else None
    trial.run()
    assert trial.captures == [0, 1] and not trial.waits and trial.progress.busy_slots == 0
    assert trial.guards == [100, 100, 2075, 2075]
    assert trial.journal.run.eligible == 2


def test_one_busy_slot_no_backfill_or_credit_and_replay(trial, capsys):
    def tick():
        if trial.at < 4000:
            assert trial.journal.run.count == trial.progress.published == 1
            assert trial.journal.seq == 3 and trial.captures == [0]
        if trial.at >= 3000:
            trial.release()

    trial.tick = tick
    trial.run()
    assert trial.progress.busy_slots == 1 and trial.captures == [0, 2]
    assert trial.waits == [2250, 2500, 2750]
    assert trial.guards[:2] == [100, 100] and trial.guards[-2:] == [4000, 4000]
    assert "Missed one observation" in capsys.readouterr().out
    j = trial.journal
    assert j.run.count == 2 and j.run.eligible == 1 and j.run.last == 2
    assert "interrupted_window" in trial.display.current["gap_reasons"]
    assert all(not a.paper.pending and not a.trades for p in j.run.profiles
               for a in p.accounts.values())
    assert all(m["updates"] == 0 for p in j.run.profiles for m in p.signals.study.summary())
    assert [s for s, in j.db.execute("SELECT slot FROM events WHERE slot IS NOT NULL "
                                    "ORDER BY seq")] == [0, 2]
    j.pause()
    j.close()
    with closing(Journal(j.root, PIN, T+5000)) as replay:
        assert replay.run.last == 2 and replay.run.count == 2 and replay.run.eligible == 1


def test_persistent_backlog_hits_original_guard_and_survives_cleanup(trial, capsys):
    with pytest.raises(ProviderBusy) as caught:
        trial.run()
    trial.release()
    assert trial.at == 4000 and trial.captures == [0] and trial.journal.seq == 3
    assert trial.progress.busy_slots == 1 and not trial.gate._active
    fault = caught.value.fault
    assert fault.reason == "drain_timeout" and fault.waited_ms >= 245
    assert fault.market_active == fault.depth_active == 2
    with pytest.raises(ProviderBusy):
        trial.gate.occupied()
    paper.report_stop(caught.value)
    report = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert report["busy_slots"] == 1 and report["mode"] == "trial_c"
    assert report["last_published"] == 1 and report["point"] == "before_capture"
    assert report["market_phase"] == report["depth_phase"] == "other"
    assert report["market_oldest_ms"] >= 245 and report["depth_oldest_ms"] >= 245
    assert report["limit_ms"] == 250 and report["restart_authorised"] is False


@pytest.mark.parametrize("fault", ["stop", "clock", "lease", "detach", "pause"])
def test_busy_slot_never_hides_safety_failures_or_pause(trial, fault, monkeypatch):
    def tick():
        if trial.at == 2500:
            if fault == "stop":
                (trial.journal.root/"STOP").touch()
            if fault == "clock":
                trial.at -= 400
            if fault == "lease":
                monkeypatch.setattr(host, "check_waiting", Mock(side_effect=host.UnsafeMetadata))
            if fault == "detach":
                trial.gate.detach(None, object())
            if fault == "pause":
                trial.stop.set()

    trial.tick = tick
    if fault == "pause":
        trial.run()
        assert trial.journal.active and trial.journal.seq == 3
    else:
        kinds = dict(stop=paper.EmergencyStop, clock=paper.ClockChange, lease=host.UnsafeMetadata,
                     detach=ProviderBusy)
        with pytest.raises(kinds[fault]):
            trial.run()
    assert trial.captures == [0] and trial.progress.published == 1
    if fault == "stop":
        row, = trial.journal.db.execute("SELECT data FROM events ORDER BY seq DESC LIMIT 1")
        assert _unpack(row[0])["kind"] == "emergency" and trial.journal.failed
    if fault in ("lease", "detach"):
        with pytest.raises(ProviderBusy):
            trial.gate.checkout(None, object(), None)


@pytest.mark.parametrize("point", ["before_capture", "before_publish"])
def test_checkout_racing_idle_hint_still_requires_full_guard(trial, point, monkeypatch):
    monkeypatch.setattr(provider_gate, "WAIT", 0)
    check = trial.gate.occupied

    def race():
        assert not check()
        trial.gate.checkout(None, object(), None, store="market")
        return False

    if point == "before_capture":
        monkeypatch.setattr(trial.gate, "occupied", race)
    else:
        trial.watch.snapshot.side_effect = lambda _: race()
    with pytest.raises(ProviderBusy) as caught:
        trial.run()
    assert caught.value.fault.reason == "drain_timeout"
    assert trial.captures == ([] if point == "before_capture" else [0])
    assert trial.journal.seq == 2 and trial.progress.published is None
    assert trial.progress.busy_slots == 0 and trial.gate._broken


def test_unsafe_report_values_are_discarded(capsys):
    failure = ProviderBusy("PRIVATE")
    failure.fault = GateFault("drain_timeout", 2, 250, market_phase="PRIVATE",
                              depth_phase="commit", depth_oldest_ms="PRIVATE")
    paper.report_stop(failure)
    output = capsys.readouterr().out
    assert "PRIVATE" not in output
    report = json.loads(output.splitlines()[-1])
    assert "market_phase" not in report
    assert report["depth_phase"] == "commit" and report["depth_oldest_ms"] is None
