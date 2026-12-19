"""サービス・通知プロセスの起動スクリプト（install.ps1 が C:\\Program Files\\SessionGuard に配置する）

同じフォルダの lib\\ に pip install --target で入れたパッケージを読み込んで起動する。
site.addsitedir は .pth を処理するため、pywin32 の DLL パス設定も有効になる。
"""

import os
import site

site.addsitedir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))

from sessionguard.service import main  # noqa: E402

main()
