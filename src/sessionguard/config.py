"""設定ファイル（TOML）の読み込みと検証"""

import logging
import os
import re
import tomllib
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CHECK_INTERVAL_RANGE = (5, 600)
GRACE_SECONDS_RANGE = (0, 600)

_TIME_PATTERN = re.compile(r"^(\d{1,2}):(\d{2})$")


class ConfigError(Exception):
    """設定ファイル全体が使えない場合のエラー"""


@dataclass(frozen=True)
class TimeWindow:
    """禁止時間帯（JST）。start <= t < end。start > end の場合は日をまたぐ"""

    start: time
    end: time
    memo: str = ""

    def contains(self, t: time) -> bool:
        if self.start == self.end:
            return False
        if self.start < self.end:
            return self.start <= t < self.end
        return t >= self.start or t < self.end

    def __str__(self) -> str:
        return f"{self.start:%H:%M}～{self.end:%H:%M}"


@dataclass(frozen=True)
class UserConfig:
    """ユーザー別のポリシー"""

    user_name: str
    max_daily_usage_minutes: int = 0
    prohibited_time_windows: tuple[TimeWindow, ...] = ()

    @property
    def key(self) -> str:
        """状態管理に使うキー（大文字小文字を区別しない）"""
        return self.user_name.casefold()

    def matches(self, user: str, domain: str) -> bool:
        """セッションのユーザー名・ドメイン名がこの設定に該当するか"""
        name = self.user_name.casefold()
        user = user.casefold()
        domain = domain.casefold()
        if "\\" in name:
            d, u = name.split("\\", 1)
            return u == user and d == domain
        if "@" in name:
            u, d = name.rsplit("@", 1)
            return u == user and d == domain
        return name == user


@dataclass(frozen=True)
class AppConfig:
    """設定全体"""

    check_interval_seconds: int = 60
    enable_logout: bool = True
    warning_minutes_before: int = 5
    grace_seconds: int = 60
    users: tuple[UserConfig, ...] = field(default_factory=tuple)

    def find_user(self, user: str, domain: str) -> UserConfig | None:
        for u in self.users:
            if u.matches(user, domain):
                return u
        return None


def parse_time(value: Any) -> time:
    """`HH:MM` 形式の文字列を time に変換する"""
    if not isinstance(value, str):
        raise ValueError(f"時刻は文字列で指定してください: {value!r}")
    m = _TIME_PATTERN.match(value.strip())
    if not m:
        raise ValueError(f"時刻は HH:MM 形式で指定してください: {value!r}")
    hour, minute = int(m.group(1)), int(m.group(2))
    if hour > 23 or minute > 59:
        raise ValueError(f"時刻が範囲外です: {value!r}")
    return time(hour, minute)


def _int_value(data: dict, key: str, default: int) -> int:
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{key} は整数で指定してください: {value!r}")
    return value


def _clamp(key: str, value: int, lo: int, hi: int) -> int:
    clamped = min(max(value, lo), hi)
    if clamped != value:
        logger.warning("%s=%d は範囲外のため %d に補正しました（%d～%d）", key, value, clamped, lo, hi)
    return clamped


def _parse_window(data: Any, user_name: str) -> TimeWindow | None:
    if not isinstance(data, dict):
        logger.error("ユーザー '%s' の禁止時間帯の形式が不正です: %r", user_name, data)
        return None
    try:
        return TimeWindow(
            start=parse_time(data.get("start")),
            end=parse_time(data.get("end")),
            memo=str(data.get("memo", "")),
        )
    except ValueError as e:
        logger.error("ユーザー '%s' の禁止時間帯を無視します: %s", user_name, e)
        return None


def _parse_user(data: Any) -> UserConfig | None:
    if not isinstance(data, dict):
        logger.error("users の要素の形式が不正です: %r", data)
        return None
    user_name = str(data.get("user_name", "")).strip()
    if not user_name:
        logger.error("user_name が空のエントリを無視します")
        return None
    max_minutes = _int_value(data, "max_daily_usage_minutes", 0)
    raw_windows = data.get("prohibited_time_windows", [])
    if not isinstance(raw_windows, list):
        raise ConfigError(f"ユーザー '{user_name}' の prohibited_time_windows は配列で指定してください")
    windows = tuple(w for w in (_parse_window(w, user_name) for w in raw_windows) if w is not None)
    return UserConfig(user_name, max_minutes, windows)


def parse_config(data: dict) -> AppConfig:
    """TOML から読み込んだ dict を検証して AppConfig に変換する"""
    check_interval = _clamp(
        "check_interval_seconds", _int_value(data, "check_interval_seconds", 60), *CHECK_INTERVAL_RANGE
    )
    enable_logout = data.get("enable_logout", True)
    if not isinstance(enable_logout, bool):
        raise ConfigError(f"enable_logout は true/false で指定してください: {enable_logout!r}")
    warning_minutes = _int_value(data, "warning_minutes_before", 5)
    if warning_minutes < 0:
        logger.warning("warning_minutes_before=%d は負数のため 0 として扱います", warning_minutes)
        warning_minutes = 0
    grace = _clamp("grace_seconds", _int_value(data, "grace_seconds", 60), *GRACE_SECONDS_RANGE)

    raw_users = data.get("users", [])
    if not isinstance(raw_users, list):
        raise ConfigError("users は配列（[[users]]）で指定してください")
    users: list[UserConfig] = []
    seen: set[str] = set()
    for raw in raw_users:
        user = _parse_user(raw)
        if user is None:
            continue
        if user.key in seen:
            logger.warning("ユーザー '%s' が重複しています。最初の設定を使用します", user.user_name)
            continue
        seen.add(user.key)
        users.append(user)

    return AppConfig(check_interval, enable_logout, warning_minutes, grace, tuple(users))


def load_config(path: Path) -> AppConfig:
    """設定ファイルを読み込む。読めない場合は ConfigError"""
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"設定ファイルを読み込めません: {path}: {e}") from e
    return parse_config(data)


class ConfigWatcher:
    """設定ファイルの更新を検出して再読み込みする。失敗時は直前の設定を維持する"""

    def __init__(self, path: Path):
        self.path = path
        self.current = AppConfig()
        self._mtime: float | None = None
        self._loaded_once = False
        self._missing_logged = False

    def reload_if_changed(self) -> AppConfig:
        try:
            mtime = os.stat(self.path).st_mtime
        except OSError as e:
            if not self._missing_logged:
                logger.error("設定ファイルが見つかりません: %s (%s)", self.path, e)
                self._missing_logged = True
            self._mtime = None
            return self.current

        self._missing_logged = False
        if mtime == self._mtime:
            return self.current
        self._mtime = mtime
        try:
            self.current = load_config(self.path)
        except ConfigError as e:
            logger.error("%s。直前の設定で動作を続けます", e)
            return self.current

        verb = "再読み込みしました" if self._loaded_once else "読み込みました"
        self._loaded_once = True
        c = self.current
        logger.info(
            "設定を%s: 対象ユーザー %d人 (%s), チェック間隔 %d秒, ログアウト%s",
            verb,
            len(c.users),
            ", ".join(u.user_name for u in c.users) or "なし",
            c.check_interval_seconds,
            "有効" if c.enable_logout else "無効",
        )
        return self.current
