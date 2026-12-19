"""Windows サービス本体とコマンドライン"""

import logging
import os
import signal
import sys
import threading
import time
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

import pywintypes
import win32event

from .config import ConfigWatcher
from .guard import Guard
from .state import StateStore
from .windows_session import WindowsSessionApi

logger = logging.getLogger("sessionguard")

# 停止要求用の名前付きイベント（セッション内の名前空間。サービスと stop コマンドはどちらもセッション 0）
STOP_EVENT_NAME = "SessionGuard-Stop"
# セッションの変化（ログインなど）を確認する間隔
SESSION_POLL_SECONDS = 1.0
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"
LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"


def data_dir() -> Path:
    override = os.environ.get("SESSIONGUARD_DATA_DIR")
    if override:
        return Path(override)
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "SessionGuard"


def config_path() -> Path:
    override = os.environ.get("SESSIONGUARD_CONFIG")
    return Path(override) if override else data_dir() / "config.toml"


def setup_logging(console: bool = False) -> None:
    log_dir = data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(LOG_FORMAT, LOG_DATEFMT)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    file_handler = TimedRotatingFileHandler(
        log_dir / "sessionguard.log", when="midnight", backupCount=7, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        root.addHandler(console_handler)


def wait_next_check(guard: Guard, should_stop) -> bool:
    """次のチェックまで待つ。対象ユーザーのセッションが変化するか、ログアウト予定時刻になったら
    早めに切り上げる。停止要求があれば True"""
    timeout = guard.config.check_interval_seconds
    until_logout = guard.seconds_until_logout()
    if until_logout is not None:
        timeout = min(timeout, until_logout)
    deadline = time.monotonic() + timeout
    while (remaining := deadline - time.monotonic()) > 0:
        if should_stop(min(remaining, SESSION_POLL_SECONDS)):
            return True
        try:
            if guard.sessions_changed():
                return False
        except Exception as e:  # 定期チェック側でエラーログを出すため、ここでは繰り返し記録しない
            logger.debug("セッションの変化を確認できません: %s", e)
    return False


def run(should_stop) -> None:
    """チェックループ。should_stop(timeout_seconds) が True を返したら終了する"""
    from . import __version__

    logger.info("SessionGuard %s を開始しました（設定: %s）", __version__, config_path())
    guard = Guard(ConfigWatcher(config_path()), WindowsSessionApi(), StateStore(data_dir() / "state.json"))
    try:
        while True:
            try:
                guard.check()
            except Exception:
                logger.exception("チェック処理でエラーが発生しました")
            if wait_next_check(guard, should_stop):
                break
    finally:
        guard.save()
        logger.info("SessionGuard を停止しました")


class StopSignal:
    """停止要求を受け取る。

    - 名前付きイベント: WinSW が停止時に実行する `stop` コマンドがセットする
    - Ctrl+C / Ctrl+Break: コンソールでの debug 実行時
    """

    def __init__(self):
        self._flag = threading.Event()
        self._handle = win32event.CreateEvent(None, True, False, STOP_EVENT_NAME)
        for sig in (signal.SIGINT, signal.SIGBREAK):
            signal.signal(sig, self._on_signal)

    def _on_signal(self, signum, frame) -> None:
        logger.info("停止要求を受け取りました（%s）", signal.Signals(signum).name)
        self._flag.set()

    def wait(self, timeout_seconds: float) -> bool:
        """最大 timeout_seconds 待ち、停止要求があれば True。
        シグナルハンドラーが動けるよう、1秒ずつに区切って待つ"""
        deadline = time.monotonic() + timeout_seconds
        while not self._flag.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            rc = win32event.WaitForSingleObject(self._handle, int(min(remaining, 1.0) * 1000))
            if rc == win32event.WAIT_OBJECT_0:
                logger.info("停止要求を受け取りました（stop コマンド）")
                return True
        return True


def request_stop() -> int:
    """実行中のサービスに停止を要求する（WinSW の stopexecutable から呼ばれる）"""
    try:
        handle = win32event.OpenEvent(win32event.EVENT_MODIFY_STATE, False, STOP_EVENT_NAME)
    except pywintypes.error:
        print("SessionGuard は実行されていません", file=sys.stderr)
        return 0
    win32event.SetEvent(handle)
    return 0


def run_service(console: bool = False) -> None:
    """チェックループを実行する（WinSW から起動される。console=True はコンソールでの動作確認用）"""
    setup_logging(console=console)
    try:
        run(StopSignal().wait)
    except Exception:
        logger.exception("サービスが異常終了しました")
        raise


USAGE = r"""使い方:
  (引数なし)      サービスとして起動（WinSW から呼ばれる）
  debug           コンソールで実行（ログを画面にも出す。Ctrl+C で終了）
  stop            実行中のサービスに停止を要求（WinSW が停止時に実行）
  notify PAYLOAD  トースト通知を表示（サービスが内部で使用）
サービスの登録・削除は deploy\install.ps1 / deploy\uninstall.ps1 で行う"""


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv if argv is None else argv
    if len(argv) == 1:
        run_service()
    elif argv[1] == "debug":
        run_service(console=True)
    elif argv[1] == "stop":
        sys.exit(request_stop())
    elif argv[1] == "notify" and len(argv) == 3:
        # サービスがユーザーのセッションで起動する補助プロセス
        from .toast import main as toast_main

        sys.exit(toast_main(argv[2]))
    else:
        print(USAGE, file=sys.stderr)
        sys.exit(2)
