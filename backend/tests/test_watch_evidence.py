"""Use the original display writer and provider decisions. No network or trading."""

import hashlib
import json
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path

import pytest
from provider_rig import Rig, T

from app.observer.prices import INTERVAL, Row, sample
from app.observer.session import SLOTS, Session, encode
from app.watch_replay import evidence
from app.watch_replay.evidence import REVISION, load


def recording(
    root: Path,
    asks: Sequence[int] = (100, 101, 103, 102, 100, 102, 104, 103),
    *,
    status: str = "complete",
    slots: Sequence[int] | None = None,
    backup_quote: bool = False,
    edit: Callable[[Row], None] | None = None,
) -> Path:
    """Write a synthetic closed M13 recording with no full-depth data."""
    root.mkdir(exist_ok=True, parents=True)
    path = root / "samples.ndjson"
    rig = Rig()
    try:
        with path.open("xb") as stream:
            session = Session(T, REVISION, stream)
            indices = range(len(asks)) if slots is None else slots
            for slot, ask in zip(indices, asks, strict=True):
                now = T + slot * INTERVAL
                rig.tick(now, ask=ask, backup_quote=backup_quote, depth_available=False)
                raw = sample(rig.reference, rig.aud, now + 100)
                if edit:
                    edit(raw)
                session.record(raw)
            session.status = status
        with rig.db.connect() as src, closing(sqlite3.connect(root / "public.db")) as dest:
            src.connection.driver_connection.backup(dest)
    finally:
        rig.close()
    session.review(path)
    summary = dict(**session.summary(), local_reopen_verified=True,
                   sha256=session.chain.hexdigest(), revision=REVISION)
    (root / "result.json").write_bytes(encode(summary))
    return root


def _change(root: Path, sql: str) -> None:
    with closing(sqlite3.connect(root / "public.db")) as db, db:
        db.execute(sql)


def _reject(root: Path) -> None:
    with pytest.raises(ValueError, match="^unverified Market watch evidence$"):
        load(root)


@pytest.mark.parametrize(("status", "backup", "source"), [
    ("complete", False, "kraken_spot"), ("stopped", True, "independent_reserve"),
])
def test_recorded_prices_sizes_timing_and_read_only(tmp_path, status, backup, source):
    root = recording(tmp_path / "watch #1", (101, 110), slots=(1, 5), status=status,
                     backup_quote=backup)
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    meta, frames = load(root)
    assert meta["status"] == status and meta["scheduled"] == SLOTS
    assert meta["start_ms"] == T and meta["unsampled_slots"] == SLOTS-2
    assert meta["samples"] == meta["eligible"] == meta["all_three"] == 2
    assert meta["sha256"] == hashlib.sha256(before["samples.ndjson"]).hexdigest()
    assert meta["db_sha256"] == hashlib.sha256(before["public.db"]).hexdigest()
    assert [f.slot for f in frames] == [1, 5]
    for f, ask in zip(frames, (101, 110), strict=True):
        assert f.at_ms == T+INTERVAL*f.slot+100 and f.reasons == ()
        assert f.fx.bid == "1.499" and f.fx.ask == "1.500" and f.source == source
        assert f.fx.ask_qty == f.fx.bid_qty == "100"
        for book in (f.btc, f.eth):
            assert book.bid == f"{ask-1}.99" and book.ask == str(ask)
            assert book.received_ms == f.at_ms-100
            assert book.bid_quantity == book.ask_quantity == "1"
    assert {p.name: p.read_bytes() for p in root.iterdir()} == before


def test_stopped_without_sample(tmp_path):
    meta, frames = load(recording(tmp_path, (), status="stopped"))
    assert meta["eligible"] == 0 and meta["coverage"] == "none" and frames == ()


