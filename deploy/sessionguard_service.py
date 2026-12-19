"""サービス・通知プロセスの起動スクリプト（install.ps1 が C:\\Program Files\\SessionGuard に配置する）

同じフォルダの lib\\ に pip install --target で入れたパッケージを読み込んで起動する。
site.addsitedir は .pth を処理するため、pywin32 の DLL パス設定も有効になる。
"""

import os
import site
import sys
import traceback

site.addsitedir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))


def write_notify_error() -> None:
    """通知プロセスのエラーを残す。対象ユーザーの権限で動くため、サービスのログには書き込めない"""
    log_dir = os.path.join(os.environ["LOCALAPPDATA"], "SessionGuard")
    os.makedirs(log_dir, exist_ok=True)
    with open(os.path.join(log_dir, "notify-error.log"), "w", encoding="utf-8") as f:
        traceback.print_exc(file=f)


try:
    from sessionguard.service import main

    main()
except Exception:
    if sys.argv[1:2] == ["notify"]:
        write_notify_error()
    raise
