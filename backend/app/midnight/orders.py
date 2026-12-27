"""Closed synthetic order evidence. No account, market, timing or order inputs."""

from dataclasses import asdict, dataclass
from functools import lru_cache

from app.backtest.design import BASE, BTC, ETH, STRESS
from app.backtest.tape import Tick, build
from app.midnight.tape import FIRST as FIRST
from app.midnight.tape import STEP as STEP
from app.midnight.tape import Row as Row
from app.midnight.tape import Tape as Tape
from app.midnight.tape import digest, wire
from app.paper.history import LimitDecision
from app.paper.venue import Limit

VERSION = "autotrader.synthetic.midnight-orders.v1"
START, END = FIRST - 4000, FIRST + 2000
PATHS = ("purchase", "sale", "partial", "cancel", "unknown", "emergency", "drawdown", "suspension")


@dataclass(frozen=True, slots=True)
class Plan:
    path: str = "purchase"
    asset: str = BTC
    stress: bool = False

    def __post_init__(self) -> None:
        if (type(self.path) is not str or self.path not in PATHS
                or type(self.asset) is not str or self.asset not in (BTC, ETH)
                or type(self.stress) is not bool):
            raise ValueError("unknown midnight order plan")

    def requests(self) -> tuple[LimitDecision, ...]:
        at = FIRST - STEP
        if self.path in ("sale", "drawdown", "suspension"):
            return (
                LimitDecision("opening", self.asset, "buy", "0.060", FIRST - 2500,
                              Limit("100.02", "FOK")),
                LimitDecision("overnight", self.asset, "sell", "0.060", at,
                              Limit("99.97", "FOK")),
            )
        partial = self.path == "partial"
        return (LimitDecision(
            "overnight", self.asset, "buy", "0.061" if partial else "0.060", at,
            Limit("100.02", "IOC" if partial else "FOK", at if self.path == "cancel" else None),
        ),)

    def ticks(self) -> tuple[Tick, ...]:
        rows = []
        for at in range(START, END + STEP, STEP):
            price = "100.00"
            if self.path == "sale" and at >= FIRST:
                price = "100.10"
            if self.path == "suspension" and at >= FIRST:
                price = "86.00"
            if self.path == "drawdown" and at == FIRST - STEP:
                price = "190.00"
            rows.append(Tick(
                at, btc=price if self.asset == BTC else "100.00",
                eth=price if self.asset == ETH else "100.00",
                ask_qty="0.060" if self.path == "partial" and at >= FIRST else "1",
                orders_known=not (self.path == "unknown" and at >= FIRST),
            ))
        return tuple(rows)


@lru_cache(maxsize=16)
def archives(ticks: tuple[Tick, ...]) -> tuple[Tape, bytes]:
    """Share only the immutable M2 archives and M4 publications of identical invented ticks."""
    return build(ticks)


def _reply(plan: Plan, at: int) -> Row | None:
    # The simulator emits a separate answer, never an instruction to the risk engine.
    latency = 2 * STEP if plan.stress else STEP
    for request in plan.requests():
        if at <= request.decision_ms or at > request.decision_ms + latency:
            continue
        status = "pending" if at < request.decision_ms + latency else "filled"
        if request.order_id == "overnight":
            if plan.path in ("unknown", "emergency", "drawdown", "suspension"):
                status = "unknown" if plan.path == "unknown" else "halt"
            elif status == "filled" and plan.path in ("partial", "cancel"):
                status = "partial" if plan.path == "partial" else "cancelled"
        filled = "0.060" if status in ("filled", "partial") else "0.000"
        cancelled = {"cancelled": "0.060", "partial": "0.001"}.get(status, "0.000")
        remaining = request.quantity if status in ("pending", "unknown", "halt") else "0.000"
        return dict(order_id=request.order_id, status=status, filled=filled, cancelled=cancelled,
                    remaining=remaining, at_ms=at, received_ms=at)
    return None


def record(plan: Plan) -> Tape:
    """One canonical header, thirteen exact emissions and a pre-event midnight barrier."""
    if type(plan) is not Plan:
        raise ValueError("synthetic order plan required")
    plan = Plan(**asdict(plan))
    segments, publications = archives(plan.ticks())
    requests = {o.decision_ms: asdict(o) for o in plan.requests()}
    header = wire(dict(format=VERSION, source="synthetic", start_aud="50.00",
                       plan=asdict(plan), costs=asdict(STRESS if plan.stress else BASE),
                       archives=[digest(s) for s in segments], publications=digest(publications)))
    rows = [header]
    for tick in plan.ticks():
        now = tick.at_ms
        if now == FIRST:
            # Every publication and order reply strictly before FIRST has been emitted.
            rows.append(wire(dict(
                phase=0, kind="closed_before", at_ms=now, received_ms=now,
                through_ms=now - 1, previous=digest(rows[-1]), pending=requests[now - STEP],
                unseen_fills=0, unseen_cancellations=0,
            )))
        rows.append(wire(dict(
            phase=1, kind="input", previous=digest(rows[-1]), tick=asdict(tick),
            request=requests.get(now), reply=_reply(plan, now),
            emergency=plan.path == "emergency" and now == FIRST,
        )))
    return tuple(rows)
