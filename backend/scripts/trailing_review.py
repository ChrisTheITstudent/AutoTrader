"""Offline sensitivity check. No settings, training, promotion or execution."""

import json
import sys
from dataclasses import replace
from decimal import Context, Decimal, localcontext
from itertools import product
from pathlib import Path

from app.backtest.design import BASE, BTC, STRESS, Window
from app.backtest.replay import sha
from app.exits.paths import HOLDOUT, PRACTICE, REVIEWS, window
from app.exits.replay import Episode, Outcome, episode
from app.exits.rules import Reading
from app.midnight.tape import Row

PIN = "32bfaba1cc744caaed05e47d54548bf3dfcda77d213a68c3d5c0311394c781b1"
# Percentage of highest net AUD gain to give back, minimum in AUD cents.
BANDS = ((30, 2), (20, 2), (15, 1), (10, 1), (50, 4))


def select(readings: tuple[Reading, ...], percent: int, cents: int) -> int:
    """Stop at the first eligible review. All variants keep activation at AUD 0.05."""
    if (percent, cents) not in BANDS or tuple(r.at for r in readings) != REVIEWS:
        raise ValueError("unexpected trailing review")
    with localcontext(Context(prec=160)):
        for i, r in enumerate(readings[:-1]):
            gap = max(Decimal(cents), r.peak * percent) / 100
            if r.peak >= Decimal("0.05") and r.peak - r.mark >= gap:
                return i
    return len(readings) - 1


def pairs() -> tuple[Window, ...]:
    """Each pair shares a rise and dip. Only subsequent prices reveal the direction."""
    results = []
    for i, (top, dip) in enumerate(product((180, 300), (20, 30, 40, 50, 60))):
        source = window(len(PRACTICE) + i % 2)
        symbol = source.probes[0].symbol
        for direction in (-1, 1):
            ticks = list(source.ticks)
            moves = (70, top, top - dip, *(top - dip + direction * k for k in (40, 80, 120, 160)))
            for t, move in zip(REVIEWS, moves, strict=True):
                for offset, adjustment in zip((-1, 0, 1, 2), (0, 0, -1, -2), strict=True):
                    n = t // 500 + offset
                    price = format(100 + Decimal(move + adjustment) / 100, ".2f")
                    old = ticks[n]
                    ticks[n] = replace(old, btc=price) if symbol == BTC else replace(old, eth=price)
            results.append(replace(source, name=f"{top}-{dip}-{direction:+}", ticks=tuple(ticks)))
    return tuple(results)


def _compare(cases: tuple[Episode, ...], saved: list[Row] | None) -> list[Row]:
    choices = {band: [select(c.readings, *band) for c in cases] for band in BANDS}
    current = choices[BANDS[0]]
    original = [c.sales[i] for c, i in zip(cases, current, strict=True)]
    if saved is not None:
        for case, sale, row in zip(cases, original, saved, strict=True):
            ref = next(r for r in row["runs"] if r["policy"] == "Trailing")
            if (row["name"] != case.name or row["evidence"] != case.seal
                    or sale.journal != ref["journal"] or sale.net != Decimal(ref["net"])
                    or sale.request != ref["request"] or sale.fill != ref["fill"]):
                raise ValueError("current trailing control changed")
    return [_stats(band, cases, indices, original) for band, indices in choices.items()]


def _stats(
    band: tuple[int, int], cases: tuple[Episode, ...], indices: list[int], original: list[Outcome],
) -> Row:
    chosen = [c.sales[i] for c, i in zip(cases, indices, strict=True)]
    differences = [a.net - b.net for a, b in zip(chosen, original, strict=True)]
    return dict(
        percent=band[0], minimum_cents=band[1], paths=len(chosen),
        mean_aud=sum(r.net for r in chosen) / len(chosen), worst_aud=min(r.net for r in chosen),
        sold=sum(r.fill is not None for r in chosen),
        better=sum(d > 0 for d in differences), worse=sum(d < 0 for d in differences),
        changed_requests=sum(a.request != b.request for a, b in zip(chosen, original, strict=True)),
        by_path={c.name: dict(request=r.request, fill=r.fill, net_aud=r.net, delta_aud=d)
                 for c, r, d in zip(cases, chosen, differences, strict=True)},
    )


def check() -> Row:
    raw = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "exits.json").read_bytes()
    if sha(raw.replace(b"\r\n", b"\n")) != PIN:
        raise ValueError("unverified synthetic exit comparison")
    profiles = []
    with localcontext(Context(prec=160)):
        for costs, saved in zip((BASE, STRESS), json.loads(raw)["profiles"], strict=True):
            existing = tuple(episode(window(len(PRACTICE) + i), costs) for i in range(len(HOLDOUT)))
            extra = tuple(episode(w, costs) for w in pairs())
            for a, b in zip(extra[::2], extra[1::2], strict=True):
                # The journals include later events. Compare only what was already settled.
                if a.readings[:3] != b.readings[:3] or any(
                    (x.request, x.fill, x.net, x.realised) != (y.request, y.fill, y.net, y.realised)
                    for x, y in zip(a.sales[:3], b.sales[:3], strict=True)
                ):
                    raise ValueError("unmatched pullback prefix")
            profiles.append(dict(
                name=saved["name"], original=_compare(existing, saved["scenarios"]),
                paired=_compare(extra, None),
            ))
    return dict(source="synthetic", initial_aud="50.00", credit=0, activated=False,
                profiles=profiles)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("synthetic trailing review takes no arguments")
    print(json.dumps(check(), default=str, sort_keys=True))
