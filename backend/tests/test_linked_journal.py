"""Synthetic child journals under a simulated exclusive lease."""

from contextlib import closing
from copy import deepcopy

import pytest
from test_forward_accounts import T, tape
from test_interrupted_review import LATER, PIN, contents, exact

from app.forward import store
from app.forward.accounts import VERSION
from app.forward.linked import LinkedJournal
from app.forward.store import Journal, _file_digest, _unpack
from app.horizons.reader import Follower
from scripts.windows_forward import _pin

NEXT = "2"*40


@pytest.fixture(scope="module")
def rows():
    return tape([100]*4+[101]*30)


def append(writer, row):
    return writer.accept(row, lambda _: [], lambda: None)


def stores(root):
    for name in ("market.db", "depth.db"):
        (root/name).write_bytes(name.encode())


def prepare(tmp_path, rows):
    source, child = tmp_path/"parent", tmp_path/"new #1%"
    for root, revision in ((source, PIN), (child, NEXT)):
        root.mkdir()
        (root/"RUN.lock").write_bytes(_pin(revision))
    with closing(Journal(source, PIN, T)) as original:
        original.begin()
        stores(source)
        for row in rows:
            append(original, row)
    parent = Follower(source, lambda *_: None, PIN)
    while not parent.poll(LATER):
        assert parent.seq < parent.tail
    claim = dict(kind="link", version=VERSION, revision=NEXT, segment="a"*32,
                 run_id=parent.identity, start=T, parent_revision=PIN, parent_seq=parent.seq,
                 parent_head=parent.head, files={p.name: _file_digest(p) for p in source.iterdir()})
    return child, dict(parent=parent, claim=claim)


def test_replay_across_pauses_retains_parent_exactly_once(tmp_path, rows):
    child, args = prepare(tmp_path, rows[:30])
    parent = args["parent"]
    before, state = contents(parent.root), exact(parent.run)
    with closing(LinkedJournal(child, NEXT, LATER, **args, new=True)) as writer:
        assert exact(writer.run) == state and writer.identity == parent.identity
        assert writer.seq == 1 and not writer.active
        header, = writer.db.execute("SELECT data FROM events").fetchone()
        assert _unpack(header) == args["claim"]
        writer.begin()
        stores(child)
        first = append(writer, rows[30])
        assert first["samples"] == 31 and first["start_ms"] == T and first["credit"] == 0
        assert first["gap_reasons"] == ["interrupted_window"]
        assert all(a["summary"]["minute_aud"] is None
                   for p in first["profiles"] for a in p["accounts"])
        assert not append(writer, rows[31])["gap_reasons"]
        writer.pause()
    with pytest.raises(ValueError):
        Journal(child, NEXT, LATER)
    with closing(LinkedJournal(child, NEXT, LATER, **args, new=False)) as restored:
        assert not restored.active and restored.seq == 5
        assert exact(restored.run) == exact(writer.run)
        restored.begin()
        assert append(restored, rows[32])["gap_reasons"] == ["interrupted_window"]
        restored.pause()
    with closing(LinkedJournal(child, NEXT, LATER, **args, new=False)) as again:
        assert again.seq == 8 and again.run.count == 33
        assert exact(again.run) == exact(restored.run)
    assert exact(parent.run) == state and contents(parent.root) == before


def test_first_child_tick_cannot_repeat_a_parent_slot(tmp_path, rows):
    child, args = prepare(tmp_path, rows[:1])
    with closing(LinkedJournal(child, NEXT, LATER, **args, new=True)) as writer:
        writer.begin()
        with pytest.raises(ValueError, match="invalid slot"):
            append(writer, rows[0])
        assert writer.failed and writer.seq == 2


@pytest.mark.parametrize("committed", [False, True])
def test_failed_pause_retains_both_possible_transaction_outcomes(tmp_path, rows, monkeypatch,
                                                                committed):
    child, args = prepare(tmp_path, rows[:1])

    def crash():
        raise OSError("interrupted pause")

    def stage(path, value):
        path.write_text(value)
        crash()

    with closing(LinkedJournal(child, NEXT, LATER, **args, new=True)) as writer:
        writer.begin()
        stores(child)
        append(writer, rows[1])
        if committed:
            monkeypatch.setattr(writer, "_publish", crash)
        else:
            monkeypatch.setattr(store, "_write", stage)
        with pytest.raises(OSError, match="interrupted pause"):
            writer.pause()
        assert writer.failed and writer.next.exists() and writer.seq == 3+int(committed)
    before = contents(child)
    with pytest.raises(ValueError):
        LinkedJournal(child, NEXT, LATER, **args, new=False)
    assert contents(child) == before


@pytest.mark.parametrize("fault", [
    "header_only", "interrupted", "emergency", "staged", "stop", "provider",
    "wrong_parent", "wrong_segment", "wrong_digest", "extra_field", "journal", "ordinary",
    "overwrite", "pin", "second_open", "wal",
])
def test_unsafe_child_is_never_repaired_replaced_or_adopted(tmp_path, rows, fault):
    child, args = prepare(tmp_path, rows[:1])
    journal = (Journal(child, NEXT, T) if fault == "ordinary"
               else LinkedJournal(child, NEXT, LATER, **args, new=True))
    with closing(journal):
        if fault != "header_only":
            journal.begin()
            stores(child)
            append(journal, rows[1])
            if fault == "second_open":
                journal._append(dict(kind="open", previous_clean=False))
            if fault == "emergency":
                journal.emergency()
            elif fault != "interrupted":
                journal.pause()
    claim = deepcopy(args["claim"])
    args["claim"] = claim
    if fault == "staged":
        (child/"ANCHOR.next").write_text("0"*64)
    elif fault == "stop":
        (child/"STOP").touch()
    elif fault == "provider":
        (child/"market.db").write_bytes(b"changed")
    elif fault == "wrong_parent":
        claim["parent_head"] = "0"*64
    elif fault == "wrong_segment":
        claim["segment"] = "b"*32
    elif fault == "wrong_digest":
        claim["files"]["depth.db"] = "c"*64
    elif fault == "extra_field":
        claim["unknown"] = True
    elif fault == "journal":
        (child/"ledger.db-journal").touch()
    elif fault == "wal":
        with (child/"ledger.db").open("r+b") as db:
            db.seek(18)
            db.write(b"\x02\x02")
    elif fault == "pin":
        (child/"RUN.lock").write_bytes(_pin(PIN))
    roots = args["parent"].root, child
    before = contents(*roots)
    with pytest.raises(ValueError):
        LinkedJournal(child, NEXT, LATER, **args, new=fault == "overwrite")
    assert contents(*roots) == before
