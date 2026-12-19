from datetime import time

import pytest

from sessionguard.config import AppConfig, TimeWindow, UserConfig
from sessionguard.guard import LOGIN_SETTLE_SECONDS, Guard
from sessionguard.state import StateStore
from sessionguard.windows_session import Session

from .conftest import FakeClock, jst

INTERVAL = 30


class StaticWatcher:
    def __init__(self, config: AppConfig):
        self.current = config

    def reload_if_changed(self) -> AppConfig:
        return self.current


def make_config(users, **kwargs) -> AppConfig:
    defaults = dict(check_interval_seconds=INTERVAL, enable_logout=True, warning_minutes_before=5, grace_seconds=60)
    defaults.update(kwargs)
    return AppConfig(users=tuple(users), **defaults)


@pytest.fixture
def store(tmp_path):
    return StateStore(tmp_path / "state.json")


def make_guard(config, fake_api, store, now):
    clock = FakeClock(now)
    return Guard(StaticWatcher(config), fake_api, store, clock), clock


def run_for(guard, clock, seconds):
    for _ in range(int(seconds // INTERVAL)):
        clock.advance(INTERVAL)
        guard.check()


def login(api, sid=1, user="yuika", domain="PC01", active=True):
    api.sessions.append(Session(sid, user, domain, active))


def test_non_target_user_is_ignored(fake_api, store):
    guard, clock = make_guard(make_config([UserConfig("yuika", 1)]), fake_api, store, jst(2026, 12, 19, 10))
    login(fake_api, user="taro")
    guard.check()
    run_for(guard, clock, 600)
    assert fake_api.logoffs == []
    assert fake_api.messages == []
    assert guard.usages["yuika"].accumulated_seconds == 0


def test_usage_limit_with_pre_warning(fake_api, store):
    guard, clock = make_guard(make_config([UserConfig("yuika", 10)]), fake_api, store, jst(2026, 12, 19, 10))
    login(fake_api)
    guard.check()

    run_for(guard, clock, 5 * 60 - INTERVAL)
    assert fake_api.messages == [] and fake_api.logoffs == []

    run_for(guard, clock, INTERVAL)  # 残り5分
    assert len(fake_api.messages) == 1
    assert "利用時間上限" in fake_api.messages[0][1]

    run_for(guard, clock, 4 * 60)
    assert fake_api.logoffs == []
    assert len(fake_api.messages) == 1  # 繰り返し表示しない

    run_for(guard, clock, 60)
    assert fake_api.logoffs == [1]  # 事前警告済みなので猶予なしでログアウト
    assert len(fake_api.messages) == 1


def test_relogin_after_limit_logs_off_without_warning(fake_api, store):
    guard, clock = make_guard(
        make_config([UserConfig("yuika", 1)], warning_minutes_before=0), fake_api, store, jst(2026, 12, 19, 10)
    )
    login(fake_api)
    guard.check()
    run_for(guard, clock, 60)
    assert len(fake_api.messages) == 1
    run_for(guard, clock, 60)
    assert fake_api.logoffs == [1]

    run_for(guard, clock, 300)
    login(fake_api, sid=2)
    guard.check()
    assert fake_api.logoffs == [1]
    clock.advance(LOGIN_SETTLE_SECONDS)
    guard.check()
    assert fake_api.logoffs == [1, 2]
    assert len(fake_api.messages) == 1


def test_prohibited_window_with_pre_warning(fake_api, store):
    user = UserConfig("yuika", 0, (TimeWindow(time(17, 10), time(19)),))
    guard, clock = make_guard(make_config([user]), fake_api, store, jst(2026, 12, 19, 17, 0))
    login(fake_api)
    guard.check()
    assert fake_api.messages == []

    run_for(guard, clock, 5 * 60)  # 17:05
    assert len(fake_api.messages) == 1
    assert "17:10" in fake_api.messages[0][1]

    run_for(guard, clock, 5 * 60 - INTERVAL)
    assert fake_api.logoffs == []
    run_for(guard, clock, INTERVAL)  # 17:10
    assert fake_api.logoffs == [1]


def test_login_during_prohibited_window(fake_api, store):
    user = UserConfig("yuika", 0, (TimeWindow(time(20), time(8)),))
    guard, clock = make_guard(make_config([user]), fake_api, store, jst(2026, 12, 19, 22))
    login(fake_api)
    guard.check()
    assert fake_api.logoffs == []  # サインイン処理が落ち着くまで待つ
    assert guard.seconds_until_logout() == LOGIN_SETTLE_SECONDS
    clock.advance(LOGIN_SETTLE_SECONDS)
    guard.check()
    assert fake_api.logoffs == [1]
    assert fake_api.messages == []
    assert guard.seconds_until_logout() is None  # 過ぎた予定で待ち時間を 0 にしない


def test_violation_while_logged_in_gets_grace(fake_api, store):
    guard, clock = make_guard(make_config([UserConfig("yuika")]), fake_api, store, jst(2026, 12, 19, 22))
    login(fake_api)
    guard.check()
    user = UserConfig("yuika", 0, (TimeWindow(time(20), time(8)),))
    guard._watcher.current = make_config([user])  # ログイン中の設定変更
    run_for(guard, clock, 30)
    assert "60秒後" in fake_api.messages[0][1]
    run_for(guard, clock, 30)
    assert fake_api.logoffs == []
    run_for(guard, clock, 30)
    assert fake_api.logoffs == [1]


def test_time_before_login_is_not_counted(fake_api, store):
    guard, clock = make_guard(make_config([UserConfig("yuika", 100)]), fake_api, store, jst(2026, 12, 19, 10))
    guard.check()
    clock.advance(25)
    login(fake_api)
    guard.check()
    assert guard.usages["yuika"].accumulated_seconds == 0
    clock.advance(10)
    fake_api.sessions = []
    guard.check()  # ログアウト直前までの時間は加算する
    assert guard.usages["yuika"].accumulated_seconds == pytest.approx(10)


def test_sessions_changed_only_for_target_users(fake_api, store):
    guard, _ = make_guard(make_config([UserConfig("yuika")]), fake_api, store, jst(2026, 12, 19, 10))
    guard.check()
    login(fake_api, sid=1, user="taro")
    assert not guard.sessions_changed()
    login(fake_api, sid=2)
    assert guard.sessions_changed()
    guard.check()
    assert not guard.sessions_changed()
    fake_api.sessions[1] = Session(2, "yuika", "PC01", False)
    assert guard.sessions_changed()


def test_enable_logout_false_never_logs_off(fake_api, store):
    user = UserConfig("yuika", 1, (TimeWindow(time(12), time(13)),))
    guard, clock = make_guard(make_config([user], enable_logout=False), fake_api, store, jst(2026, 12, 19, 11, 50))
    login(fake_api)
    guard.check()
    run_for(guard, clock, 30 * 60)
    assert fake_api.logoffs == []
    assert fake_api.messages  # 警告は表示する


def test_usage_counts_only_active_sessions(fake_api, store):
    guard, clock = make_guard(make_config([UserConfig("yuika", 100)]), fake_api, store, jst(2026, 12, 19, 10))
    login(fake_api, active=False)
    guard.check()
    run_for(guard, clock, 600)
    assert guard.usages["yuika"].accumulated_seconds == 0

    fake_api.sessions = [Session(1, "yuika", "PC01", True)]
    guard.check()
    run_for(guard, clock, 600)
    assert guard.usages["yuika"].accumulated_seconds == pytest.approx(600)


def test_usage_continues_after_relogin(fake_api, store):
    guard, clock = make_guard(make_config([UserConfig("yuika", 100)]), fake_api, store, jst(2026, 12, 19, 10))
    login(fake_api)
    guard.check()
    run_for(guard, clock, 600)
    fake_api.sessions = []
    run_for(guard, clock, 3600)
    login(fake_api, sid=2)
    run_for(guard, clock, 600)
    assert guard.usages["yuika"].accumulated_seconds == pytest.approx(1200)


def test_large_gap_is_capped(fake_api, store):
    guard, clock = make_guard(make_config([UserConfig("yuika", 100)]), fake_api, store, jst(2026, 12, 19, 10))
    login(fake_api)
    guard.check()
    clock.advance(3600)  # スリープ復帰
    guard.check()
    assert guard.usages["yuika"].accumulated_seconds == 0


def test_midnight_reset_counts_only_after_midnight(fake_api, store):
    guard, clock = make_guard(make_config([UserConfig("yuika", 100)]), fake_api, store, jst(2026, 12, 19, 23, 50))
    login(fake_api)
    guard.check()
    run_for(guard, clock, 600 - INTERVAL)  # 23:59:30
    assert guard.usages["yuika"].accumulated_seconds == pytest.approx(570)
    clock.advance(40)  # 00:00:10
    guard.check()
    usage = guard.usages["yuika"]
    assert usage.date.isoformat() == "2026-12-20"
    assert usage.accumulated_seconds == pytest.approx(10)


def test_usage_survives_restart(fake_api, store):
    config = make_config([UserConfig("yuika", 100)])
    guard, clock = make_guard(config, fake_api, store, jst(2026, 12, 19, 10))
    login(fake_api)
    guard.check()
    run_for(guard, clock, 600)

    guard2 = Guard(StaticWatcher(config), fake_api, store, clock)
    clock.advance(INTERVAL)
    guard2.check()
    assert guard2.usages["yuika"].accumulated_seconds == pytest.approx(630)


def test_restored_usage_from_previous_day_is_reset(fake_api, store):
    config = make_config([UserConfig("yuika", 100)])
    guard, clock = make_guard(config, fake_api, store, jst(2026, 12, 19, 10))
    login(fake_api)
    guard.check()
    run_for(guard, clock, 600)

    clock.now = jst(2026, 12, 20, 9)
    guard2 = Guard(StaticWatcher(config), fake_api, store, clock)
    guard2.check()
    assert guard2.usages["yuika"].accumulated_seconds == 0


def test_multiple_users_tracked_independently(fake_api, store):
    config = make_config([UserConfig("yuika", 5), UserConfig("PC01\\taro", 100)], warning_minutes_before=0)
    guard, clock = make_guard(config, fake_api, store, jst(2026, 12, 19, 10))
    login(fake_api, sid=1, user="yuika")
    login(fake_api, sid=2, user="taro", active=False)
    guard.check()
    run_for(guard, clock, 300)
    fake_api.sessions = [Session(1, "yuika", "PC01", False), Session(2, "taro", "PC01", True)]
    guard.check()
    run_for(guard, clock, 300)

    assert guard.usages["yuika"].accumulated_seconds == pytest.approx(300)
    assert guard.usages["pc01\\taro"].accumulated_seconds == pytest.approx(300)
    # yuika は上限到達で警告済み。切断中になってもログオフ対象
    assert fake_api.logoffs == [1]
    assert [sid for sid, _ in fake_api.messages] == [1]
