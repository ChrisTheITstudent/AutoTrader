"""Redundant public reference-price monitoring; no substitution of execution data."""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any, Protocol

from sqlalchemy.engine import Engine

from app.db import record_event
from app.market_data.kraken_reference import SecondarySource
from app.market_data.models import FeedError
from app.market_data.reference_models import (
    AGREEMENT_TTL_MS,
    PAIRS,
    PRIMARY,
    SECONDARY,
    TERTIARY,
    PriceObservation,
    ReferenceDecision,
    ReferencePolicy,
    fresh,
)
from app.market_data.reference_storage import record_reference
from app.market_data.source import now_ms

logger = logging.getLogger(__name__)
POLL_SECONDS = 5
EVALUATION_SECONDS = 1
METADATA_RECHECK_SECONDS = 1800
DECISION_MAX_AGE_MS = 2500


class PrimarySource(Protocol):
    def snapshot(self, timestamp: int | None = None) -> dict[str, Any]: ...


async def audit(engine: Engine, kind: str, details: dict[str, Any]) -> None:
    try:
        await asyncio.to_thread(record_event, engine, kind, details)
    except Exception:
        logger.warning("reference_audit_unavailable")


class SecondaryWorker:
    def __init__(self, engine: Engine, source: SecondarySource, symbol: str) -> None:
        self.engine, self.source, self.symbol = engine, source, symbol
        self.observation: PriceObservation | None = None
        self.state = "starting"
        self.error: str | None = None
        self.failures = 0
        self.metadata_until = 0.0

    def available(self, current: int, stale_ms: int) -> PriceObservation | None:
        return (
            self.observation
            if self.state == "observing" and time.monotonic() < self.metadata_until
            and fresh(self.observation, current, stale_ms)
            else None
        )

    async def run(self) -> None:
        delay = float(POLL_SECONDS)
        while True:
            wait = float(POLL_SECONDS)
            try:
                margin = min(30.0, METADATA_RECHECK_SECONDS / 2)
                if time.monotonic() >= self.metadata_until - margin:
                    refreshing = time.monotonic() < self.metadata_until
                    if not refreshing:
                        self.state = "verifying"
                    await self.source.discover(self.symbol)
                    self.metadata_until = time.monotonic() + METADATA_RECHECK_SECONDS
                    if refreshing:
                        await audit(self.engine, "reference.metadata_revalidated", {
                            "source": SECONDARY, "symbol": self.symbol,
                        })
                item = await self.source.fetch(self.symbol)
                if time.monotonic() >= self.metadata_until:
                    raise FeedError("secondary_metadata_expired")
                if item.symbol != self.symbol or item.source != SECONDARY:
                    raise FeedError("invalid_secondary_provenance")
                if self.observation and item.regresses(self.observation):
                    raise FeedError("secondary_trade_regressed")
                # A successful REST poll confirms the latest trade again. The
                # cache retains its first receipt and event time never advances.
                removed, _ = await asyncio.to_thread(
                    record_reference, self.engine, item, check_latest=self.observation is None,
                )
                if removed:
                    await audit(self.engine, "reference.retention_pruned", {"rows": removed})
                if self.state != "observing":
                    await audit(
                        self.engine, "reference.secondary_observing", {"symbol": self.symbol}
                    )
                self.observation, self.state, self.error = item, "observing", None
                delay = float(POLL_SECONDS)
            except asyncio.CancelledError:
                self.state = "stopped"
                raise
            except Exception as exc:
                self.state = "reconnecting"
                self.error = exc.reason if isinstance(exc, FeedError) else type(exc).__name__
                self.failures += 1
                self.metadata_until = 0.0
                wait = max(delay, exc.retry_after if isinstance(exc, FeedError) else 0)
                await audit(
                    self.engine,
                    "reference.secondary_retry",
                    {
                        "symbol": self.symbol,
                        "reason": self.error,
                        "retry_seconds": wait,
                    },
                )
                delay = min(delay * 2, 60)
            await asyncio.sleep(wait)


class StreamingSource(Protocol):
    async def discover(self, symbol: str) -> None: ...
    def stream(self, symbol: str) -> AsyncGenerator[PriceObservation, None]: ...


