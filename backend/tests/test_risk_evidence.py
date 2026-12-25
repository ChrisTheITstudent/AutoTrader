"""Preserve original decisions and archive bytes privately, including genuine gaps."""

import hashlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from provider_rig import SYMBOLS, Rig, T

from app.market_data import archive
from app.paper.history import encode
from app.risk.recording import Feeds, Recorder, digest
from scripts import risk_evidence as evidence

SOURCE = {"source": "synthetic", "revision": "a" * 40}
RUN = "private_trial"
FILES = {"manifest.json", "decisions.json", "segment-000000.atmarket", "segment-000001.atmarket"}


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    root = tmp_path / "data"
    monkeypatch.setattr(evidence, "DATA_DIR", root)
    return root / f"m4-{RUN}"


def sample(*, backup=False, veto=False, skip=False):
    rig = Rig()
    try:
        rec = Recorder(Feeds(rig.candles, rig.reference, rig.aud, rig.depth))
        for i in range(3):
            t = T + 300 * i
            rig.tick(t, backup_quote=backup and i == 1)
            if veto and i == 1:
                rig.aud.conflict_id = rig.aud.highest.trade_id
            if not skip or i != 1:
                rec.sample(t, orders_known=not (veto and i == 1))
        return rec.export(), rig.segments()
    finally:
        rig.close()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def test_manifest_records_both_windows_and_distinct_file_and_body_digests(folder):
    raw, segments = sample(veto=True)
    result = evidence.save(RUN, raw, segments, **SOURCE)
    pin = result["manifest_sha256"]
    assert {p.name for p in folder.iterdir()} == FILES
    if os.name == "posix":
        assert all(p.stat().st_mode & 0o077 == 0 for p in (folder, *folder.iterdir()))
    data = (folder / "manifest.json").read_bytes()
    assert pin == sha(data)
    meta = json.loads(data)
    assert meta["format"] == "autotrader.risk-evidence.v1"
    assert meta["declared_source"] == "synthetic" and meta["declared_revision"] == "a" * 40
    assert (meta["start_ms"], meta["end_ms"]) == (T, T + 601)
    assert meta["recording"] == {
        "file": "decisions.json", "size": len(raw), "file_sha256": sha(raw),
    }
    for data, entry, symbol in zip(segments, meta["archives"], SYMBOLS, strict=True):
        assert (entry["start_ms"], entry["end_ms"]) == (T, T + 601)
        assert entry["symbol"] == symbol and entry["size"] == len(data)
        assert entry["body_sha256"] == archive.inspect(data)["sha256"]
        assert entry["file_sha256"] == sha(data) != entry["body_sha256"]
        assert (folder / entry["file"]).read_bytes() == data
    assert evidence.load_pair(RUN, pin) == (raw, segments, result)
    counts = result["comparison"]["recorded_conditions"]
    assert counts["unknown_orders"] == counts["aud_disagreement"] == 1


@pytest.mark.parametrize("problem", ["receipt", "venue", "gap"])
def test_unmatched_originals_survive_for_diagnosis(problem):
    raw, segments = sample(backup=problem == "venue", skip=problem == "gap")
    if problem == "receipt":
        tape = json.loads(raw)["tape"]
        tape["frames"][1]["aud"]["trade"]["received_ms"] -= 1
        raw = encode(dict(tape=tape, sha256=digest(tape))).encode("ascii")
    report = evidence.save(RUN, raw, segments, **SOURCE)
    assert evidence.load_pair(RUN, report["manifest_sha256"]) == (raw, segments, report)
    comparison = report["comparison"]
    assert comparison["status"] == "differences"
    if problem == "gap":
        assert comparison["missing_frames"] == 1
    else:
        issue = "aud_receipt_mismatch" if problem == "receipt" else "quote_venue_mismatch"
        assert comparison["mismatches"] == {issue: 1}


@pytest.mark.parametrize("bad", ["", ".", "../old", "nested/name", "A\\B", "C:1", "x" * 65])
def test_run_is_never_a_path(bad, folder):
    with pytest.raises(ValueError):
        evidence.save(bad, *sample(), **SOURCE)
    assert not folder.parent.exists()


