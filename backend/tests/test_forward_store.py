"""Fault injection at the journal and simulated account publication boundaries."""

import zlib
from contextlib import closing
from decimal import Decimal

import pytest
from test_forward_accounts import T, tape

from app.forward import store
from app.observer.prices import INTERVAL

PIN = "1"*40
LATER = T+80*INTERVAL


@pytest.fixture(scope="module")
def rows():
    return tape([100]*4+[101]*31)


def opened(root):
    j = store.Journal(root, PIN, T)
    j.begin()
    for name in ("market.db", "depth.db"):
        (root/name).write_bytes(name.encode())
    return j


def append(j, raw):
    return j.accept(raw, lambda _: [{"state": "no_quote"}], lambda: None)


@pytest.mark.parametrize("clean", [True, False])
def test_pause_and_abrupt_recovery_keep_ledgers_scores_and_cut_the_window(tmp_path, rows, clean):
    with closing(opened(tmp_path)) as j:
        for r in rows[:31]:
            view = append(j, r)
        assert view["credit"] == 0 and view["samples"] == 31
        a = j.run.profiles[0].accounts["momentum"]
        assert a.closed == 1 and len(a.trades) == 2
        cash = a.paper.account.cash_aud
        assert Decimal(a.view({"minute": {}})["summary"]["net_aud"]) == cash-50
        account = view["profiles"][0]["accounts"][0]
        assert Decimal(account["summary"]["minute_aud"]) == 0
        assert account["summary"]["hour_aud"] is None
        if clean:
            j.pause()
        with pytest.raises(ValueError):
            j.begin()
    with closing(store.Journal(tmp_path, PIN, rows[31]["at_ms"])) as restored:
        assert restored.identity == view["run_id"] and restored.active is not clean
        assert [p.view({}) for p in j.run.profiles] == [p.view({}) for p in restored.run.profiles]
        assert restored.run.profiles[0].accounts["momentum"].paper.account.cash_aud == cash
        with pytest.raises(ValueError):
            append(restored, rows[31])
        restored.begin()
        current = append(restored, rows[31])
        assert "interrupted_window" in current["gap_reasons"]
        assert all(x["summary"]["minute_aud"] is None for p in current["profiles"]
                   for x in p["accounts"])
        assert restored.run.profiles[0].accounts["momentum"].closed == 1
        restored.pause()
    with closing(store.Journal(tmp_path, PIN, LATER)) as again:
        assert again.run.count == 32 and again.identity == view["run_id"]


@pytest.mark.parametrize("committed", [False, True])
def test_interrupted_publication_cannot_reissue_settlement(tmp_path, rows, monkeypatch, committed):
    def crash(*_):
        raise OSError("simulated power loss")

    write = store._write

    def staged(*args):
        write(*args)
        crash()

    with closing(opened(tmp_path)) as j:
        append(j, rows[0])
        with monkeypatch.context() as patch:
            if committed:
                patch.setattr(j, "_publish", crash)
            else:
                patch.setattr(store, "_write", staged)
            with pytest.raises(OSError):
                append(j, rows[1])
        assert j.next.exists() and j.failed
        with pytest.raises(ValueError):
            append(j, rows[2])
    with closing(store.Journal(tmp_path, PIN, rows[2]["at_ms"])) as again:
        assert not again.next.exists() and again.run.count == 1+int(committed)
        again.begin()
        append(again, rows[2])
        a = again.run.profiles[0].accounts["btc"]
        assert not a.paper.pending and len(a.trades) == int(committed)
        assert (a.paper.account.cash_aud < 50) is committed
        assert (not a.paper.account.fees_aud) is not committed
        with pytest.raises(ValueError):
            append(again, rows[2])
    with closing(store.Journal(tmp_path, PIN, LATER)) as restored:
        assert restored.run.count == 2+int(committed)


@pytest.mark.parametrize("fault", [
    "anchor", "next", "missing", "empty", "truncate", "modified", "schema", "db",
    "sidecar", "clock", "revision", "emergency", "flag", "lost_seal", "lost_ledger",
])
def test_unverified_recovery_never_starts_a_replacement_run(tmp_path, rows, fault):
    with closing(opened(tmp_path)) as j:
        append(j, rows[0])
        if fault == "emergency":
            j.emergency()
        elif fault not in ("missing", "empty"):
            j.pause()
        if fault == "anchor":
            j.anchor.write_text("a"*64)
        if fault == "next":
            j.next.write_bytes(b"short")
        if fault == "missing":
            (tmp_path/"depth.db").unlink()
        if fault == "empty":
            (tmp_path/"market.db").write_bytes(b"")
        if fault == "truncate":
            j.db.execute("DELETE FROM events WHERE seq=4")
        if fault == "modified":
            j.db.execute("UPDATE events SET data=? WHERE seq=3", (b"broken",))
        if fault == "schema":
            j.db.execute("CREATE TABLE injected(n int)")
        if fault == "db":
            (tmp_path/"market.db").write_bytes(b"replacement")
        if fault == "sidecar":
            (tmp_path/"market.db-wal").touch()
        if fault == "flag":
            (tmp_path/"STOP").touch()
    if fault == "lost_seal":
        j.anchor.unlink()
    if fault == "lost_ledger":
        (tmp_path/"ledger.db").unlink()
    with pytest.raises(ValueError):
        store.Journal(tmp_path, "2"*40 if fault == "revision" else PIN,
                      T if fault == "clock" else LATER)


def test_replay_rejects_changed_outputs_even_with_recomputed_storage_checksums(tmp_path, rows):
    with closing(opened(tmp_path)) as j:
        append(j, rows[0])
        before = j.db.execute("SELECT digest FROM events WHERE seq=2").fetchone()[0]
        row = store._unpack(j.db.execute("SELECT data FROM events WHERE seq=3").fetchone()[0])
        row["result"]["profiles"]["Baseline"]["accounts"]["cash"]["point"]["equity"] = "90"
        data = zlib.compress(store.encode(row).encode("ascii"))
        digest = store._link(before, data)
        j.anchor.write_text(digest)
        j.db.execute("UPDATE events SET data=?,digest=? WHERE seq=3", (data, digest))
    with pytest.raises(ValueError):
        store.Journal(tmp_path, PIN, LATER)


def test_guard_refusal_before_commit_retires_writer_and_discards_decision(tmp_path, rows):
    def reject():
        raise ValueError("lease lost")

    with closing(opened(tmp_path)) as j:
        with pytest.raises(ValueError, match="lease lost"):
            j.accept(rows[0], lambda _: [], reject)
        assert j.failed and j.seq == 2
        with pytest.raises(ValueError):
            append(j, rows[1])
    with closing(store.Journal(tmp_path, PIN, LATER)) as recovered:
        assert recovered.run.count == 0


@pytest.mark.parametrize("raw", [b'{} ', b'{"a":0,"a":1}', b" "*2_000_001])
def test_bounded_canonical_storage(raw):
    with pytest.raises(ValueError):
        store._unpack(zlib.compress(raw))
    with pytest.raises(ValueError):
        store._unpack(zlib.compress(b"{}")+b"tail")
