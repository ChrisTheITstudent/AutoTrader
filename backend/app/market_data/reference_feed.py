"""Redundant public reference-price monitoring; no substitution of execution data."""

import asyncio
import logging
import time
from typing import Any, Protocol

from sqlalchemy.engine import Engine

from app.db import record_event
from app.market_data.kraken_reference import SecondarySource
from app.market_data.models import FeedError
from app.market_data.reference_models import (
    AGREEMENT_TTL_MS,
    MAX_COMPARISON_SKEW_MS,
    PAIRS,
    PRIMARY,
    SECONDARY,
    PriceObservation,
    ReferenceDecision,
    ReferencePolicy,
    deviation_bps,
    fresh,
)
from app.market_data.reference_storage import save_reference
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

    def available(self, current: int, stale_ms: int) -> PriceObservation | None:
        return (
            self.observation
            if self.state == "observing" and fresh(self.observation, current, stale_ms)
            else None
        )

    async def run(self) -> None:
        verified_at: float | None = None
        delay = float(POLL_SECONDS)
        while True:
            wait = float(POLL_SECONDS)
            try:
                if (
                    verified_at is None
                    or time.monotonic() - verified_at >= METADATA_RECHECK_SECONDS
                ):
                    self.state = "verifying"
                    await self.source.discover(self.symbol)
                    verified_at = time.monotonic()
                item = await self.source.fetch(self.symbol)
                if item.symbol != self.symbol or item.source != SECONDARY:
                    raise FeedError("invalid_secondary_provenance")
                if self.observation:
                    old = self.observation
                    if (
                        item.trade_id < old.trade_id
                        or item.trade_ms < old.trade_ms
                        or (
                            item.trade_id == old.trade_id
                            and (item.price != old.price or item.trade_ms != old.trade_ms)
                        )
                    ):
                        raise FeedError("secondary_trade_regressed")
                removed = await asyncio.to_thread(save_reference, self.engine, item)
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
                verified_at = None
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
            decision = policy.evaluate(current, primaries.get(symbol), secondary)
            previous = self.decisions.get(symbol)
            self.decisions[symbol] = decision
            self.evaluated_ms[symbol] = current
            if previous is None or (previous.state, previous.reason) != (
                decision.state,
                decision.reason,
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
            decision = self.decisions.get(symbol)
            # GET requests don't mutate selection state; fail closed if worker/evaluator stalls.
            valid = bool(
                self.enabled
                and decision
                and decision.selected
                and 0 <= current - self.evaluated_ms[symbol] <= DECISION_MAX_AGE_MS
                and fresh(decision.selected, current, self.primary_stale_ms)
                and (
                    (decision.selected.source == PRIMARY and primary is not None)
                    or (
                        decision.selected.source == SECONDARY
                        and secondary is not None
                        and decision.last_agreement_ms is not None
                        and 0 <= current - decision.last_agreement_ms <= AGREEMENT_TTL_MS
                    )
                )
            )
            if (
                valid
                and primary
                and secondary
                and (
                    abs(primary.trade_ms - secondary.trade_ms) <= MAX_COMPARISON_SKEW_MS
                    and deviation_bps(primary.price, secondary.price) > self.max_deviation_bps
                )
            ):
                valid = False
            if valid and decision and decision.selected and decision.selected.source == SECONDARY:
                anchor = self.policies[symbol].anchor_price
                if (
                    not secondary
                    or not anchor
                    or (deviation_bps(anchor, secondary.price) > self.max_deviation_bps)
                ):
                    valid = False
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
