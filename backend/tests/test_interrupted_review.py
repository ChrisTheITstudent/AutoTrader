"""Stationary synthetic copies only. No Windows session, worker or user history."""

import shutil
import sqlite3
from collections import deque
from contextlib import ExitStack, closing
from copy import deepcopy
from dataclasses import asdict, fields, is_dataclass
from decimal import Decimal

import pytest
from provider_rig import BTC, T
from test_forward_accounts import tape

from app.db import MarketAggregateTrade
from app.forward.markets import MarketWatch
from app.forward.store import Journal
from app.horizons import interruption, reader
from app.market_data.depth_storage import save_depth
from scripts.forward_paper import _database
from scripts.windows_forward import _pin, _prior

PIN = "1"*40
LATER = T+100_000


def exact(x):
    """Compare the entire synthetic state, including values hidden by rounding."""
    kind = type(x)
    if kind is Decimal:
        return kind, x.as_tuple()
    if kind is float:
        return kind, x.hex()
    if x is None or kind in (str, int, bool, bytes):
        return kind, x
    if kind is deque:
        return kind, x.maxlen, tuple(map(exact, x))
    if kind in (tuple, list):
        return kind, tuple(map(exact, x))
    if kind in (set, frozenset):
        return kind, frozenset(map(exact, x))
    if kind is dict:
        return kind, {exact(k): exact(v) for k, v in x.items()}
    if is_dataclass(x):
        return kind, {f.name: exact(getattr(x, f.name)) for f in fields(x)}
    assert kind.__module__.startswith("app.")
    return kind, exact(vars(x))


@pytest.fixture(scope="module")
def ticks():
    return tape([100]*4+[101]*20+[102]*10)


@pytest.fixture(scope="module")
def providers(tmp_path_factory, ticks):
    root = tmp_path_factory.mktemp("stores")
    first = ticks[0]
    with ExitStack() as stack:
        market = _database(stack, root/"market.db")
        depth = _database(stack, root/"depth.db")
        with market.begin() as connection:
            connection.execute(MarketAggregateTrade.__table__.insert(),
                               list(first["originals"].values()))
        for book in first["depth"].values():
            save_depth(depth, book, first["at_ms"])
    return root


def write(root, providers, rows, ending=None):
    root.mkdir()
    (root/"RUN.lock").write_bytes(_pin(PIN))
    screen = MarketWatch()
    with closing(Journal(root, PIN, T)) as writer:
        for name in ("market.db", "depth.db"):
            shutil.copyfile(providers/name, root/name)
        writer.begin()
        for row in rows:
            writer.accept(row, screen.snapshot, lambda: None)
        if ending == "pause":
            writer.pause()
        elif ending == "emergency":
            writer.emergency()
        elif ending == "second_open":
            writer._append(dict(kind="open", previous_clean=False))
            writer.accept(tape([100, 100])[1], screen.snapshot, lambda: None)
    return writer


def contents(*roots):
    return [{p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.iterdir()}
            for root in roots]


def test_read_only_rebuild_includes_hidden_model_state(tmp_path, providers, ticks, monkeypatch):
    source, copy = tmp_path/"original", tmp_path/"check #100%"
    writer = write(source, providers, ticks[:2]+ticks[3:])
    shutil.copytree(source, copy)
    before = contents(source, copy)
    seen = []

    class Observe(reader.Follower):
        def __init__(self, *args):
            super().__init__(*args)
            seen.append(self)

    monkeypatch.setattr(interruption, "Follower", Observe)
    connect = sqlite3.connect

    def readonly(url, **kwargs):
        assert url.startswith(copy.as_uri()+"/") and url.endswith("?mode=ro")
        assert kwargs["uri"] and kwargs["timeout"] == 0
        return connect(url, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", readonly)
    result = interruption.review(source, copy, PIN, LATER)
    watch, = seen
    assert (watch.head, watch.identity, watch.seq) == (writer.head, writer.identity, writer.seq)
    assert watch.active and writer.active and watch.seq > 2*reader.BATCH
    assert sum(len(p.accounts) for p in watch.run.profiles) == 24
    expected = exact(writer.run)
    assert exact(watch.run) == expected
    baseline, stress = [min(m["updates"] for m in p.signals.study.summary())
                        for p in writer.run.profiles]
    assert min(baseline, stress) > 0
    assert asdict(result) == dict(samples=33, eligible=writer.run.eligible, missed=1,
                                  baseline_min_updates=baseline, stress_min_updates=stress,
                                  restart_authorised=False)
    # Control: a changed coefficient is invisible in the current dashboard.
    profile = watch.run.profiles[0]
    display = deepcopy(profile.view({}))
    asset = profile.signals.study._assets[BTC]
    asset.ridge = (asset.ridge[0]+1.0, *asset.ridge[1:])
    assert profile.view({}) == display and exact(watch.run) != expected
    with pytest.raises(ValueError):
        _prior(source, "2"*40)
    assert contents(source, copy) == before


@pytest.mark.parametrize("fault", [
    "same", "wrong_revision", "stop", "stage", "journal", "wal_header", "empty",
    "missing", "different", "extra", "wrong_table", "wrong_store", "prefix", "pause",
    "second_open",
    "emergency", "no_ticks", "future", "anchor", "after_source", "after_copy",
])
def test_reject_ambiguous_or_changed_pair(tmp_path, providers, ticks, fault, monkeypatch):
    source, copy = tmp_path/"source", tmp_path/"copy"
    write(source, providers, [] if fault == "no_ticks" else ticks[:1], fault)
    if fault == "wal_header":
        with (source/"depth.db").open("r+b") as db:
            db.seek(18)
            db.write(b"\x02\x02")
        monkeypatch.setattr(sqlite3, "connect", lambda *_a, **_k: pytest.fail("opened WAL"))
    if fault == "wrong_table":
        with closing(sqlite3.connect(source/"depth.db")) as db:
            db.execute("DROP TABLE market_depth_samples")
    if fault == "wrong_store":
        shutil.copyfile(source/"market.db", source/"depth.db")
    if fault == "prefix":
        with closing(sqlite3.connect(source/"ledger.db", isolation_level=None)) as db:
            db.execute("INSERT INTO events SELECT 0,NULL,data,digest FROM events WHERE seq=1")
    if fault == "anchor":
        (source/"ANCHOR").write_bytes(b"0"*64)
    shutil.copytree(source, copy)
    if fault == "same":
        copy = source
    if fault == "stop":
        (source/"STOP").touch()
    if fault == "stage":
        (copy/"ANCHOR.next").write_bytes(b"pending")
    if fault == "journal":
        (source/"market.db-journal").touch()
    if fault == "empty":
        (source/"market.db").write_bytes(b"")
    if fault == "missing":
        (copy/"market.db").unlink()
    if fault == "different":
        with (copy/"market.db").open("ab") as f:
            f.write(b"changed")
    if fault == "extra":
        (copy/"other").touch()
    if fault.startswith("after_"):
        target = source if fault == "after_source" else copy
        real = interruption._replay

        def disturbed(*args):
            result = real(*args)
            (target/"STOP").touch()
            return result

        monkeypatch.setattr(interruption, "_replay", disturbed)
    before = contents(source, copy)
    revision = "2"*40 if fault == "wrong_revision" else PIN
    with pytest.raises(ValueError):
        interruption.review(source, copy, revision, T if fault == "future" else LATER)
    after = contents(source, copy)
    if fault.startswith("after_"):
        assert after[int(fault == "after_copy")].pop("STOP")[1] == b""
    assert before == after
