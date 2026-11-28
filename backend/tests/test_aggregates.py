from datetime import UTC, datetime, timedelta
from uuid import uuid4

from backend.app.services.aggregates import bucket_time, episode_start, summarize


def test_small_group_and_singletons_suppressed():
    at = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    department = uuid4()
    for observations in ([('red', 80)] * 4, [('red', 80)] + [('green', 10)] * 4):
        summary = summarize(department, at, observations, 12)
        assert summary.suppressed
        assert summary.red_count is None and summary.mean_score is None
    changed = summarize(department, at, [('unknown', None)] * 5, 0, previous_count=4)
    assert changed.suppressed


def test_mean_only_with_five_ready_and_no_individual_data():
    at = datetime.now(UTC)
    department = uuid4()
    summary = summarize(department, at, [('green', 20)] * 3 + [('unknown', None)] * 2, 5)
    assert not summary.suppressed and summary.mean_score is None and summary.unknown_count == 2
    summary = summarize(department, at, [('green', 20)] * 3 + [('red', 80)] * 2, 5)
    assert summary.mean_score == 44 and summary.red_count == 2
    assert 'dispatcher_id' not in summary.model_dump()


def test_episode_requires_adjacent_hot_buckets_and_keeps_same_start():
    at = bucket_time(datetime(2026, 11, 28, 12, 3, 42, tzinfo=UTC))
    department = uuid4()
    observations = [('red', 80)] * 2 + [('green', 20)] * 3
    first = summarize(department, at, observations, 5)
    second = summarize(department, at + timedelta(minutes=5), observations, 6)
    third = summarize(department, at + timedelta(minutes=10), observations, 8)
    assert episode_start(first, []) is None
    assert episode_start(second, [first]) == at
    assert episode_start(third, [second, first]) == at
    assert episode_start(third, [first]) is None
    cold = summarize(department, second.measured_at, [('green', 20)] * 5, 6)
    assert episode_start(third, [cold, first]) is None
