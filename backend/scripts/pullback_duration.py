"""Short matched dips. Compare fixed synthetic exits without changing any control."""

import json
import sys
from dataclasses import replace
from decimal import Context, Decimal, localcontext
from itertools import product

from app.backtest.design import BASE, STRESS, Window
from app.backtest.replay import Row
from app.exits.adaptive import ARMS, STEPS, compare, prepare_reviews
from app.exits.paths import PRACTICE, REVIEWS, window
from scripts.adaptive_exits import _paired

DIP_MS = REVIEWS[2] - 500
STARTS = (5500, 6000, 6500, DIP_MS)
DURATIONS = (500, 1000, 1500)
SIZES = (90, 150)
DIRECTIONS = ("rebound", "decline")


def path(duration: int, cents: int, direction: str, *, start: int = DIP_MS) -> Window:
    """An identical rise, one flat-bottomed dip, then symmetric changes in USDT cents."""
    if (type(start) is not int or start not in STARTS
            or duration not in DURATIONS or cents not in SIZES or direction not in DIRECTIONS
            or type(duration) is not int or type(cents) is not int):
        raise ValueError("unknown pullback design")
    source = window(len(PRACTICE))
    ticks = list(source.ticks)
    sign = 1 if direction == "rebound" else -1
    for i in range(6, len(ticks)):
        at = i * 500
        price = 10100 if at < 5000 else 10300
        if at >= start:
            price -= cents
        if at >= start + duration:
            stages = sum(at >= stage for stage in (10000, 12000, 14000, 16000))
            price += sign * (cents + stages * 40)
        ticks[i] = replace(ticks[i], btc=f"{price // 100}.{price % 100:02d}")
    return replace(source, name=f"{duration}-{cents}-{direction}", ticks=tuple(ticks))


def matched(left: Row, right: Row, *, start: int = DIP_MS) -> None:
    """A request at divergence still sees only the earlier tick. Its fill can differ."""
    split = start + left["duration_ms"]
    if (left["duration_ms"] != right["duration_ms"]
            or left["dip_cents"] != right["dip_cents"]
            or (left["direction"], right["direction"]) != DIRECTIONS):
        raise ValueError("unmatched duration pair")
    for a, b in zip(left["runs"], right["runs"], strict=True):
        if min(a["request"], b["request"]) <= split and any(
            a[key] != b[key] for key in ("request", "mark", "peak", "gap", "reason")
        ):
            raise ValueError("decision sees a later direction")
        if any(r["fill"] is not None and r["fill"] < split for r in (a, b)) and any(
            a[key] != b[key] for key in ("fill", "realised", "fees", "net")
        ):
            raise ValueError("settled sale changed")


def summary(cases: list[Row]) -> list[Row]:
    expected = list(product(DURATIONS, SIZES, DIRECTIONS))
    if [(c["duration_ms"], c["dip_cents"], c["direction"]) for c in cases] != expected or any(
        tuple((r["rule"], r["step_ms"]) for r in c["runs"]) != ARMS for c in cases
    ):
        raise ValueError("incomplete duration comparison")
    groups: list[tuple[int | None, str, list[Row]]] = [(None, "all", cases)]
    groups.extend((d, "all", [c for c in cases if c["duration_ms"] == d]) for d in DURATIONS)
    groups.extend((None, s, [c for c in cases if c["direction"] == s]) for s in DIRECTIONS)
    result = []
    for duration, direction, members in groups:
        for i, (rule, step) in enumerate(ARMS):
            rows = [c["runs"][i] for c in members]
            values = [Decimal(r["net"]) for r in rows]
            # compare() verifies every reservation and every FOK reply before publication.
            sold = sum(r["status"] == "Sold" for r in rows)
            missed = sum(r["status"] == "Marked open" for r in rows)
            rejected = sum(r["status"] == "Rejected" for r in rows)
            if rejected or sold + missed != len(rows):
                raise ValueError("unverified duration order")
            result.append(dict(
                duration_ms=duration, direction=direction, rule=rule, step_ms=step,
                paths=len(rows), sold=sold, fok_unfilled=missed, rejected=rejected,
                gains=sum(v > 0 for v in values), losses=sum(v < 0 for v in values),
                mean_aud=format(sum(values) / len(rows), ".14f"),
                worst_aud=format(min(values), "f"),
                max_drawdown_pct=format(max(Decimal(r["drawdown"]) for r in rows), "f"),
                vs_control=_paired(rows, [c["runs"][0] for c in members]),
                vs_cadence=_paired(rows, [c["runs"][STEPS.index(step)] for c in members]),
            ))
    return result


def check(*, start: int = DIP_MS) -> Row:
    profiles: list[Row] = [dict(name=name, cases=[]) for name in ("Baseline", "Stress")]
    with localcontext(Context(prec=160)):
        for duration, cents, direction in product(DURATIONS, SIZES, DIRECTIONS):
            data = prepare_reviews(path(duration, cents, direction, start=start))
            for profile, costs in zip(profiles, (BASE, STRESS), strict=True):
                case = compare(data, costs)
                case.update(duration_ms=duration, dip_cents=cents, direction=direction)
                if direction == "decline":
                    matched(profile["cases"][-1], case, start=start)
                profile["cases"].append(case)
        for profile in profiles:
            profile["summary"] = summary(profile["cases"])
            profile["replays"] = sum(c["replays"] for c in profile["cases"])
    return dict(source="synthetic", initial_aud="50.00", activated=False, credit=0,
                profiles=profiles)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("synthetic pullback duration comparison takes no arguments")
    print(json.dumps(check(), sort_keys=True, separators=(",", ":")))
