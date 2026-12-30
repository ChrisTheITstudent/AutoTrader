"""Interruption to protected paper segment. No network, user files or live launcher."""

import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from provider_rig import T
from test_interrupted_review import PIN, contents, exact, write
from test_interrupted_review import providers as providers  # noqa: F401
from test_interrupted_review import ticks as ticks  # noqa: F401

from app.forward.provider_gate import ProviderGate
from app.horizons.interruption import verified_pair
from scripts import continuation_probe, windows_ancestry
from scripts import continued_paper as child
from scripts import forward_paper as paper
from scripts import windows_forward as host

NEW = "2"*40


@pytest.fixture(scope="module")
def original(tmp_path_factory, providers, ticks):
    base = tmp_path_factory.mktemp("original")
    root = base/windows_ancestry.SOURCE
    write(root, providers, ticks[:20])
    return root


@pytest.fixture
def saved(original, tmp_path, monkeypatch):
    checkout = tmp_path/("Forward-"+"a"*32)
    checkout.mkdir()
    source, backup = tmp_path/windows_ancestry.SOURCE, tmp_path/windows_ancestry.CHECKPOINT
    for path in (source, backup):
        shutil.copytree(original, path)
    before = contents(source, backup)
    (tmp_path/"AutoTrader-M13-Forward-v1").mkdir()
    (tmp_path/"AutoTrader-M13-Checkpoint-99").mkdir()
    monkeypatch.setattr(windows_ancestry, "REVISION", PIN)
    monkeypatch.setattr(windows_ancestry, "protect", lambda _: nullcontext(lambda: None))
    monkeypatch.setattr(windows_ancestry, "hold_file", lambda _: nullcontext())
    monkeypatch.setattr(continuation_probe, "verify_platform", Mock())
    monkeypatch.setattr(child, "compare", Mock())
    monkeypatch.setattr(child, "now_ms", lambda: T+100_000)
    monkeypatch.setattr(host, "_lease", None)
    monkeypatch.setattr(host, "_guard_parent", None)
    monkeypatch.setattr(host, "_lock", Mock())
    monkeypatch.setattr(host, "_supervised", lambda: True)
    monkeypatch.setattr(host, "getproxies", lambda: {})
    tty = SimpleNamespace(isatty=lambda: True)
    monkeypatch.setattr(host, "sys", SimpleNamespace(stdin=tty, stdout=tty, stderr=tty))
    summary, parent, files = verified_pair(source, backup, PIN, T+100_000)
    values = (summary.samples, summary.eligible, summary.missed, summary.baseline_min_updates,
              summary.stress_min_updates)
    yield checkout, ",".join(map(str, values)), parent, files
    if host._lease:
        host._lease[2].close()
    assert host._guard_parent is None
    assert contents(source, backup) == before


def test_new_segment_then_clean_reopen_rebuilds_both_segments(saved, ticks, monkeypatch):
    checkout, numbers, parent, _ = saved
    snapshots = []

    async def serve(journal, listener, market, depth, gate):
        assert journal.identity == parent.identity and journal.run.start == T
        assert journal.run.count == 20+len(snapshots)
        assert exact(journal.run) == (snapshots[-1] if snapshots else exact(parent.run))
        view = journal.accept(ticks[journal.run.count], lambda _: [],
                              lambda: paper._guard(journal, gate))
        assert view["credit"] == 0 and view["gap_reasons"] == ["interrupted_window"]
        assert view["samples"] == 21+len(snapshots)
        assert all(row["summary"]["pending"] is False
                   for profile in view["profiles"] for row in profile["accounts"])
        snapshots.append(exact(journal.run))

    monkeypatch.setattr(paper, "serve", serve)
    for mode in ("first", "paused"):
        child._run(checkout, NEW, mode+"."+numbers, object())
        host._lease[2].close()
        host._lease = None
    assert len(snapshots) == 2 and child.compare.call_count == 2


@pytest.mark.parametrize("fault", [
    "platform", "comparison", "counts", "existing", "orphan", "supervision", "stopped",
    "wrong_mode",
])
def test_no_new_segment_on_incomplete_review(saved, fault, monkeypatch):
    checkout, values, _, _ = saved
    root, marker = checkout.parent/host.LINKED, checkout.parent/host.CLAIM
    mode = "first"
    if fault == "platform":
        continuation_probe.verify_platform.side_effect = ValueError
    if fault == "comparison":
        child.compare.side_effect = ValueError
    if fault == "counts":
        values = "1,1,0,1,1"
    if fault == "existing":
        root.mkdir()
    if fault == "orphan":
        marker.write_bytes(b"incomplete")
    if fault == "supervision":
        monkeypatch.setattr(host, "_supervised", lambda: False)
    if fault == "stopped":
        (checkout.parent/"AutoTrader-M13-Forward-v1"/"STOP").touch()
    if fault == "wrong_mode":
        mode = "resume"
    monkeypatch.setattr(child, "_session", Mock(side_effect=AssertionError))
    with pytest.raises(ValueError):
        child._run(checkout, NEW, mode+"."+values, object())
    assert marker.exists() == (fault == "orphan")
    assert root.exists() == (fault == "existing")
    if marker.exists():
        assert marker.read_bytes() == b"incomplete"
    if root.exists():
        assert not list(root.iterdir())


def test_only_one_durable_claim_even_under_competition(saved):
    checkout, _, parent, files = saved
    marker = checkout.parent/host.CLAIM

    def reserve(_):
        try:
            return child._claim(marker, NEW, parent, files, True)
        except FileExistsError:
            return None

    with ThreadPoolExecutor(4) as pool:
        claims = list(pool.map(reserve, range(8)))
    winner, = [c for c in claims if c is not None]
    assert child._claim(marker, NEW, parent, files, False) == winner
    with pytest.raises(ValueError):
        child._claim(marker, "3"*40, parent, files, False)


@pytest.mark.parametrize("fault", ["marker", "archive_stop", "child_stop", "parent"])
def test_change_before_first_publication_retires_the_child(saved, ticks, fault):
    checkout, _, parent, files = saved
    base = checkout.parent
    verify = Mock()
    with pytest.raises(ValueError), child._segment(base, NEW, True, parent, files, verify) as j:
        j.begin()
        if fault == "marker":
            (base/host.CLAIM).write_bytes(b"changed")
        if fault == "archive_stop":
            (base/"AutoTrader-M13-Checkpoint-99"/"STOP").touch()
        if fault == "child_stop":
            (base/host.LINKED/"STOP").touch()
        if fault == "parent":
            verify.side_effect = ValueError
        j.accept(ticks[20], lambda _: [], lambda: paper._guard(j, ProviderGate()))
    assert (base/host.CLAIM).exists() and j.failed
    assert j.seq == (3 if fault.endswith("stop") else 2)


@pytest.mark.parametrize("fault", ["market.next", "ANCHOR.next", "ledger.db-wal",
                                   "depth.db-shm", "missing", "empty"])
def test_guard_requires_exact_live_files_before_new_publication(saved, fault):
    checkout, _, parent, files = saved
    with pytest.raises(ValueError), child._segment(
        checkout.parent, NEW, True, parent, files, lambda: None,
    ) as j:
        j.begin()
        for name in ("market.db", "depth.db"):
            (j.root/name).write_bytes(b"synthetic")
        paper._guard(j, ProviderGate())
        if fault == "missing":
            (j.root/"market.db").unlink()
        elif fault == "empty":
            (j.root/"depth.db").write_bytes(b"")
        else:
            (j.root/fault).touch()
        paper._guard(j, ProviderGate())
    assert j.seq == 2