@pytest.mark.parametrize("change", [
    "DELETE FROM market_book_quotes",
    "DELETE FROM market_aggregate_trades",
    "UPDATE market_aggregate_trades SET price='123'",
    "UPDATE market_aggregate_trades SET origin='rest'",
    "UPDATE market_aggregate_trades SET event_ms=event_ms+101",
    "UPDATE market_book_quotes SET bid=ask",
    "UPDATE market_book_quotes SET ask_quantity='0'",
    "UPDATE market_book_quotes SET received_ms=received_ms+100",
    "UPDATE market_book_quotes SET received_ms=received_ms+101",
    "UPDATE market_book_quotes SET received_ms=received_ms-1901",
])
def test_mismatched_primary_or_unsupported_book_does_not_fill(tmp_path, change):
    root = recording(tmp_path, (102,))
    _change(root, change + " WHERE symbol='BTCUSDT'")
    meta, (f,) = load(root)
    assert meta["all_three"] == 1 and meta["eligible"] == 0
    assert f.btc is None and f.eth and f.fx and f.reasons == ("btc_unavailable",)


@pytest.mark.parametrize("change", [
    "DELETE FROM market_aud_references",
    "UPDATE market_aud_references SET received_ms=received_ms+1",
    "UPDATE market_aud_references SET aud_per_usdt='1.4994'",
    "DELETE FROM market_aud_quotes",
    "UPDATE market_aud_quotes SET ask_qty='2'",
])
def test_fx_requires_the_recorded_trade_and_quote(tmp_path, change):
    root = recording(tmp_path, (100,))
    _change(root, change)
    meta, (f,) = load(root)
    assert meta["all_three"] == 1 and meta["eligible"] == 0
    assert f.fx is f.source is None and f.btc and f.eth and f.reasons == ("aud_unavailable",)


def test_reconfirmed_trade_retains_the_recorded_receipt_and_numeric_price(tmp_path):
    root = recording(tmp_path, (100,))
    _change(root, "UPDATE market_aud_references SET received_ms=received_ms-1,"
                  " aud_per_usdt='1.49950'")
    assert load(root)[0]["eligible"] == 1


@pytest.mark.parametrize("received", [99, 101])
def test_later_book_known_only_on_receipt(tmp_path, received):
    root = recording(tmp_path, (100,))
    _change(root, f"""INSERT INTO market_book_quotes
        SELECT source, symbol, 2, '100.99', '1', '101', '1', received_ms+{received}
        FROM market_book_quotes WHERE symbol='BTCUSDT'""")
    _change(root, f"""INSERT INTO market_aud_quotes
        SELECT source, pair, event_ms+50, received_ms+{received}, bid, ask, bid_qty, ask_qty
        FROM market_aud_quotes""")
    _, (f,) = load(root)
    if received == 99:
        assert f.btc.ask == "101" and f.fx is None
    else:
        assert f.btc.ask == "100" and f.fx


def test_confirmed_backup_trade_with_independent_quote(tmp_path):
    def select_backup(row):
        fx = row["conversion"]
        fx.update(selected_source="btc_markets", trade_fresh=False, trade_transport=None)
        backup = next(v for v in fx["venues"] if v["source"] == "btc_markets")
        trade = dict(source="btc_markets", pair="USDTAUD", native_id="3", trade_ms=T,
                     received_ms=T, aud_per_usdt="1.4995", quantity="100")
        backup.update(state="observing", trade=trade, fresh=True)

    root = recording(tmp_path, (100,), edit=select_backup)
    assert load(root)[0]["eligible"] == 0
    _change(root, f"""INSERT INTO aud_venue_trades VALUES
        ('btc_markets', 'USDTAUD', '3', {T}, {T}, '1.4995', '100')""")
    assert load(root)[0]["eligible"] == 1
    _change(root, "UPDATE aud_venue_trades SET quantity='2'")
    assert load(root)[0]["eligible"] == 0


@pytest.mark.parametrize("delta", [-15001, 101])
def test_withhold_stale_or_future_aud_quote(tmp_path, delta):
    def move_quote(row):
        row["conversion"]["quote"].update(event_ms=T+delta, received_ms=T+delta)

    root = recording(tmp_path, (100,), edit=move_quote)
    _change(root, f"UPDATE market_aud_quotes SET event_ms={T+delta}, received_ms={T+delta}")
    meta, (f,) = load(root)
    assert meta["all_three"] == 1 and not f.complete and f.fx is None


