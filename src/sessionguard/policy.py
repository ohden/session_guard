"""ログアウト条件の判定（Windows API に依存しない純粋なロジック）"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from .config import TimeWindow, UserConfig


class Reason(StrEnum):
    PROHIBITED_WINDOW = "prohibited_window"
    USAGE_LIMIT = "usage_limit"

    @property
    def label(self) -> str:
        return {
            Reason.PROHIBITED_WINDOW: "禁止時間帯",
            Reason.USAGE_LIMIT: "利用時間上限",
        }[self]


@dataclass(frozen=True)
class Violation:
    """現在満たしているログアウト条件"""

    reason: Reason
    detail: str


@dataclass(frozen=True)
class Upcoming:
    """警告対象となる、これから到来するログアウト"""

    reason: Reason
    logout_at: datetime
    detail: str


@dataclass(frozen=True)
class Evaluation:
    violation: Violation | None
    upcoming: tuple[Upcoming, ...]


def active_window(user: UserConfig, now: datetime) -> TimeWindow | None:
    """現在時刻が入っている禁止時間帯を返す"""
    t = now.time()
    for w in user.prohibited_time_windows:
        if w.contains(t):
            return w
    return None


def next_window_start(user: UserConfig, now: datetime) -> tuple[datetime, TimeWindow] | None:
    """これから始まる最も近い禁止時間帯の開始時刻（24時間以内）"""
    best: tuple[datetime, TimeWindow] | None = None
    for w in user.prohibited_time_windows:
        if w.start == w.end:
            continue
        start = now.replace(hour=w.start.hour, minute=w.start.minute, second=0, microsecond=0)
        if start <= now:
            start += timedelta(days=1)
        if best is None or start < best[0]:
            best = (start, w)
    return best


def remaining_usage_seconds(user: UserConfig, accumulated_seconds: float) -> float | None:
    """上限までの残り秒数。上限なしの場合は None"""
    if user.max_daily_usage_minutes <= 0:
        return None
    return user.max_daily_usage_minutes * 60 - accumulated_seconds


def evaluate(
    user: UserConfig,
    accumulated_seconds: float,
    now: datetime,
    warning_minutes_before: int,
) -> Evaluation:
    """ユーザーのログアウト条件を判定する"""
    violation: Violation | None = None
    upcoming: list[Upcoming] = []
    warning_span = timedelta(minutes=warning_minutes_before)

    window = active_window(user, now)
    if window is not None:
        violation = Violation(Reason.PROHIBITED_WINDOW, f"{window} {window.memo}".strip())

    remaining = remaining_usage_seconds(user, accumulated_seconds)
    if remaining is not None:
        limit = f"上限 {user.max_daily_usage_minutes}分"
        if remaining <= 0:
            if violation is None:
                violation = Violation(Reason.USAGE_LIMIT, limit)
        elif warning_span and timedelta(seconds=remaining) <= warning_span:
            upcoming.append(Upcoming(Reason.USAGE_LIMIT, now + timedelta(seconds=remaining), limit))

    if window is None and warning_span:
        nxt = next_window_start(user, now)
        if nxt is not None and nxt[0] - now <= warning_span:
            start, w = nxt
            upcoming.append(Upcoming(Reason.PROHIBITED_WINDOW, start, f"{w} {w.memo}".strip()))

    return Evaluation(violation, tuple(sorted(upcoming, key=lambda u: u.logout_at)))
