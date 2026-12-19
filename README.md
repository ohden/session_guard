# SessionGuard - Windows Session Manager Service

SessionGuard は、Windows 上で動作する Python 製のバックグラウンドサービスです。設定ファイル（TOML）に基づいて対象ユーザーのセッションを監視し、1日の利用時間の上限や禁止時間帯に応じて、警告の表示と強制ログアウトを行います。

## 機能

### 1. ユーザーごとの管理
- 設定ファイルに記載されたユーザーのみが対象（記載のないユーザーは利用時間の計測も含めて一切処理しない）
- 上限時間・禁止時間帯はユーザーごとに設定する
- ユーザー名は `user` / `DOMAIN\user` / `user@domain` のいずれかの形式で指定できる（大文字小文字は区別しない）
- ファストユーザー切り替えで複数のセッションがある場合も、複数ユーザーを同時に管理できる

### 2. 1日の利用時間上限
- セッションが **Active** の時間だけを計測する（ユーザー切り替えで切断中のセッションは加算しない）
- 当日の累積利用時間が上限に達したら強制ログアウト
- 日本標準時（JST）の0時に累積時間をリセット
- 累積時間は状態ファイルに保存されるため、PC やサービスを再起動してもリセットされない
- スリープ復帰やサービス停止中の時間は加算しない

### 3. 禁止時間帯
- ユーザーごとに複数の禁止時間帯を設定可能
- 日をまたぐ時間帯（例: `20:00`〜`08:00`）も設定可能
- 禁止時間帯中は利用時間に関わらず強制ログアウト（禁止時間帯中に再ログインしても同様）
- 禁止時間帯が終わった後に再ログインした場合、当日の累積時間は引き継がれる

### 4. ログアウト前の警告
- ログアウトの `warning_minutes_before` 分前に、対象ユーザーの画面へ **Windows のトースト通知** で警告を表示する
- ログインした時点で条件を満たしている場合（禁止時間帯中・上限超過後など）は、警告なしで約5秒後にログアウトする（ログインは1秒ごとに確認）
- ログイン中に事前警告なしで条件を満たした場合（設定変更など）は、警告を表示して `grace_seconds` 秒後にログアウトする
- 集中モード（応答不可）が有効な場合は通知が表示されないことがあるが、ログアウトは予定どおり行う

### 5. 設定の即時反映
- `config.toml` を保存すると、次回のチェック時に反映される（サービスの再起動は不要）
- 設定に誤りがある場合はエラーログを出し、直前の有効な設定で動作を続ける

### 6. お試しモード
- `enable_logout = false` にすると、ログアウトを実行せずに判定・警告・ログ出力だけを行う

## システム要件