@pytest.mark.parametrize("bad", ["source", "revision", "recording", "one_market", "digest"])
def test_invalid_input_never_reserves_a_destination(folder, bad):
    raw, segments = sample()
    options = SOURCE.copy()
    if bad in options:
        options[bad] = "unknown"
    elif bad == "recording":
        raw = b'{"stage":"complete","passed":true}'
    elif bad == "one_market":
        segments.pop()
    else:
        segments[-1] = segments[-1][:-1]
    with pytest.raises(ValueError):
        evidence.save(RUN, raw, segments, **options)
    assert not folder.exists()


def test_two_writers_never_mix_their_evidence(folder):
    sources = [sample(), sample(skip=True)]

    def writer(pair):
        try:
            return evidence.save(RUN, *pair, **SOURCE)
        except FileExistsError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(writer, sources))
    assert results.count(None) == 1
    winner = 1 - results.index(None)
    report = results[winner]
    assert evidence.load_pair(RUN, report["manifest_sha256"]) == (*sources[winner], report)
    assert {p.name for p in folder.iterdir()} == FILES


@pytest.mark.parametrize("name", sorted(FILES))
@pytest.mark.parametrize("change", ["missing", "corrupt"])
def test_lost_or_corrupted_member_refuses_reopen(folder, name, change):
    pin = evidence.save(RUN, *sample(), **SOURCE)["manifest_sha256"]
    path = folder / name
    if change == "missing":
        path.unlink()
    else:
        path.write_bytes(b"!" + path.read_bytes()[1:])
    with pytest.raises((ValueError, OSError)):
        evidence.load_pair(RUN, pin)


def test_changed_valid_recording_or_resealed_pair_cannot_use_the_original_pin(folder):
    pin = evidence.save(RUN, *sample(), **SOURCE)["manifest_sha256"]
    other = evidence.save("other", *sample(skip=True), **SOURCE)
    new_folder = folder.parent / "m4-other"
    (folder / "decisions.json").write_bytes((new_folder / "decisions.json").read_bytes())
    with pytest.raises(ValueError):
        evidence.load_pair(RUN, pin)
    (folder / "manifest.json").write_bytes((new_folder / "manifest.json").read_bytes())
    with pytest.raises(ValueError):
        evidence.load_pair(RUN, pin)
    assert pin != other["manifest_sha256"]


