import hashlib
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine

from app.db import Base, make_engine
from app.market_data import archive
from app.market_data.archive import capture, inspect, line, replay, save
from app.market_data.micro_models import AggregateTrade, BookQuote
from app.market_data.micro_storage import save_micro
from app.market_data.models import Candle
from app.market_data.storage import save_closed

TS = 1_800_000_000_000
SYM = "BTCUSDT"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    db = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(db)
    try:
        yield db
    finally:
        db.dispose()


def trade(i: int, received: int, symbol: str = SYM) -> AggregateTrade:
    return AggregateTrade(symbol, i, TS, "1.00000001", "2", False, i, i, received, None, "rest")


def test_determinism_time_window_and_delayed_recovery(engine: Engine) -> None:
    save_micro(
        engine,
        [
            trade(4, TS + 4),
            trade(1, TS + 1),
            trade(2, TS + 1),
            trade(5, TS + 5),
            trade(6, TS + 2, "ETHUSDT"),
        ],
        [BookQuote(SYM, 3, "1", "2", "3", "4", TS + 1)],
    )
    raw = capture(engine, SYM, TS + 1, TS + 5)
    assert raw == capture(engine, SYM, TS + 1, TS + 5)
    assert inspect(raw)["missing_internal_trade_ids"] == 1
    assert list(replay(raw, through_ms=TS)) == []
    assert [e["kind"] for e in replay(raw, through_ms=TS + 1)] == ["quote", "trade", "trade"]
    events = list(replay(raw))
    assert [e["data"]["trade_id"] for e in events[1:]] == [1, 2, 4]
    assert events[-1]["data"]["price"] == "1.00000001"
    assert events[-1]["data"]["trade_ms"] == TS
    assert events[-1]["available_ms"] == TS + 4


