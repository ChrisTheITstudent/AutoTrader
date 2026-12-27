"""Print the fixed illustrative counting scenarios, without starting a trial."""

import json
from dataclasses import asdict

from app.qualification import rehearse


def examples() -> list[dict[str, object]]:
    return [
        {"day": day, "case": case, **asdict(rehearse(day, case))}
        for day, case in ((90, "normal"), (95, "normal"), (95, "outage"),
                          (95, "unknown"), (95, "damaged"))
    ]


if __name__ == "__main__":
    print(json.dumps(examples(), indent=2))
