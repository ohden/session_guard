# SessionGuard プロジェクト - 開発仕様

## プロジェクト概要
SessionGuard は Python 製の Windows サービスです。設定ファイル（TOML）に基づいて Windows ユーザーのセッションを監視し、強制ログアウトポリシーを適用します。

- 言語: Python 3.15 以上
- 常駐方式: Windows サービス。サービスのホストには [WinSW](https://github.com/winsw/winsw)（x64 版）を使い、WinSW が Python のプロセスを起動・停止する
- 配布形式: 全ユーザー向けにインストールした Python（`C:\Program Files\Python315`）で直接実行する。自作の exe 化（PyInstaller）は行わない
  - 理由: Smart App Control が有効な PC では、署名のない自作 exe がブロックされるため。`python.exe` は PSF の署名があり、WinSW は実績があるため実行できる（v2.15.0 で確認済み）

## 機能

### 1. ユーザー識別
- 設定ファイルに対象ユーザーと、ユーザーごとのポリシーを列挙する
- 設定ファイルに記載されたユーザーのみが強制ログアウトの対象となる
- 記載のないユーザーは一切処理しない（利用時間の計測もしない）
- ユーザー名は `user` / `DOMAIN\user` / `user@domain` のいずれかの形式で指定できる（大文字小文字は区別しない）
- 複数の対象ユーザーを同時に管理できる（ファストユーザー切り替えで複数セッションが存在する場合を含む）

### 2. 強制ログアウト条件
各条件はユーザーごとに独立して判定する。

#### 2a. 1日の利用時間上限
- ユーザーごとに当日の累積利用時間を計測する
- 計測対象はセッション状態が **Active** の時間のみ（切断中のセッションは加算しない）
- 加算はチェックごとの経過時間（前回チェックからの差分）で行う。前回チェック時に Active だった場合のみ加算し、ログイン前の時間は含めない（サービス起動後の初回は現在の状態で判断する）。差分が `check_interval_seconds` の2倍を超える、または負の場合（スリープ復帰・サービス停止中・時刻変更など）は加算しない
- 日本標準時（JST / UTC+9）の0時に累積時間をリセットする。0時をまたぐセッションは0時以降の分のみ翌日に加算する
- 累積利用時間が上限以上になった場合、強制ログアウトを実行する
- 強制ログアウト後に再ログインした場合、当日の累積時間はリセットせず引き続き加算する
- 上限が 0 以下の場合は利用時間による制限を行わない

#### 2b. 禁止時間帯
- ユーザーごとに複数の禁止時間帯（開始時刻・終了時刻のペア、`HH:MM` 形式、JST）を設定できる
- 日をまたぐ時間帯（例: `22:00`〜`08:00`）も設定できる
- 判定は「開始時刻 ≦ 現在時刻 < 終了時刻」。開始と終了が同じ時間帯は無視する
- 現在時刻がいずれかの禁止時間帯に入った場合、利用時間に関わらず強制ログアウトを実行する
- 禁止時間帯中に再ログインした場合も、同様にログアウトする
- 禁止時間帯が終了した後に再ログインした場合、当日の累積利用時間は保持されたまま加算を再開する

### 3. 利用時間の永続化
- ユーザーごとの「対象日付（JST）」「当日の累積利用時間」「最終チェック時刻」を状態ファイルに保存する
- 警告済みかどうか・ログアウト予定時刻はメモリ上のみで保持する（サービス再起動後は警告を出し直す）
- 保存タイミング: 毎チェック時、およびサービス停止時
- サービス起動時に状態ファイルを読み込み、対象日付が当日（JST）であれば累積時間を引き継ぐ。当日でなければ 0 から開始する
- これにより、PC の再起動やサービスの再起動で累積時間がリセットされないようにする
- 書き込みは一時ファイルへ書いてから置き換える方式とし、書き込み途中の破損を防ぐ
- 状態ファイルが読めない・壊れている場合は警告ログを出し、0 から開始する

### 4. ログアウト前の警告
- ログアウトの `warning_minutes_before` 分前に、対象ユーザーのセッションへ警告を **Windows のトースト通知** で表示する
  - 利用時間上限: 残り時間が `warning_minutes_before` 分以下になった時点
  - 禁止時間帯: 禁止時間帯の開始 `warning_minutes_before` 分前になった時点
- 警告は同じ理由について1回だけ表示する（チェックのたびに繰り返さない）。対象ユーザーのセッションがすべてなくなった時点で警告済みの記録を消す
- 事前警告済みの理由でログアウト条件を満たした場合は、猶予なしでログアウトする
- ログインを検出した時点で条件を満たしている場合（禁止時間帯中・上限超過後のログインなど）は、警告なしで5秒後（`LOGIN_SETTLE_SECONDS`）にログアウトする。サインイン処理の途中でログオフすると、起動中のユーザーサービスのタイムアウトで約30秒待たされるため、少し待つ。サービス起動時にすでにログインしていた場合も同じ扱いとする
- ログイン中に事前警告なしで条件を満たした場合（設定変更、`warning_minutes_before = 0` など）は、即時に警告を表示し、`grace_seconds` 秒後にログアウトする
- メッセージにはログアウト理由（「禁止時間帯」「利用時間上限」）と、ログアウト予定時刻または残り時間を含める
- トーストの仕組み:
  - サービスはセッション 0 で動くため、トーストを直接表示できない。サービスは対象ユーザーのセッションで補助プロセス（`notify` コマンド）を起動し、補助プロセスがトーストを表示して終了する
  - 起動は `WTSQueryUserToken` + `CreateProcessAsUser`（LocalSystem 権限が必要）。サービスと同じセッションの場合（コンソールでの debug 実行時）は通常のプロセス起動で行う
  - 補助プロセスにはタイトル・本文を Base64 化した JSON として1引数で渡す（改行や引用符を安全に渡すため）
  - 補助プロセスの終了は別スレッドで待ち、異常終了した場合はエラーログを出す（サービスのループは止めない）。エラーの内容は起動スクリプトが対象ユーザーの `%LOCALAPPDATA%\SessionGuard\notify-error.log` に書く
  - 通知の送信元名は「SessionGuard」（補助プロセスが HKCU の `Software\Classes\AppUserModelId\SessionGuard` に登録する）
  - トーストは `scenario="reminder"` と「閉じる」ボタンで、ユーザーが閉じるまで画面に残す
  - 集中モード（応答不可）が有効な場合は表示されないことがある。その場合でもログアウトは予定どおり行う

### 5. ログアウト実行の有効/無効
- `enable_logout = false` の場合、**どちらの条件でも**ログアウトを実行しない（禁止時間帯・利用時間上限とも）
- この場合も利用時間の計測・条件判定・ログ出力・警告表示は通常どおり行い、ログには「ログアウト予定（無効化中のため未実行）」と記録する

### 6. 設定の即時反映
- 設定ファイルは毎チェック時に更新日時を確認し、変更されていれば再読み込みする（サービス再起動は不要）
- 再読み込みに失敗した場合（TOML の構文エラーや値の不正）は、エラーログを出して直前の有効な設定で動作を続ける
- 設定から削除されたユーザーは、以降判定の対象外とする（状態ファイルの記録は当日中は残してよい）

## 設定値の検証
| 項目 | 制約 | 不正時の扱い |
|------|------|--------------|
| `check_interval_seconds` | 5〜600 の整数 | 範囲外は境界値に丸め、警告ログ |
| `warning_minutes_before` | 0 以上の整数（0 = 事前警告なし） | 負数は 0 として扱う |
| `grace_seconds` | 0〜600 の整数 | 範囲外は境界値に丸め |
| `max_daily_usage_minutes` | 整数（0 以下 = 上限なし） | — |
| `start` / `end` | `HH:MM`（00:00〜23:59） | その時間帯のみ無視し、エラーログ |
| `user_name` | 空でない文字列、重複不可 | 空はそのエントリを無視。重複は先勝ちで警告ログ |

## アーキテクチャ

### モジュール構成（`src/sessionguard/`）

1. **config.py**
   - TOML（標準ライブラリ `tomllib`）を読み込み、`dataclass` に変換して値を検証する
   - `AppConfig`: `check_interval_seconds`, `enable_logout`, `warning_minutes_before`, `grace_seconds`, `users`
   - `UserConfig`: `user_name`, `max_daily_usage_minutes`, `prohibited_time_windows`
   - `TimeWindow`: `start`, `end`, `memo`
   - 更新日時の監視と再読み込みの機能を提供する

2. **clock.py**
   - JST の現在時刻を返す。テスト時に時刻を差し替えられるようにする
   - JST は `zoneinfo("Asia/Tokyo")` を使う（Windows では `tzdata` パッケージが必要）

3. **windows_session.py**
   - pywin32（`win32ts`）のラッパー
   - `WTSEnumerateSessions` でセッション一覧を取得する
   - 各セッションのユーザー名（`WTSUserName`）・ドメイン名（`WTSDomainName`）・状態（Active / Disconnected など）を返す
   - 指定セッションでの通知用補助プロセスの起動（`CreateProcessAsUser`）と、指定セッションのログオフ（`WTSLogoffSession`）を提供する
   - ログオフは条件判定に使ったセッション ID に対して実行する（アクティブなセッションを改めて取り直さない）

4. **state.py**
   - ユーザーごとの利用状態（`date`, `accumulated_seconds`, `last_check`）を保持する
   - JSON 形式の状態ファイルの読み書き（一時ファイル経由で置き換え）

5. **policy.py**
   - 純粋関数として判定ロジックを実装する（Windows API に依存しない）
   - 入力: ユーザー設定、利用状態、現在時刻（JST）
   - 出力: 「何もしない / 警告 / ログアウト」と理由、ログアウト予定時刻

6. **guard.py**
   - 1回分のチェック処理: セッション取得 → 対象ユーザー抽出 → 利用時間加算 → 日付リセット → 判定 → 警告・ログアウト → 状態保存
   - Windows API 呼び出しは `windows_session` を経由し、テストではモックに差し替えられるようにする

7. **service.py**
   - `check_interval_seconds` ごとに `guard` のチェック処理を実行するループ（WinSW から起動される）
   - 待機中は1秒ごとに対象ユーザーのセッションを確認し、変化（ログイン・ログアウト・切り替え）があればすぐにチェックする。ログアウト予定時刻になった場合も、間隔を待たずにチェックする
   - 停止要求の受け取り:
     - 名前付きイベント `SessionGuard-Stop`。WinSW が停止時に実行する `stop` コマンドがセットする（WinSW 標準の Ctrl+C 送信はコンソールに接続できず失敗する場合があるため使わない）
     - Ctrl+C / Ctrl+Break（コンソールでの `debug` 実行時）
   - 停止時に状態を保存する
   - コマンドライン: 引数なし = サービスとして実行、`debug` = コンソール実行（ログを画面にも出す）、`stop` = 停止要求、`notify PAYLOAD` = トースト表示（補助プロセス）
   - サービスの登録・削除は `deploy\install.ps1` / `deploy\uninstall.ps1` で行う

8. **toast.py**
   - 補助プロセス側のトースト表示（`winrt_toast.py` 経由で `ToastNotificationManager` を呼ぶ）
   - 補助プロセスのコマンドライン生成。自プロセスと同じ `python.exe`・同じ起動方法（`-I スクリプト` または `-m sessionguard`）で `notify` を実行する

9. **winrt_toast.py**
   - WinRT のトースト API を `ctypes` で直接呼び出す
   - PyPI の `winrt` パッケージは使わない（DLL に署名がなく、Smart App Control にブロックされるため）

10. **__main__.py**
   - `python -m sessionguard` で `service.main()` を呼ぶ（開発時用）

### 起動スクリプト（`deploy/sessionguard_service.py`）
- `C:\Program Files\SessionGuard\` に配置し、同じフォルダの `lib\`（`pip install --target` で導入）を `site.addsitedir` で読み込んでから `service.main()` を呼ぶ
- `site.addsitedir` は `.pth` を処理するため、pywin32 の DLL パス設定も有効になる
- 実行コマンド: `"C:\Program Files\Python315\python.exe" -I "C:\Program Files\SessionGuard\sessionguard_service.py"`
  - `-I`（隔離モード）で環境変数 `PYTHONPATH` やユーザーの site-packages を無視する

### WinSW の設定（`deploy/SessionGuard.xml`）
- `install.ps1` が `SessionGuard.exe`（WinSW-x64.exe を改名したもの）と同じフォルダに配置し、`__PYTHON__` を python.exe のパスに置き換える
- 実行アカウントは LocalSystem（WinSW の既定）。ユーザーのセッションで補助プロセスを起動するために必要
- `executable` / `arguments`: 上記の実行コマンド
- `stopexecutable` / `stoparguments`: 同じ起動スクリプトの `stop`。`stoptimeout`（20秒）を過ぎても終了しない場合は WinSW が強制終了する
- `onfailure`: 異常終了時は60秒後に再起動（1日でカウントをリセット）
- `logpath`: `C:\ProgramData\SessionGuard\logs`（WinSW 自身のログと、Python の標準出力・標準エラー。起動直後のエラーやトレースバックの確認用）。サイズでローテーション
- WinSW のバージョンと SHA-256 は `install.ps1` のパラメーターで固定する。更新するときは GitHub のリリースページに載っている値に両方とも書き換える

### ファイル配置（実行時）
| 種類 | パス |
|------|------|
| Python | `C:\Program Files\Python315\python.exe`（全ユーザー向けインストール） |
| サービスのホスト（WinSW） | `C:\Program Files\SessionGuard\SessionGuard.exe` と `SessionGuard.xml` |
| 起動スクリプト | `C:\Program Files\SessionGuard\sessionguard_service.py` |
| パッケージ | `C:\Program Files\SessionGuard\lib\` |
| 設定ファイル | `C:\ProgramData\SessionGuard\config.toml` |
| 状態ファイル | `C:\ProgramData\SessionGuard\state.json` |
| ログ | `C:\ProgramData\SessionGuard\logs\sessionguard.log`（アプリ）、`SessionGuard.wrapper.log` / `.out.log` / `.err.log`（WinSW） |

- `C:\ProgramData\SessionGuard` は Administrators と SYSTEM のみアクセス可とする（対象ユーザーが設定や状態を書き換えられないようにする）。設定の編集は管理者権限のエディタで行う
- Python とアプリは `C:\Program Files` 配下に置く。対象ユーザーは読み取り・実行のみ可能（補助プロセスを対象ユーザー権限で起動するため、読み取り・実行は必要）
- 設定ファイルのパスは環境変数 `SESSIONGUARD_CONFIG`、データディレクトリ（状態ファイル・ログ）は `SESSIONGUARD_DATA_DIR` で上書きできる（開発・テスト用）

### ログ
- 標準ライブラリ `logging` と `TimedRotatingFileHandler` で日次ローテーションし、7日分保持する
- 書式: `YYYY-MM-DD HH:MM:SS [LEVEL] message`
- レベルの使い分け:
  - `INFO`: 起動・停止、ログイン・ログアウトの検出、定期ステータス
  - `WARNING`: 警告メッセージの表示、設定値の補正
  - `ERROR`: 設定・状態ファイルの読み込み失敗、Windows API の失敗
  - `CRITICAL`: 強制ログアウトの実行

## プロジェクト構成
```
SessionGuard/
├── pyproject.toml
├── config.example.toml
├── .gitignore
├── src/
│   └── sessionguard/
│       ├── __init__.py
│       ├── __main__.py
│       ├── config.py
│       ├── clock.py
│       ├── windows_session.py
│       ├── state.py
│       ├── policy.py
│       ├── guard.py
│       ├── toast.py
│       ├── winrt_toast.py
│       └── service.py
├── deploy/
│   ├── sessionguard_service.py
│   ├── SessionGuard.xml
│   ├── install.ps1
│   ├── uninstall.ps1
│   └── elevate.ps1
├── tests/
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_config.py
│   ├── test_policy.py
│   ├── test_state.py
│   ├── test_guard.py
│   ├── test_service.py
│   └── test_toast.py
└── .github/
    └── copilot-instructions.md
```

## 設定ファイル例（`config.toml`）
```toml
check_interval_seconds = 30
enable_logout = true
warning_minutes_before = 5
grace_seconds = 60

[[users]]
user_name = "yuika"
max_daily_usage_minutes = 60
prohibited_time_windows = [
    { start = "17:10", end = "19:00", memo = "夕方の使用禁止" },
    { start = "20:00", end = "08:00", memo = "夜の使用禁止" },
]

[[users]]
user_name = 'PC01\taro'   # バックスラッシュを含む場合はシングルクォートが楽
max_daily_usage_minutes = 120
prohibited_time_windows = [
    { start = "22:00", end = "07:00", memo = "夜の使用禁止" },
]
```
- `[[users]]` 1つが1ユーザー。上限時間・禁止時間帯はすべてユーザーごとの設定で、全員共通の設定はない
- 禁止時間帯はインラインテーブルの配列で書く（どのユーザーの時間帯かが一目で分かるため）。`[[users.prohibited_time_windows]]` 形式も読み込めるが、見本では使わない

## 状態ファイル例（`state.json`）
```json
{
  "users": {
    "yuika": {
      "date": "2026-12-19",
      "accumulated_seconds": 2712.4,
      "last_check": "2026-12-19T16:42:10+09:00"
    }
  }
}
```

## 依存パッケージ
- 実行時: `pywin32`（312 以上。3.15 用 wheel を確認済み）, `tzdata`
- 開発時: `pytest`

## ビルド・デプロイ

### Python のインストール（初回のみ・全ユーザー向け）
```powershell
winget install --id Python.Python.3.15 -e --scope machine
```
- 同じバージョンがユーザー単位で入っている場合は、先に `winget uninstall --id Python.Python.3.15 --scope user` で削除する（同一バージョンを両方の範囲に入れることはできない）

### 開発環境のセットアップ
```powershell
cd C:\wk\repos\SessionGuard
& "C:\Program Files\Python315\python.exe" -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

### テスト
```powershell
pytest
```

### コンソールでの動作確認
```powershell
# 作業用フォルダの設定・状態・ログを使う例
$env:SESSIONGUARD_DATA_DIR = "$env:TEMP\sessionguard-dev"
python -m sessionguard debug
```

### Windows サービスとしてインストール・更新
```powershell
cd C:\wk\repos\SessionGuard
.\deploy\install.ps1
```
- 管理者権限がない場合は UAC を表示し、同じ引数で新しいウィンドウの管理者権限の PowerShell から実行し直す（`elevate.ps1`。`uninstall.ps1` も同じ）
- Python（`-Python` で指定したパス。既定は `C:\Program Files\Python315\python.exe`）がなければ、winget で Python 3.15 を全ユーザー向けにインストールする
- サービスを止める前に `sessionguard` の wheel をビルドしておく（停止時間を短くするため）
- WinSW を GitHub からダウンロードし、SHA-256 を確認して `C:\Program Files\SessionGuard\SessionGuard.exe` として配置する（同じものが配置済みならダウンロードしない。ハッシュが一致しなければ中止）
- パッケージを `C:\Program Files\SessionGuard\lib` に入れる
  - 依存パッケージの指紋（Python のバージョン + `pyproject.toml` の `[project].dependencies`）を `lib\.sessionguard-deps` に記録する
  - 指紋が前回と同じなら `sessionguard` 本体だけを差し替える（数秒で終わる）。違う場合や `-Clean` 指定時は `lib` を作り直す（依存パッケージ約1800ファイルの書き込みに数分かかることがある）
- `lib` のアクセス権を継承に戻す（`pip --target` は非公開の一時フォルダーの権限を引き継ぐため、そのままでは対象ユーザー権限の補助プロセスが読み込めない）
- 起動スクリプトと `SessionGuard.xml` を配置する
- `C:\ProgramData\SessionGuard` を作成してアクセス権を設定する。`config.toml` がなければ `config.example.toml` からコピーする（既存の設定は上書きしない）
- サービスを登録して起動する。既存のサービスは削除してから登録し直す（WinSW 2.x には設定を反映し直す `refresh` コマンドがないため）
- 更新デプロイも同じスクリプトで行う（停止 → 入れ直し → 登録し直し → 起動）
- 「削除の準備中（marked for deletion）」で止まった場合は、サービス管理ツールやイベントビューアーを閉じてから再実行する
- スクリプトは Windows PowerShell 5.1 でも文字化けしないよう ASCII のみで記述する

### サービスのアンインストール
```powershell
.\deploy\uninstall.ps1              # 設定・状態・ログは残す
.\deploy\uninstall.ps1 -RemoveData  # 設定・状態・ログも削除
.\deploy\uninstall.ps1 -purge       # 関連するものをすべて削除（確認あり）
```
- `-purge` は `-RemoveData` に加えて、全ユーザーの `%LOCALAPPDATA%\SessionGuard` と Python 3.15 を削除する
  - 通知関連のレジストリ（HKCU）は削除しない。ログアウト中のユーザーの分はハイブの読み込みが必要になり、残っても影響がないため
  - `%LOCALAPPDATA%\SessionGuard`: 対象ユーザーが書き換えられる場所なので、管理者権限で再帰削除せず、`notify-error.log` と空のフォルダーだけを削除する（リンクなら何もしない）
  - Python は他の用途で使われている可能性があるため、個別に確認してから winget で削除する

## テスト方針
- `policy.py` と `state.py` は Windows API に依存しないため、時刻を差し替えて単体テストする
  - JST 0時リセット、0時をまたぐセッション
  - 日をまたぐ禁止時間帯の境界値（開始ちょうど・終了ちょうど）
  - 警告タイミング、警告の重複抑止
  - `enable_logout = false` のとき両条件ともログアウトしないこと
  - 状態ファイルの復元（当日・前日・破損）
- `guard.py` は `windows_session` をモックに差し替えてテストする（複数ユーザー・複数セッション）
- `toast.py` は XML の生成・引数の受け渡し・補助プロセスのコマンドライン生成をテストする

## 今後の開発課題
1. **統合テスト**: 実機でのサービスのインストール・ライフサイクルのテスト
2. **ログ強化**: Windows イベントログへの出力
3. **設定UI**: 非技術者向けの設定ツール
4. **配布**: MSI インストーラーとしてのパッケージング
