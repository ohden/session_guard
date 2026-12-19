"""Windows のトースト通知（ユーザーのセッションで動く補助プロセス側の処理）

サービスはセッション 0 で動くためトーストを直接表示できない。
サービスは対象ユーザーのセッションで `SessionGuard.exe notify <payload>` を起動し、
このモジュールがそのプロセス内でトーストを表示する。
"""

import base64
import json
import sys
from xml.sax.saxutils import escape

APP_ID = "SessionGuard"
APP_DISPLAY_NAME = "SessionGuard"


def encode_payload(title: str, message: str) -> str:
    """コマンドライン引数で安全に渡せる形式にする（改行や引用符を含むため）"""
    data = json.dumps({"title": title, "message": message}, ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(data).decode("ascii")


def decode_payload(payload: str) -> tuple[str, str]:
    data = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")).decode("utf-8"))
    return str(data["title"]), str(data["message"])


def _entry_args(orig_argv: list[str]) -> list[str]:
    """自プロセスの起動方法（オプション + スクリプト または -m モジュール）を取り出す"""
    args = orig_argv[1:]
    entry: list[str] = []
    for i, a in enumerate(args):
        if a == "-m":
            return entry + args[i : i + 2]
        entry.append(a)
        if not a.startswith("-"):
            break
    return entry


def notify_command(payload: str, orig_argv: list[str] | None = None) -> list[str]:
    """補助プロセスのコマンドライン（自分と同じ python.exe・同じ起動方法で notify を実行する）"""
    entry = _entry_args(sys.orig_argv if orig_argv is None else orig_argv)
    return [sys.executable, *entry, "notify", payload]


def build_toast_xml(title: str, message: str) -> str:
    """閉じるまで画面に残る（scenario="reminder"）トーストの XML"""
    lines = "".join(f"<text>{escape(line)}</text>" for line in message.splitlines() if line.strip())
    return (
        '<toast scenario="reminder">'
        "<visual><binding template=\"ToastGeneric\">"
        f"<text>{escape(title)}</text>{lines}"
        "</binding></visual>"
        '<actions><action content="閉じる" arguments="dismiss" activationType="system"/></actions>'
        "</toast>"
    )


def register_app_id() -> None:
    """トーストの送信元として表示されるアプリ名を登録する（現在のユーザーの HKCU）"""
    import winreg

    key_path = rf"Software\Classes\AppUserModelId\{APP_ID}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_DISPLAY_NAME)


def show_toast(title: str, message: str) -> None:
    from winrt.windows.data.xml.dom import XmlDocument
    from winrt.windows.ui.notifications import ToastNotification, ToastNotificationManager

    register_app_id()
    doc = XmlDocument()
    doc.load_xml(build_toast_xml(title, message))
    notifier = ToastNotificationManager.create_toast_notifier(APP_ID)
    notifier.show(ToastNotification(doc))


def main(payload: str) -> int:
    title, message = decode_payload(payload)
    show_toast(title, message)
    return 0
