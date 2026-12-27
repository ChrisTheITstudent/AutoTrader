"""Run the fixed synthetic exit comparison offline. No options, training or promotion."""

import json
import sys
from dataclasses import replace
from decimal import Context, Decimal, localcontext
from pathlib import Path

from app.backtest.design import BASE, STRESS, Window
from app.backtest.replay import Row, prepare, sha
from app.exits.adaptive import ARMS, STEPS, compare, prepare_reviews
from app.exits.paths import HOLDOUT, PRACTICE, REVIEWS, window
from scripts.trailing_review import PIN, pairs


def delayed(path: Window, delay: int) -> Window:
    """Shift only post-entry moves, keeping the original clock and final sample."""
    if type(delay) is not int or delay not in (0, 500, 1000, 1500):
        raise ValueError("invalid synthetic delay")
    ticks = tuple(
        replace(path.ticks[i if i < 6 else max(5, i - delay // 500)], at_ms=t.at_ms)
        for i, t in enumerate(path.ticks)
    )
    return replace(path, ticks=ticks)


def controls() -> list[Row]:
    path = Path(__file__).resolve().parents[2] / "frontend" / "src" / "exits.json"
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    if sha(raw) != PIN:
        raise ValueError("unverified synthetic exit comparison")
    saved: list[Row] = json.loads(raw)["profiles"]
    return saved


def verify(case: Row, saved: Row, original_seal: str) -> None:
    ref = next(r for r in saved["runs"] if r["policy"] == "Trailing")
    result = case["runs"][0]
    if (
        saved["evidence"] != original_seal
        or any(case[k] != saved[k] for k in ("name", "symbol", "entry"))
        or (result["rule"], result["step_ms"]) != ("Trailing", 2000)
        or any(result[key] != ref[key] for key in (
            "request", "fill", "journal", "net", "fees", "realised", "drawdown",
        ))
    ):
        raise ValueError("current trailing control changed")


def _matched(left: Row, right: Row) -> None:
    # A decision at 9 s sees through 8.5 s, the last shared observation.
    for a, b in zip(left["runs"], right["runs"], strict=True):
        if min(a["request"], b["request"]) <= REVIEWS[2] + 1500 and any(
            a[k] != b[k] for k in ("request", "reason", "mark", "gap", "peak")
        ):
            raise ValueError("unmatched pullback decision")
        if a["request"] <= REVIEWS[2] and any(
            a[k] != b[k] for k in ("fill", "realised", "fees")
        ):
            raise ValueError("unmatched pullback settlement")


def _paired(rows: list[Row], references: list[Row]) -> Row:
    pairs_ = list(zip(rows, references, strict=True))
    changes = [Decimal(r["net"]) - Decimal(ref["net"]) for r, ref in pairs_]
    return dict(
        better=sum(d > 0 for d in changes), worse=sum(d < 0 for d in changes),
        same=sum(d == 0 for d in changes),
        changed_requests=sum(r["request"] != ref["request"] for r, ref in pairs_),
        mean_delta_aud=format(sum(changes) / len(changes), ".14f"),
    )


def summary(cases: list[Row]) -> list[Row]:
    if any(tuple((r["rule"], r["step_ms"]) for r in c["runs"]) != ARMS for c in cases):
        raise ValueError("incomplete adaptive comparison")
    result = []
    for group, size in (("original", 8), ("delayed", 24), ("timing", 32), ("paired", 20)):
        members = [c for c in cases if (c["group"] in ("original", "delayed")
                                       if group == "timing" else c["group"] == group)]
        if len(members) != size or len({(c["name"], c["delay_ms"]) for c in members}) != size:
            raise ValueError("missing or duplicate adaptive case")
        for i, (rule, step) in enumerate(ARMS):
            rows = [c["runs"][i] for c in members]
            values = [Decimal(r["net"]) for r in rows]
            result.append(dict(
                group=group, rule=rule, step_ms=step, paths=size,
                sold=sum(r["fill"] is not None for r in rows),
                mean_aud=format(sum(values) / size, ".14f"), worst_aud=format(min(values), "f"),
                max_drawdown_pct=format(max(Decimal(r["drawdown"]) for r in rows), "f"),
                vs_control=_paired(rows, [c["runs"][0] for c in members]),
                vs_cadence=_paired(rows, [c["runs"][STEPS.index(step)] for c in members]),
            ))
    return result


def check() -> Row:
    saved = controls()
    profiles: list[Row] = [dict(name=p["name"], cases=[]) for p in saved]
    with localcontext(Context(prec=160)):
        originals = tuple(window(len(PRACTICE) + i) for i in range(len(HOLDOUT)))
        paths = [(delayed(w, d), d, "delayed" if d else "original", i)
                 for i, w in enumerate(originals) for d in (0, 500, 1000, 1500)]
        paths.extend((w, 0, "paired", i) for i, w in enumerate(pairs()))
        for path, delay, group, i in paths:
            seal = prepare(path).seal if group == "original" else ""
            data = prepare_reviews(path)
            for costs, ref, profile in zip((BASE, STRESS), saved, profiles, strict=True):
                case = compare(data, costs)
                case.update(group=group, delay_ms=delay)
                if group == "original":
                    verify(case, ref["scenarios"][i], seal)
                elif group == "paired" and i % 2:
                    _matched(profile["cases"][-1], case)
                profile["cases"].append(case)
        for profile in profiles:
            profile["summary"] = summary(profile["cases"])
            profile["replays"] = sum(c["replays"] for c in profile["cases"])
    return dict(source="synthetic", initial_aud="50.00", activated=False, credit=0,
                profiles=profiles)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("synthetic adaptive exit comparison takes no arguments")
    print(json.dumps(check(), sort_keys=True, separators=(",", ":")))