@pytest.mark.parametrize("change", [
    "path", "size", "order", "bounds", "format", "extra", "trailer", "flood",
])
def test_even_a_supplied_new_digest_cannot_validate_false_metadata(folder, change):
    evidence.save(RUN, *sample(), **SOURCE)
    path = folder / "manifest.json"
    meta = json.loads(path.read_bytes())
    if change == "path":
        meta["recording"]["file"] = "../decisions.json"
    elif change == "size":
        meta["archives"][0]["size"] += 1
    elif change == "order":
        meta["archives"].reverse()
    elif change == "bounds":
        meta["end_ms"] -= 1
    elif change == "format":
        meta["format"] = "unrecognised"
    elif change == "flood":
        meta["archives"] = [{}] * (evidence.MANIFEST_LIMIT // 128 + 1)
    elif change == "extra":
        meta["permission"] = True
    data = encode(meta).encode("ascii") + (b" " if change == "trailer" else b"")
    path.write_bytes(data)
    with pytest.raises(ValueError):
        evidence.load_pair(RUN, sha(data))


@pytest.mark.parametrize("change", ["extra", "symbolic", "hardlink", "folder", "root"])
def test_additional_files_and_redirects_are_rejected(folder, change, tmp_path):
    pin = evidence.save(RUN, *sample(), **SOURCE)["manifest_sha256"]
    if change == "extra":
        (folder / "stale").touch()
    elif change == "hardlink":
        os.link(folder / "decisions.json", tmp_path / "outside")
    else:
        if os.name == "nt":
            pytest.skip("Windows symlink creation may require developer privileges")
        original = {"symbolic": folder / "decisions.json", "folder": folder,
                    "root": folder.parent}[change]
        target = original.rename(tmp_path / "elsewhere")
        original.symlink_to(target, target_is_directory=target.is_dir())
    with pytest.raises(ValueError):
        evidence.load_pair(RUN, pin)


@pytest.mark.parametrize("at", ["decisions.json", "segment-000001.atmarket", "manifest.pending"])
def test_interrupted_and_incomplete_writes_cannot_be_reused(folder, at, monkeypatch):
    pair = sample()
    original = evidence._write

    def interrupt(path, data):
        original(path, data[:-1] if path.name == at else data)

    with monkeypatch.context() as patch:
        patch.setattr(evidence, "_write", interrupt)
        with pytest.raises(ValueError):
            evidence.save(RUN, *pair, **SOURCE)
    assert not (folder / "manifest.json").exists()
    with pytest.raises((ValueError, OSError)):
        evidence.load_pair(RUN, "0" * 64)
    with pytest.raises(FileExistsError):
        evidence.save(RUN, *pair, **SOURCE)


def test_interruption_after_link_cannot_count_as_complete(folder, monkeypatch):
    original = os.link

    def interrupt(src, dst):
        original(src, dst)
        raise InterruptedError

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", interrupt)
        with pytest.raises(InterruptedError):
            evidence.save(RUN, *sample(), **SOURCE)
    pin = sha((folder / "manifest.json").read_bytes())
    with pytest.raises(ValueError):
        evidence.load_pair(RUN, pin)


@pytest.mark.parametrize("gap", [True, False])
def test_cli_works_after_removing_source_files(tmp_path, monkeypatch, capsys, gap):
    raw, segments = sample(skip=gap)
    paths = [tmp_path / f"PRIVATE_CONTENT_{i}" for i in range(3)]
    for path, data in zip(paths, [raw, *segments], strict=True):
        path.write_bytes(data)
    args = ["test", "save", RUN, "--source", "synthetic", "--revision", "a" * 40]
    monkeypatch.setattr(sys, "argv", [*args, *map(str, paths)])
    assert evidence.main() == int(gap)
    output = capsys.readouterr()
    assert not output.err and "PRIVATE" not in output.out and RUN not in output.out
    saved = json.loads(output.out)
    assert saved.pop("storage") == "saved" and "trade_id" not in output.out
    for path in paths:
        path.unlink()
    args = ["test", "verify", RUN, "--sha256", saved["manifest_sha256"]]
    monkeypatch.setattr(sys, "argv", args)
    assert evidence.main() == int(gap)
    verified = json.loads(capsys.readouterr().out)
    assert verified.pop("storage") == "verified" and verified == saved
    monkeypatch.setattr(sys, "argv", [*args[:-1], "b" * 64])
    assert evidence.main() == 2
    failure = capsys.readouterr()
    assert not failure.err and "incomplete" in failure.out and RUN not in failure.out


@pytest.mark.parametrize("phase", ["publish", "verify"])
def test_changed_bytes_during_check_prevent_success(folder, monkeypatch, phase):
    pair = sample()
    if phase == "verify":
        report = evidence.save(RUN, *pair, **SOURCE)
    name = "_publish" if phase == "publish" else "_describe"
    original = getattr(evidence, name)

    def change(*args):
        result = original(*args)
        member = folder / "segment-000000.atmarket"
        data = member.read_bytes()
        member.write_bytes(data[:-1] + b"!")
        return result

    monkeypatch.setattr(evidence, name, change)
    with pytest.raises(ValueError):
        if phase == "publish":
            evidence.save(RUN, *pair, **SOURCE)
        else:
            evidence.load_pair(RUN, report["manifest_sha256"])


def test_cli_never_repeats_names_on_argument_failure(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["evidence", "save", RUN, "--source", "PRIVATE_INPUT"])
    with pytest.raises(SystemExit) as exc:
        evidence.main()
    assert exc.value.code == 2
    output = capsys.readouterr()
    assert "PRIVATE_INPUT" not in output.err and RUN not in output.err