def test_no_execution_from_midpoint_or_fallback(tmp_path):
    def display_only(row):
        fx = row["conversion"]
        fx.update(basis="quote_midpoint", trade_fresh=False)
        btc = row["reference"]["symbols"][0]
        btc.update(state="fallback", primary_fresh=False)
        btc["selected"].update(source="kraken_spot", venue_symbol="XBTUSDT", kind="trade")
        btc["backup_venues"][0].update(eligible=True, qualification="qualified")

    meta, (f,) = load(recording(tmp_path, (100,), edit=display_only))
    assert meta["all_three"] == 1 and meta["eligible"] == 0
    assert f.btc is f.fx is f.source is None and f.eth


@pytest.mark.parametrize("changes", [
    {"revision": "0"*40}, {"sha256": "a"*64}, {"all_three": 0}, {"unsampled_slots": 1},
    {"credit": 1}, {"local_reopen_verified": 1}, {"status": "running"}, {"status": "failed"},
    {"coverage": "full"}, {"btc": 0}, {"extra": 1},
])
def test_rederive_report(tmp_path, changes):
    root = recording(tmp_path, (102,))
    receipt = root / "result.json"
    receipt.write_bytes(encode({**json.loads(receipt.read_bytes()), **changes}))
    _reject(root)


@pytest.mark.parametrize("fault", ["header", "duplicate", "tamper", "truncated", "future"])
def test_reproject_samples_after_rehash(tmp_path, fault):
    root = recording(tmp_path, (103, 102))
    path = root / "samples.ndjson"
    header, one, two = path.read_bytes().splitlines(keepends=True)
    data = {
        "header": header.replace(REVISION.encode(), b"0"*40) + one + two,
        "duplicate": header + one + one,
        "tamper": header + one.replace(b'"primary_fresh":true', b'"primary_fresh":false') + two,
        "truncated": header + one + two[:-1],
        "future": header + one + two.replace(str(T+2100).encode(), str(T+1_800_000).encode()),
    }[fault]
    path.write_bytes(data)
    result = root / "result.json"
    result.write_bytes(encode({**json.loads(result.read_bytes()),
                               "sha256": hashlib.sha256(data).hexdigest()}))
    _reject(root)


@pytest.mark.parametrize("sql", [
    "DROP TABLE market_aud_quotes",
    "CREATE VIEW fake AS SELECT * FROM market_aud_quotes",
    "CREATE TRIGGER fake AFTER DELETE ON market_aud_quotes BEGIN SELECT 1; END",
    "UPDATE market_book_quotes SET ask='NaN'",
    "UPDATE market_book_quotes SET bid='201'",
    "UPDATE market_book_quotes SET received_ms=1",
])
def test_unrecognised_schema_or_invalid_quotes(tmp_path, sql):
    root = recording(tmp_path, (100, 101))
    _change(root, sql)
    _reject(root)


@pytest.mark.parametrize("name", ["public.db-wal", "public.db-journal", "public.db-shm"])
def test_refuse_sidecars(tmp_path, name):
    root = recording(tmp_path, (100,))
    (root / name).touch()
    _reject(root)


def test_refuse_damaged_database_and_oversized_inputs(tmp_path):
    root = recording(tmp_path, (100,))
    path = root / "public.db"
    original = path.read_bytes()
    path.write_bytes(original[:-1])
    _reject(root)
    path.write_bytes(original)
    (root / "result.json").write_bytes(b" " * 2049)
    _reject(root)


def test_reject_replaced_file_during_review(tmp_path, monkeypatch):
    root = recording(tmp_path, (100,))
    read = evidence._read

    def changed(*args):
        result = read(*args)
        (root / "result.json").write_bytes(b"{}")
        return result

    monkeypatch.setattr(evidence, "_read", changed)
    _reject(root)
