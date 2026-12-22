"""Publication timing and limits. The schedule check needs only the standard library."""
import json
from pathlib import Path
import sys
import time

DAY = 86400
SLOT = 90 * 60  # 01:30 UTC, 07:00 in India
WEEK = 7 * DAY
MAX_ARCHIVE = 360


def should_build(previous, now):
    """Backup runs only collect if the latest daily slot was missed."""
    slot = (now - SLOT) // DAY * DAY + SLOT
    return not (isinstance(previous, dict) and previous.get("version") == 1
                and type(previous.get("generated")) is int and slot <= previous["generated"] <= now
                and isinstance(previous.get("stories"), list) and 5 <= len(previous["stories"]) <= 100)


if __name__ == "__main__":
    previous = json.loads(Path(sys.argv[1]).read_text())
    print("true" if should_build(previous, int(time.time())) else "false")
