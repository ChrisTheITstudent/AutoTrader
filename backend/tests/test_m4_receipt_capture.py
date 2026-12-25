"""Drive actual Kraken acceptance against SQLite with invented messages and no sockets."""

import asyncio
import hashlib
from dataclasses import replace
from threading import Event

import provider_rig
import pytest
from provider_rig import SYMBOLS, Rig, T

from app.market_data import aud_reference
from app.market_data.archive import capture
from app.market_data.aud_reference import AudRate, AudReference, recent_rates
from app.market_data.aud_venues import MAX_RECEIPT_AGE_MS, MAX_TRADE_AGE_MS
from app.risk.recording import Feeds, Recorder
from scripts import risk_evidence
from scripts.m4_receipts import ReceiptTrace, review_saved

FIRST = AudRate(1, T, T, "1.4995")


class Trial:
    def __init__(self, rig, path):
        self.rig, self.path = rig, path
        self.trace = ReceiptTrace()
        self.aud = AudReference(rig.db, rig.aud.source, True, True, True, True, True)
        self.aud.quotes = rig.aud.quotes
        self.recorder = Recorder(Feeds(rig.candles, rig.reference, self.aud, rig.depth))
        original = self.aud.detection.record

        def publish(rate, transport, snapshot):
            # accept calls this after storage, inside its lock, before returning control.
            # The detector's own aggregates intentionally ignore snapshots and repeats.
            original(rate, transport, snapshot)
            self.trace.publish(self.now, rate, transport, snapshot)

        self.aud.detection.record = publish

    async def send(self, rate, transport="rest", *, snapshot=False, delay=0):
        self.now = rate.received_ms + delay
        await self.aud.accept(rate, transport, snapshot)
        if transport == "stream":
            self.aud.stream_state = "observing"
        else:
            self.aud.state = "observing"

    def sample(self, now):
        self.last = now
        self.recorder.sample(now, orders_known=True)
        self.trace.sample(now, rest_observing=self.aud.state == "observing",
                          stream_observing=self.aud.stream_state == "observing")

    def review(self):
        raw = self.recorder.export()
        segments = [capture(self.rig.db, s, T, self.last + 1) for s in SYMBOLS]
        self.rig.close()
        saved = risk_evidence.save("trial", raw, segments, source="synthetic", revision="a" * 40)
        pin = saved["manifest_sha256"]
        log = self.trace.export(pin)
        digest = hashlib.sha256(log).hexdigest()
        self.path.write_bytes(log)
        result = review_saved("trial", pin, self.path.read_bytes(), digest)
        assert result["scope"] == "synthetic_receipts_only"
        assert result["archive_comparison"] == saved["comparison"]["status"]
        assert risk_evidence.load_pair("trial", pin) == (raw, segments, saved)
        return result


@pytest.fixture
def trial(tmp_path, monkeypatch):
    monkeypatch.setattr(risk_evidence, "DATA_DIR", tmp_path / "data")
    rig = Rig()
    try:
        # Only accept() may write AUD trades. Keep the rig's quotes and BTC/ETH inputs.
        with monkeypatch.context() as seed:
            seed.setattr(provider_rig, "save_rate", lambda *_: None)
            rig.tick(T)
        yield Trial(rig, tmp_path / "receipts.json")
    finally:
        rig.close()


def test_rest_reconfirmation_preserves_first_archive_and_stream_duplicates_never_refresh(trial):
    async def exercise():
        await trial.send(FIRST, "stream", snapshot=True)
        trial.sample(T)
        await trial.send(replace(FIRST, received_ms=T + 100), "stream")
        await trial.send(replace(FIRST, received_ms=T + 200), "stream", snapshot=True)
        assert trial.aud.stream_rate == FIRST
        await trial.send(replace(FIRST, received_ms=T + 30000, aud_per_usdt="1.499500"), delay=1)
        trial.sample(T + 30001)
        await trial.send(replace(FIRST, received_ms=T + 60000), delay=1)
        trial.sample(T + MAX_RECEIPT_AGE_MS)
        trial.sample(T + MAX_RECEIPT_AGE_MS + 1)
        end = T + 60000 + MAX_RECEIPT_AGE_MS
        trial.sample(end)
        trial.sample(end + 1)

    asyncio.run(exercise())
    assert trial.aud.detection.report()["updates"] == 0
    assert [row["received_ms"] for row in recent_rates(trial.rig.db, 10)] == [T]
    result = trial.review()
    assert result["archive_comparison"] == "differences"
    assert result["published"] == 3 and result["frames"] == 6
    assert result["selected"] == result["exact_publications"] == 5
    assert result["later_receipts"] == 4 and result["archived_receipt_expired"] == 2
    assert result["rate_text_and_receipt"] == 1 and result["unproven"] == 0


def test_reconfirmation_cannot_renew_trade_time(trial):
    async def exercise():
        await trial.send(FIRST, "stream", snapshot=True)
        trial.sample(T)
        end = T + MAX_TRADE_AGE_MS
        await trial.send(replace(FIRST, received_ms=end - 100))
        trial.sample(end)
        trial.sample(end + 1)

    asyncio.run(exercise())
    result = trial.review()
    assert result["frames"] == 3 and result["published"] == 2
    assert result["selected"] == result["exact_publications"] == 2
    assert result["later_receipts"] == result["archived_receipt_expired"] == 1


@pytest.mark.parametrize("committed", [False, True])
def test_failed_save_or_cancel_after_commit_cannot_publish(trial, monkeypatch, committed):
    async def exercise():
        await trial.send(FIRST, "stream", snapshot=True)
        trial.sample(T)
        loop = asyncio.get_running_loop()
        done, release = asyncio.Event(), Event()
        save = aud_reference.save_rate

        def interrupted(db, rate):
            if not committed:
                raise OSError("synthetic write failure")
            save(db, rate)
            loop.call_soon_threadsafe(done.set)
            release.wait(10)

        monkeypatch.setattr(aud_reference, "save_rate", interrupted)
        task = asyncio.create_task(trial.send(AudRate(2, T + 1, T + 1, "1.4996")))
        try:
            if committed:
                await asyncio.wait_for(done.wait(), 5)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(OSError):
                    await task
        finally:
            release.set()
        assert trial.aud.rate is None and trial.aud.highest == FIRST
        trial.sample(T + 2)

    asyncio.run(exercise())
    assert len(recent_rates(trial.rig.db, 10)) == 1 + int(committed)
    result = trial.review()
    assert result["published"] == 1 and result["later_receipts"] == 0
    assert result["selected"] == result["exact_publications"] == 2
    assert result["archive_comparison"] == "consistent"
