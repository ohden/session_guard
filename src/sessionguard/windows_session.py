"""Windows セッション API（pywin32 / win32ts）のラッパー"""

import logging
import os
import subprocess
import threading
from dataclasses import dataclass
from typing import Protocol

from .toast import encode_payload, notify_command

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Session:
    session_id: int
    user_name: str
    domain: str
    active: bool


class SessionApi(Protocol):
    def list_sessions(self) -> list[Session]: ...

    def notify(self, session_id: int, title: str, message: str) -> bool: ...

    def logoff(self, session_id: int) -> bool: ...


class WindowsSessionApi:
    """実際の Windows API を使う SessionApi 実装"""

    def __init__(self):
        import win32ts

        self._ts = win32ts
        self._server = win32ts.WTS_CURRENT_SERVER_HANDLE

    def list_sessions(self) -> list[Session]:
        """ユーザーがログオンしているセッションの一覧"""
        ts = self._ts
        sessions: list[Session] = []
        for info in ts.WTSEnumerateSessions(self._server):
            sid = info["SessionId"]
            try:
                user = ts.WTSQuerySessionInformation(self._server, sid, ts.WTSUserName)
                domain = ts.WTSQuerySessionInformation(self._server, sid, ts.WTSDomainName)
            except Exception as e:  # pywintypes.error
                logger.debug("セッション %d の情報を取得できません: %s", sid, e)
                continue
            if not user:
                continue
            sessions.append(Session(sid, user, domain or "", info["State"] == ts.WTSActive))
        return sessions

    def notify(self, session_id: int, title: str, message: str) -> bool:
        """指定セッションでトースト通知用の補助プロセスを起動する（終了は待たない）"""
        cmd = notify_command(encode_payload(title, message))
        try:
            if session_id == self._ts.ProcessIdToSessionId(os.getpid()):
                # コンソール実行（debug）時など、自分と同じセッションならそのまま起動する
                proc = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NO_WINDOW)
                wait = proc.wait
            else:
                wait = self._start_in_session(session_id, subprocess.list2cmdline(cmd))
        except Exception as e:
            logger.error("セッション %d で通知プロセスを起動できません: %s", session_id, e)
            return False
        threading.Thread(target=self._watch_exit, args=(session_id, wait), daemon=True).start()
        return True

    def _start_in_session(self, session_id: int, cmdline: str):
        """対象ユーザーとしてそのセッションでプロセスを起動する（LocalSystem 権限が必要）"""
        import win32con
        import win32event
        import win32process
        import win32profile

        token = self._ts.WTSQueryUserToken(session_id)
        try:
            env = win32profile.CreateEnvironmentBlock(token, False)
            si = win32process.STARTUPINFO()
            si.lpDesktop = "winsta0\\default"
            h_process, h_thread, _, _ = win32process.CreateProcessAsUser(
                token,
                None,
                cmdline,
                None,
                None,
                False,
                win32con.CREATE_NO_WINDOW | win32con.CREATE_UNICODE_ENVIRONMENT,
                env,
                None,
                si,
            )
        finally:
            token.Close()
        h_thread.Close()

        def wait() -> int:
            try:
                win32event.WaitForSingleObject(h_process, 60_000)
                return win32process.GetExitCodeProcess(h_process)
            finally:
                h_process.Close()

        return wait

    @staticmethod
    def _watch_exit(session_id: int, wait) -> None:
        code = wait()
        if code != 0:
            logger.error(
                "セッション %d の通知プロセスが異常終了しました（終了コード %s）。"
                r"詳細は対象ユーザーの %%LOCALAPPDATA%%\SessionGuard\notify-error.log",
                session_id,
                code,
            )

    def logoff(self, session_id: int) -> bool:
        try:
            self._ts.WTSLogoffSession(self._server, session_id, False)
            return True
        except Exception as e:
            logger.error("セッション %d のログオフに失敗しました: %s", session_id, e)
            return False
