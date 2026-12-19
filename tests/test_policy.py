from datetime import time

import pytest

from sessionguard.config import TimeWindow, UserConfig
from sessionguard.policy import Reason, evaluate

from .conftest import jst

NIGHT = TimeWindow(time(20), time(8), "夜")
LUNCH = TimeWindow(time(12), time(13), "昼")


def user(minutes=0, windows=()):
    return UserConfig("u", minutes, tuple(windows))


@pytest.mark.parametrize(
    "h, mi, expected",
    [(19, 59, False), (20, 0, True), (23, 59, True), (0, 0, True), (7, 59, True), (8, 0, False)],
)
def test_overnight_window_boundaries(h, mi, expected):
    ev = evaluate(user(windows=[NIGHT]), 0, jst(2026, 12, 19, h, mi), 0)
    assert (ev.violation is not None) is expected


@pytest.mark.parametrize("h, mi, expected", [(11, 59, False), (12, 0, True), (12, 59, True), (13, 0, False)])
def test_daytime_window_boundaries(h, mi, expected):
    ev = evaluate(user(windows=[LUNCH]), 0, jst(2026, 12, 19, h, mi), 0)
    assert (ev.violation is not None) is expected


def test_same_start_end_is_ignored():
    ev = evaluate(user(windows=[TimeWindow(time(10), time(10))]), 0, jst(2026, 12, 19, 10), 5)
    assert ev.violation is None
    assert ev.upcoming == ()


def test_usage_limit():
    u = user(minutes=60)
    assert evaluate(u, 59 * 60, jst(2026, 12, 19, 10), 0).violation is None
    v = evaluate(u, 60 * 60, jst(2026, 12, 19, 10), 0).violation
    assert v is not None and v.reason is Reason.USAGE_LIMIT


def test_no_limit_when_zero_or_negative():
    assert evaluate(user(minutes=0), 10**6, jst(2026, 12, 19, 10), 5).violation is None
    assert evaluate(user(minutes=-1), 10**6, jst(2026, 12, 19, 10), 5).violation is None


def test_prohibited_window_takes_priority():
    v = evaluate(user(minutes=60, windows=[LUNCH]), 3600, jst(2026, 12, 19, 12, 30), 0).violation
    assert v.reason is Reason.PROHIBITED_WINDOW


def test_upcoming_usage_limit():
    ev = evaluate(user(minutes=60), 56 * 60, jst(2026, 12, 19, 10), 5)
    assert ev.violation is None
    assert [u.reason for u in ev.upcoming] == [Reason.USAGE_LIMIT]
    assert ev.upcoming[0].logout_at == jst(2026, 12, 19, 10, 4)
    assert evaluate(user(minutes=60), 54 * 60, jst(2026, 12, 19, 10), 5).upcoming == ()


def test_upcoming_window_including_across_midnight():
    ev = evaluate(user(windows=[NIGHT]), 0, jst(2026, 12, 19, 19, 56), 5)
    assert [(u.reason, u.logout_at) for u in ev.upcoming] == [(Reason.PROHIBITED_WINDOW, jst(2026, 12, 19, 20))]
    assert evaluate(user(windows=[NIGHT]), 0, jst(2026, 12, 19, 19, 54), 5).upcoming == ()

    midnight = TimeWindow(time(0), time(6))
    ev = evaluate(user(windows=[midnight]), 0, jst(2026, 12, 19, 23, 58), 5)
    assert ev.upcoming[0].logout_at == jst(2026, 12, 20, 0, 0)


def test_no_upcoming_when_warning_disabled():
    assert evaluate(user(minutes=60, windows=[NIGHT]), 59 * 60, jst(2026, 12, 19, 19, 59), 0).upcoming == ()


def test_upcoming_sorted_by_time():
    ev = evaluate(user(minutes=60, windows=[NIGHT]), 57 * 60, jst(2026, 12, 19, 19, 58), 5)
    assert [u.reason for u in ev.upcoming] == [Reason.PROHIBITED_WINDOW, Reason.USAGE_LIMIT]