def test_candles_gated_by_ingestion_and_gap(engine: Engine, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.market_data.storage.time.time_ns", lambda: (TS + 200_000) * 1_000_000)
    save_closed(
        engine,
        [
            Candle(SYM, t, t + 59999, "1", "2", "1", "2", "1", "1", 2, True)
            for t in (TS, TS + 120_000)
        ],
    )
    raw = capture(engine, SYM, TS, TS + 300_000)
    assert inspect(raw)["missing_internal_minutes"] == 1
    assert list(replay(raw, through_ms=TS + 199_999)) == []
    assert len(list(replay(raw, through_ms=TS + 200_000))) == 2


def test_binance_exchange_clock_ahead_of_receipt(engine: Engine):
    item = AggregateTrade(SYM, 1, TS, "1", "1", True, 1, 1, TS, TS + 500, "websocket")
    save_micro(engine, [item], [])
    raw = capture(engine, SYM, TS, TS + 501)
    assert list(replay(raw, through_ms=TS + 499)) == []
    assert list(replay(raw))[0]["available_ms"] == TS + 500


def test_publish_once_and_replay_after_database_loss(engine: Engine, tmp_path: Path):
    save_micro(engine, [trade(1, TS)], [])
    raw = capture(engine, SYM, TS, TS + 1)
    path = tmp_path / "data" / "test.atmarket"
    assert save(path, raw)["events"] == 1
    with pytest.raises(FileExistsError):
        save(path, raw)
    Base.metadata.drop_all(engine)
    assert list(replay(path.read_bytes())) == list(replay(raw))
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize(
    "fault",
    [
        "corrupt",
        "truncated",
        "duplicate",
        "reverse",
        "early",
        "bad_price",
        "wrong_symbol",
        "extra_field",
        "unknown_version",
    ],
)
def test_reject_before_emitting_any_event(engine: Engine, fault: str) -> None:
    save_micro(engine, [trade(1, TS), trade(2, TS + 1)], [])
    raw = capture(engine, SYM, TS, TS + 2)
    meta, first, second, trailer = raw.splitlines(keepends=True)
    if fault == "corrupt":
        raw = raw.replace(b"1.00000001", b"1.00000002")
    elif fault == "truncated":
        raw = raw[:-1]
    else:
        event = json.loads(second)
        if fault == "early":
            event["available_ms"] = TS
        elif fault == "bad_price":
            event["data"]["price"] = "-1"
        elif fault == "wrong_symbol":
            event["data"]["symbol"] = "ETHUSDT"
        elif fault == "extra_field":
            event["data"]["extra"] = "unexpected"
        elif fault == "unknown_version":
            meta = meta.replace(b"market.v1", b"market.v2")
        second = line(event)
        if fault == "duplicate":
            second = first
        if fault == "reverse":
            first, second = second, first
        body = meta + first + second
        raw = body + line({"count": 2, "sha256": hashlib.sha256(body).hexdigest()})
    with pytest.raises(ValueError):
        next(replay(raw))


def test_limits_never_silently_truncate(engine: Engine, monkeypatch: pytest.MonkeyPatch):
    with pytest.raises(ValueError):
        capture(engine, SYM, TS, TS + 1)
    save_micro(engine, [trade(1, TS), trade(2, TS)], [])
    for symbol, end in (("UNSUPPORTED", TS + 1), (SYM, TS), (SYM, TS + 3_600_001)):
        with pytest.raises(ValueError):
            capture(engine, symbol, TS, end)
    monkeypatch.setattr(archive, "MAX_EVENTS", 1)
    with pytest.raises(ValueError, match="Split"):
        capture(engine, SYM, TS, TS + 1)
    monkeypatch.setattr(archive, "MAX_BYTES", 100)
    with pytest.raises(ValueError):
        capture(engine, SYM, TS, TS + 1)


def test_cli_offline_round_trip_and_refusal_to_overwrite(
    engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts.market_archive import main

    save_micro(engine, [trade(1, TS), trade(2, TS + 1)], [])
    output = tmp_path / "test.atmarket"
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", str(engine.url))
    monkeypatch.setattr(
        "sys.argv",
        [
            "market_archive",
            "export",
            str(output),
            "--symbol",
            SYM,
            "--end-ms",
            str(TS + 2),
        ],
    )
    assert main() == 0
    first = json.loads(capsys.readouterr().out)
    assert main() == 1
    assert "already exists" in capsys.readouterr().err
    monkeypatch.setenv("AUTOTRADER_DATABASE_URL", "invalid://must-never-connect")
    monkeypatch.setattr("sys.argv", ["market_archive", "verify", str(output)])
    assert main() == 0 and json.loads(capsys.readouterr().out) == first
    monkeypatch.setattr(
        "sys.argv",
        [
            "market_archive",
            "replay",
            str(output),
            "--through-ms",
            str(TS),
        ],
    )
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["data"]["trade_id"] == 1
    output.write_bytes(output.read_bytes()[:-10])
    assert main() == 1
    assert capsys.readouterr().out == ""


def test_soak_archive_requires_observations_for_each_symbol(engine: Engine, tmp_path: Path):
    from app.config import Settings
    from scripts.market_data_soak import check_archives

    save_micro(engine, [trade(1, TS)], [])
    result = check_archives(Settings(database_url=str(engine.url)), tmp_path, TS, TS + 1)
    assert result[SYM]["verified"]
    assert not result[SYM]["streams_present"]
    assert result["ETHUSDT"]["verified"] is False
    assert not (tmp_path / "ETHUSDT.atmarket").exists()


def test_invalid_depth_never_replayed(engine: Engine):
    from app.market_data.depth_storage import save_depth

    sample = {
        "symbol": SYM,
        "update_id": 2,
        "event_ms": TS,
        "received_ms": TS + 1,
        "bids": [["2", "1"], ["3", "1"]],
        "asks": [["4", "1"]],
        "known_bid_levels": 2,
        "known_ask_levels": 1,
        "snapshot_limit_per_side": 1000,
        "display_levels_per_side": 20,
    }
    save_depth(engine, sample, TS + 2)
    with pytest.raises(ValueError):
        capture(engine, SYM, TS, TS + 3)


def test_quote_archive_bounds_and_provenance(engine: Engine) -> None:
    from app.market_data.aud_quote import AudQuote, save_quote

    quote = AudQuote(TS, TS + 5, "1.5", "1.501", "10", "3")
    save_quote(engine, quote)
    save_quote(engine, quote)
    with pytest.raises(ValueError, match="No symbol"):
        capture(engine, SYM, TS, TS + 10)
    save_micro(engine, [trade(1, TS + 1)], [])
    assert inspect(capture(engine, SYM, TS, TS + 5))["format"] == archive.FORMAT
    raw = capture(engine, SYM, TS, TS + 10)
    info = inspect(raw)
    assert info["format"] == archive.QUOTE_FORMAT
    assert info["full_minutes_complete"] is None
    assert info["counts"]["kraken_spot/aud_quote"] == 1
    assert len(list(replay(raw, through_ms=TS + 4))) == 1
    assert list(replay(raw))[-1]["data"]["ask"] == "1.501"
    assert info["availability_spans"]["kraken_spot/aud_quote"]["leading_ms"] == 5


def test_strict_closed_minutes(engine: Engine, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from scripts.market_archive import main

    monkeypatch.setattr("app.market_data.storage.time.time_ns", lambda: (TS + 120001) * 1000000)
    save_closed(engine, [
        Candle(SYM, TS + 60000, TS + 119999, "1", "2", "1", "2", "1", "1", 2, True)
    ])
    path = tmp_path / "window.atmarket"
    monkeypatch.setattr("sys.argv", ["archive", "verify", str(path), "--require-full-minutes"])
    path.write_bytes(capture(engine, SYM, TS, TS + 180000))
    info = inspect(path.read_bytes())
    assert info["missing_internal_minutes"] == 0
    assert info["missing_open_ms"] == [TS, TS + 120000]
    assert main() == 1
    path.write_bytes(capture(engine, SYM, TS + 1, TS + 179999))
    assert inspect(path.read_bytes())["expected_full_minutes"] == 1
    assert main() == 0


def test_endurance_split_checks_cross_segment_gaps(engine: Engine, tmp_path: Path):
    from scripts.market_data_soak import check_symbol

    save_micro(engine, [trade(1, TS), trade(3, TS + 300000)], [])
    report = check_symbol(engine, tmp_path, SYM, TS, TS + 600000)
    assert report["verified"] and report["events"] == 2
    assert len(report["segments"]) == 2
    assert report["segments"][0]["end_ms"] == report["segments"][1]["start_ms"] == TS + 300000
    assert report["missing_internal_trade_ids"] == 1
    assert len(report["missing_open_ms"]) == 10


def test_final_candle_drain_preserves_hour(engine, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from scripts import market_data_soak as soak

    close = TS + 3_600_000
    measured = close + 332
    waits = []
    fake = SimpleNamespace(time_ns=lambda: (close + 10_000) * 1_000_000, sleep=waits.append)
    monkeypatch.setattr(soak, "time", fake)
    start, end = soak.archive_bounds(TS, measured)
    assert (start, end) == (TS + 332, close + 10_000)
    assert waits == [9.668]
    opened = close - 60_000
    save_micro(engine, [trade(i, TS + i * 120_000) for i in range(1, 30)], [])
    monkeypatch.setattr("app.market_data.storage.time.time_ns", lambda: (close + 2000) * 1_000_000)
    save_closed(engine, [Candle(SYM, opened, close - 1, "1", "2", "1", "2", "1", "1", 2, True)])
    before = soak.check_symbol(engine, tmp_path, SYM, start, measured)
    (tmp_path / "after").mkdir()
    after = soak.check_symbol(engine, tmp_path / "after", SYM, start, end, measured)
    assert before["missing_open_ms"] == [*after["missing_open_ms"], opened]
    assert after["expected_full_minutes"] == before["expected_full_minutes"] == 59
    assert after["full_minutes_complete"] is False
    assert after["segments"][-1]["end_ms"] == end
    assert list(replay(capture(engine, SYM, opened, end), through_ms=measured)) == []


def test_archive_cutoff_ignores_shutdown_and_rejects_clock_jumps(monkeypatch):
    from types import SimpleNamespace

    from scripts import market_data_soak as soak

    waits = []
    fake = SimpleNamespace(time_ns=lambda: TS * 1_000_000, sleep=waits.append)
    monkeypatch.setattr(soak, "time", fake)
    assert soak.archive_bounds(TS, TS + 119999) == (TS, TS + 119999)
    assert not waits
    with pytest.raises(ValueError):
        soak.archive_bounds(TS, TS + 60000)
    fake.time_ns = lambda: (TS + 120000) * 1_000_000
    with pytest.raises(ValueError):
        soak.archive_bounds(TS, TS + 60000)


def test_reject_drain_across_an_extra_close(engine, tmp_path):
    from scripts.market_data_soak import check_symbol

    with pytest.raises(ValueError, match="changed required minutes"):
        check_symbol(engine, tmp_path, SYM, TS, TS + 70000, TS + 59999)