- **OS**: Windows 10 / 11（x64）
- **Python**: 3.15 以上（全ユーザー向けインストール。`install.ps1` が未インストールなら winget で導入する）
- **サービスのホスト**: [WinSW](https://github.com/winsw/winsw) v2.15.0（`install.ps1` が自動でダウンロードする）

自作の exe（PyInstaller など）は使わず、署名済みの `python.exe` で直接実行します。Smart App Control が有効な PC でもブロックされないようにするためです。

## インストール

### 1. サービスのインストール・更新

PowerShell で実行します。管理者権限がない場合は UAC の確認画面が表示され、許可すると新しいウィンドウで続行します。

```powershell
cd C:\wk\repos\SessionGuard
.\deploy\install.ps1
```

このスクリプトは次のことを行います。

- Python 3.15 がなければ winget で全ユーザー向けにインストール
- WinSW をダウンロードし、SHA-256 を確認して `C:\Program Files\SessionGuard\SessionGuard.exe` として配置
- `sessionguard` と依存パッケージを `C:\Program Files\SessionGuard\lib` に配置
- `C:\ProgramData\SessionGuard` を作成し、Administrators と SYSTEM のみアクセス可に設定
- `config.toml` がなければ `config.example.toml` からコピー（既存の設定は上書きしない）
- サービスを登録して起動

更新するときも同じコマンドを実行します。依存パッケージに変更がなければ `sessionguard` 本体だけを差し替えるので、数秒で終わります。依存パッケージを入れ直したい場合は `-Clean` を付けます。

```powershell
.\deploy\install.ps1 -Clean
```

> 「削除の準備中（marked for deletion）」で止まった場合は、サービス管理ツールやイベントビューアーを閉じてから再実行してください。

### 2. 設定の編集

管理者権限のエディタで `C:\ProgramData\SessionGuard\config.toml` を開き、対象ユーザーを設定します（後述）。保存すると自動で反映されます。

### 3. サービスの操作

```powershell
Get-Service SessionGuard      # 状態確認
Stop-Service SessionGuard     # 停止
Start-Service SessionGuard    # 起動
```

### 4. アンインストール

```powershell
.\deploy\uninstall.ps1              # 設定・状態・ログは残す
.\deploy\uninstall.ps1 -RemoveData  # 設定・状態・ログも削除
.\deploy\uninstall.ps1 -purge       # 関連するものをすべて削除（確認あり）
```

`-purge` は `-RemoveData` の内容に加えて、次のものを削除します。

- 全ユーザーの `%LOCALAPPDATA%\SessionGuard`（通知のエラーログ）
- Python 3.15（ほかのプログラムや `.venv` が使っている可能性があるため、個別に確認します）

通知の送信元名などのレジストリ（各ユーザーの HKCU）は残りますが、動作に影響はありません。

## 設定

`C:\ProgramData\SessionGuard\config.toml`

```toml
check_interval_seconds = 30
enable_logout = true
warning_minutes_before = 5
grace_seconds = 60

[[users]]
user_name = "yuika"
max_daily_usage_minutes = 60
prohibited_time_windows = [
    { start = "17:10", end = "18:00", memo = "夕方の使用禁止" },
    { start = "20:00", end = "08:00", memo = "夜の使用禁止" },
]

[[users]]
user_name = 'PC01\taro'   # バックスラッシュを含む場合はシングルクォートで囲む
max_daily_usage_minutes = 120
prohibited_time_windows = [
    { start = "22:00", end = "07:00", memo = "夜の使用禁止" },
]
```

### 全体の設定

| 項目 | 説明 | 範囲 |
|------|------|------|
| `check_interval_seconds` | チェック間隔（秒） | 5〜600（範囲外は境界値に丸める） |
| `enable_logout` | `false` にするとログアウトを実行しない（判定・警告・ログは行う） | `true` / `false` |
| `warning_minutes_before` | ログアウトの何分前に警告するか（0 = 事前警告なし） | 0 以上 |
| `grace_seconds` | 事前警告なしで条件を満たしたとき（ログイン中の設定変更など）、警告からログアウトまでの秒数。ログイン時点で満たしている場合は使わず、約5秒後にログアウト | 0〜600（範囲外は境界値に丸める） |

### ユーザーごとの設定（`[[users]]` 1つにつき1ユーザー）

| 項目 | 説明 |
|------|------|
| `user_name` | 対象ユーザー名（`user` / `DOMAIN\user` / `user@domain`）。重複した場合は最初の設定を使う |
| `max_daily_usage_minutes` | 1日の利用時間の上限（分）。0 以下なら上限なし |
| `prohibited_time_windows` | 禁止時間帯の配列。`start` / `end` は `HH:MM`（JST）、`memo` は任意。不要なら `[]` または省略 |

- 禁止時間帯の判定は「開始時刻 ≦ 現在時刻 < 終了時刻」です。開始と終了が同じ時間帯は無視されます
- 形式が不正な時間帯はその時間帯だけを無視し、エラーログを出します

## ファイルの配置

| 種類 | パス |
|------|------|
| Python | `C:\Program Files\Python315\python.exe` |
| サービス本体（WinSW） | `C:\Program Files\SessionGuard\SessionGuard.exe`、`SessionGuard.xml` |
| 起動スクリプト・パッケージ | `C:\Program Files\SessionGuard\sessionguard_service.py`、`lib\` |
| 設定ファイル | `C:\ProgramData\SessionGuard\config.toml` |
| 状態ファイル（当日の利用時間） | `C:\ProgramData\SessionGuard\state.json` |
| ログ | `C:\ProgramData\SessionGuard\logs\` |

`C:\ProgramData\SessionGuard` は Administrators と SYSTEM のみアクセスできるため、対象ユーザーが設定や利用時間を書き換えることはできません。

## ログ

| ファイル | 内容 |
|----------|------|
| `sessionguard.log` | アプリのログ（日次ローテーション、7日分保持） |
| `SessionGuard.wrapper.log` | WinSW のログ（サービスの起動・停止） |
| `SessionGuard.out.log` / `SessionGuard.err.log` | Python の標準出力・標準エラー（起動直後のエラーやトレースバック） |

```powershell
# リアルタイム監視（管理者権限）
Get-Content C:\ProgramData\SessionGuard\logs\sessionguard.log -Wait -Tail 20
```

ログの例:

```
2026-12-19 18:36:15 [INFO] ユーザー 'yuika' のログインを検出しました（本日の利用 21.6分）
2026-12-19 18:36:15 [WARNING] ユーザー 'yuika' に警告を表示します: 禁止時間帯（17:10～19:00 夕方の使用禁止）、300秒後にログアウト
2026-12-19 18:41:15 [CRITICAL] ユーザー 'yuika' を強制ログアウトします（セッション 2）: 禁止時間帯（17:10～19:00 夕方の使用禁止）
```

| レベル | 内容 |
|--------|------|
| `INFO` | 起動・停止、ログイン・ログアウトの検出、利用時間の定期記録 |
| `WARNING` | 警告の表示、設定値の補正 |
| `ERROR` | 設定・状態ファイルの読み込み失敗、Windows API の失敗 |
| `CRITICAL` | 強制ログアウトの実行 |

## 開発

### セットアップ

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

サービスとして登録せずに、コンソールで実行できます（ログは画面にも出力されます）。環境変数で設定ファイルやデータの置き場所を変更できます。

```powershell
$env:SESSIONGUARD_DATA_DIR = "$env:TEMP\sessionguard-dev"   # 状態ファイル・ログの置き場所
$env:SESSIONGUARD_CONFIG = ".\config.toml"                  # 設定ファイル（省略時はデータフォルダの config.toml）
python -m sessionguard debug
```

### プロジェクト構成

```
SessionGuard/
├── pyproject.toml
├── config.example.toml          設定ファイルの見本
├── src/sessionguard/
│   ├── config.py                設定の読み込み・検証・再読み込み
│   ├── clock.py                 JST の現在時刻
│   ├── windows_session.py       Windows セッション API（列挙・通知・ログオフ）
│   ├── state.py                 利用時間の保存
│   ├── policy.py                警告・ログアウトの判定（純粋関数）
│   ├── guard.py                 1回分のチェック処理
│   ├── toast.py                 トースト通知
│   ├── winrt_toast.py           トースト API の呼び出し（ctypes）
│   └── service.py               メインループ・コマンドライン
├── deploy/
│   ├── install.ps1              インストール・更新
│   ├── uninstall.ps1            アンインストール
│   ├── elevate.ps1              管理者権限での再実行（UAC）
│   ├── sessionguard_service.py  サービスの起動スクリプト
│   └── SessionGuard.xml         WinSW の設定
└── tests/
```

詳しい仕様は [.github/copilot-instructions.md](.github/copilot-instructions.md) を参照してください。

## トラブルシューティング

### サービスが起動しない
- `SessionGuard.err.log` と `SessionGuard.wrapper.log` にエラーが出ていないか確認
- `.\deploy\install.ps1 -Clean` で入れ直す

### ログアウトが実行されない
- `enable_logout` が `true` になっているか確認
- `user_name` が Windows のユーザー名と一致しているか確認（ログに「ログインを検出しました」が出ているか）
- `sessionguard.log` に設定ファイルのエラーが出ていないか確認

### 警告の通知が表示されない
- 対象ユーザーの集中モード（応答不可）が有効になっていないか確認（ログアウト自体は行われる）
- `sessionguard.log` に「通知プロセスが異常終了しました」が出ている場合は、対象ユーザーの `%LOCALAPPDATA%\SessionGuard\notify-error.log` を確認