class StreamingWorker:
    """A separate fault domain: latest observation in memory, one sampled write/second."""

    def __init__(self, engine: Engine, source: StreamingSource, symbol: str) -> None:
        self.engine, self.source, self.symbol = engine, source, symbol
        self.observation: PriceObservation | None = None
        self.state = "starting"
        self.error: str | None = None
        self.failures = 0

    def available(self, current: int, stale_ms: int) -> PriceObservation | None:
        return (
            self.observation
            if self.state == "observing" and fresh(self.observation, current, stale_ms)
            else None
        )

    async def accept(self, item: PriceObservation, persist: bool) -> bool:
        """Only a new stream event may refresh availability or advance the sample clock."""
        if item.source != TERTIARY or item.symbol != self.symbol:
            raise FeedError("invalid_tertiary_provenance")
        old = self.observation
        if old and item.regresses(old):
            raise FeedError("tertiary_trade_regressed")
        if old and item.trade_id == old.trade_id:
            return False
        if persist or old is None:
            removed, original = await asyncio.to_thread(
                record_reference, self.engine, item, check_latest=old is None,
            )
            if removed:
                await audit(
                    self.engine, "reference.retention_pruned",
                    {"source": TERTIARY, "symbol": self.symbol, "rows": removed},
                )
            if original is not None:
                # Keep the first receipt for diagnostics and ordering. A replay
                # does not establish that this connection is observing new trades.
                if old is None:
                    self.observation = original
                return False
        if self.state != "observing":
            await audit(
                self.engine, "reference.secondary_observing",
                {"symbol": self.symbol, "source": TERTIARY},
            )
        self.observation, self.state, self.error = item, "observing", None
        return True

    async def run(self) -> None:
        delay = float(POLL_SECONDS)
        while True:
            wait = float(POLL_SECONDS)
            try:
                self.state = "verifying"
                await self.source.discover(self.symbol)
                last_saved = -float("inf")
                # Revalidate on the active connection. Never use expired metadata.
                clock = asyncio.get_running_loop()
                expires = clock.time() + METADATA_RECHECK_SECONDS
                margin = min(30.0, METADATA_RECHECK_SECONDS / 2)
                async with asyncio.timeout_at(expires) as deadline:
                    async with aclosing(self.source.stream(self.symbol)) as stream:
                        async for item in stream:
                            if clock.time() >= expires - margin:
                                await self.source.discover(self.symbol)
                                expires = clock.time() + METADATA_RECHECK_SECONDS
                                deadline.reschedule(expires)
                                await audit(
                                    self.engine, "reference.metadata_revalidated",
                                    {"source": TERTIARY, "symbol": self.symbol},
                                )
                            stamp = time.monotonic()
                            persist = stamp - last_saved >= 1
                            if not await self.accept(item, persist):
                                continue
                            if persist:
                                last_saved = stamp
                            if fresh(item, now_ms(), 15_000):
                                delay = float(POLL_SECONDS)
                raise FeedError("okx_stream_closed")
            except asyncio.CancelledError:
                self.state = "stopped"
                raise
            except Exception as exc:
                self.state = "reconnecting"
                self.error = exc.reason if isinstance(exc, FeedError) else type(exc).__name__
                self.failures += 1
                wait = max(delay, exc.retry_after if isinstance(exc, FeedError) else 0)
                await audit(
                    self.engine, "reference.secondary_retry",
                    {"source": TERTIARY, "symbol": self.symbol, "reason": self.error,
                     "retry_seconds": wait},
                )
                delay = min(delay * 2, 60)
            await asyncio.sleep(wait)


