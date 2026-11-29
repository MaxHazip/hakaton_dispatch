"""Aggregate already stored experimental values. Never calculate individual scores."""
from collections import Counter
from datetime import UTC, datetime, timedelta
from uuid import UUID

from backend.app.schemas.models import DepartmentSummary

BUCKET = timedelta(minutes=5)
MIN_GROUP = 5


def bucket_time(now: datetime) -> datetime:
    now = now.astimezone(UTC)
    return now.replace(minute=now.minute - now.minute % 5, second=0, microsecond=0)


def summarize(department_id: UUID, measured_at: datetime, observations: list[tuple[str, float | None]],
              calls: int, previous_count: int | None = None) -> DepartmentSummary:
    counts = Counter(zone for zone, _ in observations)
    scores = [score for zone, score in observations if zone != "unknown" and score is not None]
    active = len(observations)
    # Conservative demo suppression: no singleton cells or immediate changes in group size.
    suppressed = (active < MIN_GROUP or any(count == 1 for count in counts.values())
                  or (previous_count is not None and previous_count != active))
    return DepartmentSummary(department_id=department_id, measured_at=measured_at,
        active_dispatchers=active, calls_this_shift_total=calls,
        green_count=None if suppressed else counts["green"], yellow_count=None if suppressed else counts["yellow"],
        red_count=None if suppressed else counts["red"], unknown_count=None if suppressed else counts["unknown"],
        mean_score=None if suppressed or len(scores) < MIN_GROUP else sum(scores) / len(scores), suppressed=suppressed)


def hot(summary) -> bool:
    return (not summary.suppressed and summary.red_count is not None and summary.red_count >= 2
            and summary.red_count * 10 >= summary.active_dispatchers * 3)


def episode_start(current, previous_descending) -> datetime | None:
    """Only two or more consecutive published qualifying buckets open an episode."""
    if not hot(current):
        return None
    start = current.measured_at
    for row in previous_descending:
        if row.measured_at != start - BUCKET or not hot(row):
            break
        start = row.measured_at
    return start if start != current.measured_at else None
