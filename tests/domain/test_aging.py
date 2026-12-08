from datetime import datetime, timezone

from katao_xianyu.domain.aging import (
    due_tier,
    elapsed_hours,
    parse_shanghai,
    should_down_shelf,
)


def test_elapsed_hours_treats_utc_now_against_shanghai_listed_at():
    listed = parse_shanghai("2026-12-01T10:00:00+08:00")
    now = datetime(2026, 12, 3, 2, 0, tzinfo=timezone.utc)
    assert listed is not None
    assert elapsed_hours(listed, now) == 48


def test_due_tier_boundaries():
    assert due_tier(47 + 59 / 60, 48) == 0
    assert due_tier(48, 48) == 1
    assert due_tier(100, 48) == 2
    assert should_down_shelf(167, 168) is False
    assert should_down_shelf(168, 168) is True
