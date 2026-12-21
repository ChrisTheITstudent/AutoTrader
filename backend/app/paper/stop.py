"""Keep the stop command independent of the market and ORM import paths."""

import json
import time


def seal(manifest: str, count: int) -> str:
    data = json.loads(manifest)
    if "terminal_stop" in data:
        if data["terminal_stop"] != count:
            raise ValueError("stop sequence mismatch")
        return manifest
    if data.get("version") not in (1, 2) or not 0 <= count <= len(data["decisions"]):
        raise ValueError("invalid paper checkpoint")
    return json.dumps(
        dict(terminal_stop=count, at_ns=time.time_ns(), plan=manifest), sort_keys=True
    )
