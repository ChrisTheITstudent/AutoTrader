"""Persist each sampled decision before display. Do not manufacture missing readings."""

import hashlib
import json
import os
from pathlib import Path
from typing import BinaryIO

from app.observer.prices import DURATION, INTERVAL, Row, project

MAX_LINE = 32 * 1024
SLOTS = DURATION // INTERVAL
CHANNELS = ("btc", "eth", "aud")


def encode(row: Row) -> bytes:
    return (json.dumps(row, ensure_ascii=True, allow_nan=False,
                       sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


class Session:
    def __init__(self, start: int, revision: str, stream: BinaryIO) -> None:
        self.header = dict(version="m13-public-display-v1", start_ms=start, revision=revision,
                           duration_ms=DURATION, interval_ms=INTERVAL)
        self.start = start
        self.frames: list[Row] = []
        self.status = "running"
        self.stream = stream
        self.chain = hashlib.sha256()
        self._append(self.header)

    def _append(self, row: Row) -> None:
        data = encode(row)
        if len(data) > MAX_LINE or self.stream.write(data) != len(data):
            raise ValueError("invalid observation write")
        self.stream.flush()
        os.fsync(self.stream.fileno())
        self.chain.update(data)

    def record(self, raw: Row) -> None:
        frame = project(raw, self.start)
        if self.status != "running" or self.frames and frame["slot"] <= self.frames[-1]["slot"]:
            raise ValueError("repeated observation or closed session")
        self._append(raw)
        self.frames.append(frame)

    def view(self, now: int) -> Row:
        return dict(start_ms=self.start, end_ms=self.start + DURATION, now_ms=now,
                    status=self.status, frames=self.frames)

    def review(self, path: Path) -> None:
        # Compare all sampled raw rows with the projections already shown.
        chain = hashlib.sha256()
        with path.open("rb") as f:
            for expected in [self.header, *self.frames]:
                data = f.readline(MAX_LINE + 1)
                if not data.endswith(b"\n") or len(data) > MAX_LINE:
                    raise ValueError("missing observation")
                row = json.loads(data)
                if (row if expected is self.header else project(row, self.start)) != expected:
                    raise ValueError("observation mismatch")
                chain.update(data)
            if f.read(1) or chain.digest() != self.chain.digest():
                raise ValueError("changed observation history")

    def summary(self) -> Row:
        covered = sum(all(row[n]["value"] is not None for n in CHANNELS)
                      for row in self.frames)
        coverage = "full" if covered == SLOTS else "partial" if covered else "none"
        return dict(scope="m13_price_observation", status=self.status, samples=len(self.frames),
                    scheduled=SLOTS, unsampled_slots=SLOTS-len(self.frames),
                    **{name: sum(row[name]["value"] is not None for row in self.frames)
                       for name in CHANNELS},
                    all_three=covered, coverage=coverage, credit=0)