class RedundantReferenceFeed:
    def __init__(
        self,
        engine: Engine,
        primary: PrimarySource,
        secondary: SecondarySource,
        symbols: tuple[str, ...],
        enabled: bool,
        primary_stale_seconds: int,
        max_deviation_bps: int,
        tertiary: StreamingSource | None = None,
    ) -> None:
        self.engine, self.primary, self.enabled = engine, primary, enabled
        self.symbols = symbols
        self.primary_stale_ms = primary_stale_seconds * 1000
        self.max_deviation_bps = max_deviation_bps
        self.workers = {
            symbol: SecondaryWorker(engine, secondary, symbol)
            for symbol in symbols
            if symbol in PAIRS
        }
        self.tertiary_workers = {
            symbol: StreamingWorker(engine, tertiary, symbol)
            for symbol in symbols if symbol in PAIRS and tertiary is not None
        }
        self.policies = {
            symbol: ReferencePolicy(symbol, self.primary_stale_ms, max_deviation_bps)
            for symbol in symbols
        }
        self.decisions: dict[str, ReferenceDecision] = {}
        self.evaluated_ms: dict[str, int] = {}
        self.transitions = 0
        self.fallback_entries = 0

    def primary_observations(self, current: int) -> dict[str, PriceObservation]:
        observed = {}
        for item in self.primary.snapshot(current)["symbols"]:
            symbol = item["symbol"]
            trade = item["trade"]
            if symbol not in PAIRS or not item["trade_fresh"] or trade is None:
                continue
            if trade["symbol"] != symbol or trade["origin"] != "websocket":
                continue
            observed[symbol] = PriceObservation(
                PRIMARY,
                symbol,
                symbol,
                PAIRS[symbol][0],
                "USDT",
                "aggregate_trade",
                trade["trade_id"],
                trade["trade_ms"],
                trade["received_ms"],
                trade["price"],
            )
        return observed

    async def step(self, timestamp: int | None = None) -> None:
        current = now_ms() if timestamp is None else timestamp
        primaries = self.primary_observations(current)
        for symbol, policy in self.policies.items():
            worker = self.workers.get(symbol)
            secondary = worker.available(current, self.primary_stale_ms) if worker else None
            third = self.tertiary_workers.get(symbol)
            tertiary = third.available(current, self.primary_stale_ms) if third else None
            decision = policy.evaluate(current, primaries.get(symbol), secondary, tertiary)
            previous = self.decisions.get(symbol)
            self.decisions[symbol] = decision
            self.evaluated_ms[symbol] = current
            if previous is None or (
                previous.state, previous.reason,
                previous.selected.source if previous.selected else None
            ) != (
                decision.state, decision.reason,
                decision.selected.source if decision.selected else None
            ):
                self.transitions += 1
                if decision.state == "fallback" and (
                    previous is None or previous.state != "fallback"
                ):
                    self.fallback_entries += 1
                await audit(
                    self.engine,
                    "reference.selection_transition",
                    {
                        "symbol": symbol,
                        "from": previous.state if previous else None,
                        "to": decision.state,
                        "reason": decision.reason,
                        "selected_source": decision.selected.source if decision.selected else None,
                        "previous_source": (
                            previous.selected.source if previous and previous.selected else None
                        ),
                        "last_agreement_ms": decision.last_agreement_ms,
                        "divergence_bps": decision.divergence_bps,
                    },
                )

    def snapshot(self, timestamp: int | None = None) -> dict[str, Any]:
        current = now_ms() if timestamp is None else timestamp
        primaries = self.primary_observations(current) if self.enabled else {}
        data = []
        for symbol in self.symbols:
            worker = self.workers.get(symbol)
            secondary = worker.available(current, self.primary_stale_ms) if worker else None
            primary = primaries.get(symbol)
            third = self.tertiary_workers.get(symbol)
            tertiary = third.available(current, self.primary_stale_ms) if third else None
            policy = self.policies[symbol]
            observations = policy.observations(current, primary, secondary, tertiary)
            disagreement, _ = policy.compare(observations)
            current_backups: dict[str, PriceObservation] = {
                item.source: item for item in observations if item.source != PRIMARY
            }
            decision = self.decisions.get(symbol)
            # GET requests do not mutate policy; invalidate on any new disagreement or outage.
            evaluation_fresh = (
                symbol in self.evaluated_ms
                and 0 <= current - self.evaluated_ms[symbol] <= DECISION_MAX_AGE_MS
            )
            valid = bool(
                self.enabled and decision and decision.selected and evaluation_fresh
                and not disagreement and fresh(decision.selected, current, self.primary_stale_ms)
                and (
                    (decision.selected.source == PRIMARY and primary is not None)
                    or (
                        policy.eligible(current, current_backups.get(decision.selected.source))
                        and policy.eligible(current, decision.selected)
                    )
                )
            )
            backup_venues = []
            for source, venue in ((SECONDARY, worker), (TERTIARY, third)):
                if venue is None:
                    continue
                sample = venue.observation
                anchor = policy.agreements.get(source)
                reason = policy.qualification(current, sample)
                if not self.enabled:
                    reason = "disabled"
                elif venue.state != "observing":
                    reason = venue.state
                elif source not in current_backups and reason == "qualified":
                    reason = "source_unavailable"
                elif disagreement:
                    reason = "venue_disagreement"
                elif not evaluation_fresh:
                    reason = "evaluation_expired"
                backup_venues.append({
                    "source": source,
                    "state": venue.state if self.enabled else "disabled",
                    "fresh": source in current_backups and self.enabled,
                    "qualification": reason,
                    "eligible": source in current_backups and reason == "qualified",
                    "last_agreement_ms": anchor[0] if anchor else None,
                    "trade_id": sample.trade_id if sample else None,
                    "trade_ms": sample.trade_ms if sample else None,
                    "received_ms": sample.received_ms if sample else None,
                    "price": sample.price if sample else None,
                    "venue_symbol": sample.venue_symbol if sample else None,
                    "failures": venue.failures,
                    "error": venue.error,
                })
            if not self.enabled:
                state, reason = "disabled", "opt_in_required"
            elif decision is None:
                state, reason = "starting", "awaiting_evaluation"
            elif decision.selected and not valid:
                state, reason = "unavailable", "selection_expired_or_source_unavailable"
            else:
                state, reason = decision.state, decision.reason
            data.append(
                {
                    "symbol": symbol,
                    "state": state,
                    "reason": reason,
                    "selected": decision.public()["selected"] if valid and decision else None,
                    "primary_fresh": primary is not None,
                    "secondary_fresh": secondary is not None,
                    "backup_ready": any(item["eligible"] for item in backup_venues),
                    "backup_venues": backup_venues,
                    "secondary": worker.observation
                    and {
                        "source": worker.observation.source,
                        "venue_symbol": worker.observation.venue_symbol,
                        "price": worker.observation.price,
                        "trade_ms": worker.observation.trade_ms,
                        "received_ms": worker.observation.received_ms,
                    }
                    if worker
                    else None,
                    "secondary_state": worker.state if self.enabled and worker else "disabled",
                    "secondary_error": worker.error if worker else None,
                    "secondary_failures": worker.failures if worker else 0,
                    "divergence_bps": decision.divergence_bps if decision else None,
                    "last_agreement_ms": decision.last_agreement_ms if decision else None,
                }
            )
        return {
            "enabled": self.enabled,
            "reference_available": self.enabled
            and all(item["selected"] is not None for item in data),
            "redundancy_ready": self.enabled and all(item["backup_ready"] for item in data),
            "execution_data_available_from_fallback": False,
            "max_deviation_bps": self.max_deviation_bps,
            "agreement_ttl_seconds": AGREEMENT_TTL_MS // 1000,
            "transitions_this_run": self.transitions,
            "fallback_entries_this_run": self.fallback_entries,
            "symbols": data,
        }

    async def evaluate_forever(self) -> None:
        while True:
            try:
                await self.step()
            except Exception as exc:
                self.decisions.clear()
                self.evaluated_ms.clear()
                await audit(
                    self.engine, "reference.evaluation_failed", {"reason": type(exc).__name__}
                )
                logger.warning("reference_evaluation_failed")
            await asyncio.sleep(EVALUATION_SECONDS)

    async def run(self) -> None:
        if not self.enabled:
            return
        async with asyncio.TaskGroup() as group:
            group.create_task(self.evaluate_forever())
            for worker in self.workers.values():
                group.create_task(worker.run())
            for stream_worker in self.tertiary_workers.values():
                group.create_task(stream_worker.run())
