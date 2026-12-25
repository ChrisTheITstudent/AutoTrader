"""Rehearse the Windows child with invented feeds, no sockets and a controllable clock."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import provider_rig
import pytest
from provider_rig import BTC, SYMBOLS, Rig, T
from sqlalchemy import inspect

from app.market_data import archive
from app.market_data.aud_quote import AudQuote, save_quote
from app.market_data.depth_storage import save_depth
from app.risk.recording import Feeds, read_tape
from scripts import observe_m4 as pilot
from scripts import risk_evidence

SHA = "b" * 40


@pytest.fixture
def fake(tmp_path, monkeypatch):
    backend = tmp_path / "private directory"
    backend.mkdir()
    monkeypatch.setattr(risk_evidence, "DATA_DIR", backend / "data")
    monkeypatch.chdir(backend)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("AUTOTRADER_M4_PILOT", "1")
    marker = tmp_path / pilot.MARKER
    marker.write_bytes(SHA.encode())
    monkeypatch.setattr(pilot, "sys", SimpleNamespace(
        platform="win32", argv=["observe_m4.py", "--revision", SHA, "--once"],
    ))
    state = SimpleNamespace(
        clock=0, marker=marker, started=0, closed=False, backend=backend, mode="healthy",
        data=backend / "data", logs=backend / "logs",
    )
    monkeypatch.setattr(pilot, "monotonic", lambda: state.clock)
    monkeypatch.setattr(pilot, "now_ms", lambda: T + round(state.clock * 1000))
    monkeypatch.setattr(pilot, "SECONDS", 6)

    @asynccontextmanager
    async def providers(db, periodic):
        state.started += 1
        assert state.marker.with_suffix(".started").read_bytes() == SHA.encode()
        tables = inspect(db).get_table_names()
        assert all(t.startswith(("market_", "audit_", "aud_")) for t in tables)
        if state.mode == "stuck":
            await asyncio.Event().wait()
        rig = Rig()
        rig.close()
        rig.db = rig.reference.engine = db
        # Ordinary sampled depth has an independent clock. Only the observer can put
        # the corresponding books into the evidence database at the actual decision.
        monkeypatch.setattr(provider_rig, "save_depth",
                            lambda _, book, t: save_depth(periodic, book, t + 99))

        async def tick():
            if state.mode != "empty":
                await asyncio.to_thread(rig.tick, pilot.now_ms(), ask=100 + int(state.clock))
                if state.mode == "no_depth":
                    for worker in rig.depth.workers:
                        worker.book = None

        async def advance(delay):
            if state.mode == "interrupt":
                raise KeyboardInterrupt("PRIVATE")
            if state.mode == "timeout":
                raise TimeoutError("PRIVATE")
            if state.mode == "backwards":
                monkeypatch.setattr(pilot, "now_ms", lambda: T - 1)
            if state.mode == "extra_quote" and state.clock == 0:
                save_quote(db, AudQuote(T + 1, T + 1, "1.499", "1.500", "100", "100"))
            state.clock += delay
            if state.mode == "late" and state.clock == 2:
                state.clock += 2.25
            if state.clock < pilot.SECONDS and state.mode != "backwards":
                await tick()

        monkeypatch.setattr(pilot, "sleep", advance)
        try:
            if state.mode != "cold":
                await tick()
            yield Feeds(rig.candles, rig.reference, rig.aud, rig.depth)
        finally:
            state.closed = True

    monkeypatch.setattr(pilot, "observe_feeds", providers)
    save = risk_evidence.save

    def synthetic(*args, **kwargs):
        assert state.closed and kwargs == {"source": "historical", "revision": SHA}
        return save(*args, source="synthetic", revision=SHA)

    monkeypatch.setattr(risk_evidence, "save", synthetic)
    return state


def reopen(fake):
    pin = (fake.logs / "manifest.sha256").read_text()
    raw, segments, report = risk_evidence.load_pair("pilot", pin)
    assert (fake.logs / "recording.partial").read_bytes() == raw
    assert report["declared_source"] == "synthetic"
    return read_tape(raw), segments


def test_full_schedule_offline_preserves_both_books_and_reopens(fake, monkeypatch, capsys):
    monkeypatch.setattr(pilot, "SECONDS", 300)
    assert pilot.main() == 0
    out = capsys.readouterr()
    assert not out.err and all(k not in out.out for k in (
        "private", str(T), "ask", "price", "received_ms", "sha256", SHA,
    ))
    report = json.loads(out.out)
    assert report == json.loads((fake.logs / "summary.json").read_bytes())
    assert report["scope"] == "m4_public_observation" and report["status"] == "consistent"
    assert report["timing"] == {
        "frames": 150, "both_books": 150, "complete_inputs": 150, "depth_instants": 150,
        "quote_instants": 150, "simultaneous_instants": 150, "missing_depth_instants": 0,
        "missing_quote_instants": 0, "missing_simultaneous_instants": 0, "missing_frames": 0,
    }
    assert report["local_reopen_verified"] and report["budget_seconds"] == 300
    assert report["missed_slots"] == report["unmatched_frames"] == 0
    assert fake.clock == 300 and fake.started == 1 and fake.closed
    tape, segments = reopen(fake)
    assert len(segments) == 2
    for symbol, segment in zip(SYMBOLS, segments, strict=True):
        meta = archive.inspect(segment)
        assert meta["symbol"] == symbol and meta["end_ms"] - meta["start_ms"] == 300_000
        rows = [e["data"] for e in archive.replay(segment) if e["kind"] == "depth"]
        assert [row["sampled_ms"] for row in rows] == [f.at_ms for f in tape.frames]
        assert [row["update_id"] for row in rows] == [
            f.symbols[symbol].book.update_id for f in tape.frames
        ]
    assert pilot.run(SHA)[1]["stage"] == "launch" and fake.started == 1


def test_late_clock_never_fills_missed_slots(fake):
    fake.mode = "late"
    code, result = pilot.run(SHA)
    assert code == 1 and result["missed_slots"] == 1 and result["status"] == "differences"
    assert [f.at_ms for f in reopen(fake)[0].frames] == [T, T + 4250]


def test_an_extra_aud_instant_remains_in_the_originals(fake):
    fake.mode = "extra_quote"
    code, result = pilot.run(SHA)
    assert code == 1 and result["status"] == result["archive_comparison"] == "differences"
    assert result["timing"]["missing_quote_instants"] == result["timing"]["missing_frames"] == 1
    assert result["timing"]["missing_depth_instants"] == 0 and result["missed_slots"] == 0
    assert result["local_reopen_verified"]
    for segment in reopen(fake)[1]:
        assert any(e["kind"] == "aud_quote" and e["available_ms"] == T + 1
                   for e in archive.replay(segment))


@pytest.mark.parametrize("mode", ["cold", "no_depth"])
def test_unavailable_inputs_preserved(fake, mode):
    fake.mode = mode
    code, result = pilot.run(SHA)
    assert result["recorded_conditions"][f"{BTC}:missing_depth"] == (1 if mode == "cold" else 3)
    assert result["timing"]["complete_inputs"] == (2 if mode == "cold" else 0)
    assert reopen(fake)[0].frames[0].symbols[BTC].book is None
    if mode == "no_depth":
        assert code == 2 and result["status"] == "incomplete"


@pytest.mark.parametrize(("mode", "stage"), [
    ("empty", "archives"), ("backwards", "observation"), ("interrupt", "observation"),
    ("timeout", "observation"), ("reopen", "offline_comparison"),
])
def test_no_retry_or_error_details_after_a_failed_start(fake, monkeypatch, capsys, mode, stage):
    fake.mode = mode
    if mode == "reopen":
        monkeypatch.setattr(risk_evidence, "load_pair", lambda *a: (b"PRIVATE", [], {}))
    assert pilot.main() == 2
    out = capsys.readouterr()
    assert not out.err and json.loads(out.out) == {
        "scope": pilot.SCOPE, "status": "incomplete", "stage": stage,
    }
    assert (fake.logs / "recording.partial").exists() and fake.closed
    if stage in ("archives", "offline_comparison"):
        assert json.loads((fake.logs / "window.json").read_bytes()) == {
            "start_ms": T, "end_ms": T + 6000, "revision": SHA,
        }
    assert not (fake.logs / "summary.json").exists()
    assert pilot.run(SHA)[1]["stage"] == "launch" and fake.started == 1


def test_deadline_includes_setup(fake, monkeypatch):
    fake.mode = "stuck"
    timeout = asyncio.timeout
    monkeypatch.setattr(asyncio, "timeout", lambda seconds: timeout(0))
    assert pilot.run(SHA)[1]["stage"] == "observation"
    assert fake.started == 1 and fake.clock == 0


@pytest.mark.parametrize("mode", ["no_flag", "different", "platform", "missing", "invalid"])
def test_launch_guards_precede_file_creation(fake, monkeypatch, mode):
    if mode == "no_flag":
        monkeypatch.delenv("AUTOTRADER_M4_PILOT")
    if mode == "platform":
        pilot.sys.platform = "linux"
    if mode == "missing":
        fake.marker.unlink()
    if mode == "different":
        fake.marker.write_bytes(b"c" * 40)
    if mode == "invalid":
        fake.marker.write_bytes(b"main")
    assert pilot.run("main" if mode == "invalid" else SHA)[1]["stage"] == "launch"
    assert not fake.data.exists() and not fake.logs.exists() and not fake.started


def test_no_custom_duration_or_paths(fake, capsys):
    pilot.sys.argv += ["--seconds", "PRIVATE"]
    assert pilot.main() == 2 and not fake.started
    assert json.loads(capsys.readouterr().out)["stage"] == "arguments"


def test_no_existing_evidence_overwritten(fake):
    fake.data.mkdir()
    old = fake.data / "observation.db"
    old.write_bytes(b"PRIVATE")
    assert pilot.run(SHA)[1]["stage"] == "storage"
    assert not fake.started and old.read_bytes() == b"PRIVATE"


def test_split_only_size_limits_and_keep_contiguous_windows(monkeypatch):
    def capture(db, symbol, start, end):
        if end - start > 2:
            raise ValueError("Archive limit exceeded. Split the time window.")
        return f"{symbol}-{start}-{end}".encode()

    monkeypatch.setattr(pilot, "capture", capture)
    assert pilot._archives(None, 0, 4) == [
        b"BTCUSDT-0-2", b"BTCUSDT-2-4", b"ETHUSDT-0-2", b"ETHUSDT-2-4",
    ]
    monkeypatch.setattr(pilot, "MAX_ARCHIVE_BYTES", 20)
    with pytest.raises(ValueError, match="combined"):
        pilot._archives(None, 0, 4)


@pytest.mark.parametrize("expire", [True, False])
def test_sleep_deadline_and_normal_wakeup_both_allow_worker_teardown(
    fake, monkeypatch, expire,
):
    timeout = asyncio.timeout
    private = pilot.observe_feeds

    def timer(seconds):
        fake.deadline = timeout(seconds)
        return fake.deadline

    @asynccontextmanager
    async def borrowed(*args):
        async with private(*args) as feeds:
            advance = pilot.sleep

            async def pause(delay):
                await advance(delay)
                if fake.clock == pilot.SECONDS and expire:
                    fake.deadline.reschedule(asyncio.get_running_loop().time())
                    await asyncio.Event().wait()

            monkeypatch.setattr(pilot, "sleep", pause)
            try:
                yield feeds
            finally:
                assert fake.deadline.expired() or fake.deadline.when() is None
                await asyncio.sleep(0)

    monkeypatch.setattr(asyncio, "timeout", timer)
    monkeypatch.setattr(pilot, "observe_feeds", borrowed)
    assert pilot.run(SHA)[0] == 0 and fake.closed and fake.clock == 6
