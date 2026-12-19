"""1回分のチェック処理（セッション取得 → 利用時間加算 → 判定 → 警告・ログアウト → 状態保存）"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from .clock import now_jst
from .config import AppConfig, ConfigWatcher, UserConfig
from .policy import Reason, Upcoming, Violation, evaluate
from .state import StateStore, UserUsage
from .windows_session import Session, SessionApi

logger = logging.getLogger(__name__)

MESSAGE_TITLE = "SessionGuard"
# ログイン時点で条件を満たしている場合に、ログアウトを指示するまでの秒数。
# サインイン処理の途中でログオフすると、起動中のユーザーサービスのタイムアウト（30秒）まで待たされるため
LOGIN_SETTLE_SECONDS = 5


@dataclass
class _Runtime:
    """永続化しない、ログイン中の一時的な状態"""

    present: bool = False
    active: bool | None = None  # 前回チェック時に Active だったか（None = 起動後の初回）
    warned: set[Reason] = field(default_factory=set)
    logout_due: datetime | None = None
    logout_skipped_logged: bool = False

    def reset(self) -> None:
        self.warned.clear()
        self.logout_due = None
        self.logout_skipped_logged = False


class Guard:
    def __init__(
        self,
        config_watcher: ConfigWatcher,
        session_api: SessionApi,
        store: StateStore,
        clock: Callable[[], datetime] = now_jst,
    ):
        self._watcher = config_watcher
        self._api = session_api
        self._store = store
        self._clock = clock
        self.usages: dict[str, UserUsage] = store.load()
        self._runtime: dict[str, _Runtime] = {}
        self._last_sessions: frozenset[Session] = frozenset()

    @property
    def config(self) -> AppConfig:
        return self._watcher.current

    def check(self) -> None:
        config = self._watcher.reload_if_changed()
        now = self._clock()
        sessions = self._api.list_sessions()
        self._last_sessions = self._target_sessions(config, sessions)
        for user in config.users:
            user_sessions = [s for s in sessions if user.matches(s.user_name, s.domain)]
            self._check_user(config, user, user_sessions, now)
        self._prune(config, now)
        self.save()

    def sessions_changed(self) -> bool:
        """前回のチェック以降に、対象ユーザーのログイン・ログアウト・切り替えがあったか"""
        return self._target_sessions(self.config, self._api.list_sessions()) != self._last_sessions

    def seconds_until_logout(self) -> float | None:
        """最も近いログアウト予定までの秒数。これからの予定がなければ None"""
        now = self._clock()
        dues = [rt.logout_due for rt in self._runtime.values() if rt.logout_due and rt.logout_due > now]
        return (min(dues) - now).total_seconds() if dues else None

    @staticmethod
    def _target_sessions(config: AppConfig, sessions: list[Session]) -> frozenset[Session]:
        return frozenset(s for s in sessions if any(u.matches(s.user_name, s.domain) for u in config.users))

    def save(self) -> None:
        try:
            self._store.save(self.usages)
        except OSError as e:
            logger.error("状態ファイルを保存できません: %s", e)

    def _check_user(self, config: AppConfig, user: UserConfig, sessions: list[Session], now: datetime) -> None:
        rt = self._runtime.setdefault(user.key, _Runtime())
        present = bool(sessions)
        active = any(s.active for s in sessions)
        usage = self._update_usage(config, user, rt, active, now)
        logged_in = present and not rt.present

        if present != rt.present:
            if present:
                logger.info(
                    "ユーザー '%s' のログインを検出しました（本日の利用 %.1f分）",
                    user.user_name,
                    usage.accumulated_seconds / 60,
                )
            else:
                logger.info("ユーザー '%s' のログアウトを検出しました", user.user_name)
                rt.reset()
            rt.present = present
        if not present:
            return

        if active:
            limit = f"{user.max_daily_usage_minutes}分" if user.max_daily_usage_minutes > 0 else "なし"
            logger.info(
                "ユーザー '%s': 本日の利用 %.1f分 / 上限 %s", user.user_name, usage.accumulated_seconds / 60, limit
            )

        ev = evaluate(user, usage.accumulated_seconds, now, config.warning_minutes_before)
        relevant = {u.reason for u in ev.upcoming}
        if ev.violation:
            relevant.add(ev.violation.reason)
        rt.warned &= relevant

        if ev.violation is None:
            rt.logout_due = None
            rt.logout_skipped_logged = False
            for up in ev.upcoming:
                if up.reason not in rt.warned:
                    self._warn_upcoming(user, sessions, up, now)
                    rt.warned.add(up.reason)
            return

        v = ev.violation
        if rt.logout_due is None:
            if logged_in:
                # 警告は出さず、サインイン処理が落ち着くのを待ってログアウトする
                rt.logout_due = now + timedelta(seconds=LOGIN_SETTLE_SECONDS)
                logger.info(
                    "ユーザー '%s' はログイン時点で条件を満たしています: %s（%s）、%d秒後にログアウト",
                    user.user_name,
                    v.reason.label,
                    v.detail,
                    LOGIN_SETTLE_SECONDS,
                )
            elif v.reason in rt.warned:
                # 事前に警告済みなので、そのままログアウトする
                rt.logout_due = now
            else:
                rt.logout_due = now + timedelta(seconds=config.grace_seconds)
                self._warn_immediate(user, sessions, v, config.grace_seconds)
                rt.warned.add(v.reason)

        if now >= rt.logout_due:
            self._logout(config, user, sessions, v, rt)

    def _update_usage(
        self, config: AppConfig, user: UserConfig, rt: _Runtime, active: bool, now: datetime
    ) -> UserUsage:
        today = now.date()
        usage = self.usages.get(user.key)
        if usage is None:
            usage = self.usages[user.key] = UserUsage(today)

        # 前回から今回までの間に使っていたかは、前回の状態で決まる（ログイン前の時間は加算しない）
        was_active = active if rt.active is None else rt.active
        rt.active = active

        delta = 0.0
        if was_active and usage.last_check is not None:
            # スリープ復帰・サービス停止中・時刻変更など、間隔が異常な場合は加算しない
            delta = (now - usage.last_check).total_seconds()
            if not 0 <= delta <= config.check_interval_seconds * 2:
                delta = 0.0

        if usage.date != today:
            midnight = datetime.combine(today, time(), tzinfo=now.tzinfo)
            delta = min(delta, max(0.0, (now - midnight).total_seconds()))
            logger.info(
                "ユーザー '%s': 日付が変わったため利用時間をリセットします（%s の利用 %.1f分）",
                user.user_name,
                usage.date.isoformat(),
                usage.accumulated_seconds / 60,
            )
            usage.date = today
            usage.accumulated_seconds = 0.0
            rt.warned.discard(Reason.USAGE_LIMIT)

        usage.accumulated_seconds += delta
        usage.last_check = now
        return usage

    def _prune(self, config: AppConfig, now: datetime) -> None:
        """設定から外れ、かつ当日でない記録を削除する"""
        keys = {u.key for u in config.users}
        today = now.date()
        for key in [k for k, u in self.usages.items() if k not in keys and u.date != today]:
            del self.usages[key]
            self._runtime.pop(key, None)

    def _notify(self, sessions: list[Session], message: str) -> None:
        for s in sessions:
            if s.active:
                self._api.notify(s.session_id, MESSAGE_TITLE, message)

    def _warn_upcoming(self, user: UserConfig, sessions: list[Session], up: Upcoming, now: datetime) -> None:
        minutes = max(1, round((up.logout_at - now).total_seconds() / 60))
        message = (
            f"{up.reason.label}のため、あと約{minutes}分（{up.logout_at:%H:%M}）でログアウトします。\n"
            f"（{up.detail}）\n"
            "作業中のデータを保存してください。"
        )
        logger.warning(
            "ユーザー '%s' に事前警告を表示します: %s %s（%s）",
            user.user_name,
            up.reason.label,
            f"{up.logout_at:%H:%M}",
            up.detail,
        )
        self._notify(sessions, message)

    def _warn_immediate(self, user: UserConfig, sessions: list[Session], v: Violation, grace_seconds: int) -> None:
        message = (
            f"{v.reason.label}のため、{grace_seconds}秒後にログアウトします。\n"
            f"（{v.detail}）\n"
            "作業中のデータを保存してください。"
        )
        logger.warning(
            "ユーザー '%s' に警告を表示します: %s（%s）、%d秒後にログアウト",
            user.user_name,
            v.reason.label,
            v.detail,
            grace_seconds,
        )
        self._notify(sessions, message)

    def _logout(
        self, config: AppConfig, user: UserConfig, sessions: list[Session], v: Violation, rt: _Runtime
    ) -> None:
        if not config.enable_logout:
            if not rt.logout_skipped_logged:
                logger.warning(
                    "ユーザー '%s' はログアウト予定（無効化中のため未実行）: %s（%s）",
                    user.user_name,
                    v.reason.label,
                    v.detail,
                )
                rt.logout_skipped_logged = True
            return
        for s in sessions:
            logger.critical(
                "ユーザー '%s' を強制ログアウトします（セッション %d）: %s（%s）",
                user.user_name,
                s.session_id,
                v.reason.label,
                v.detail,
            )
            self._api.logoff(s.session_id)
