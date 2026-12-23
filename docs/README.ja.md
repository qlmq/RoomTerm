# RoomTerm

[English](../README.md) | 日本語

ドッキングウィンドウで自由にレイアウトできる Windows 用ターミナル（試作段階）。

![エディター、テストの結果、Git のログをペインに並べた RoomTerm](images/screenshot.png)

## 必要なもの

- Windows 11（動作を確認しているのは Windows 11 だけです）
- [uv](https://docs.astral.sh/uv/)（Python 3.15 と必要なライブラリは uv が用意します）

## 起動

このリポジトリをダウンロードするかクローンし、そのフォルダーで実行します。

```powershell
uv run roomterm
```

初回は、必要なライブラリのダウンロードに時間がかかります。

`make-shortcut.bat` をダブルクリックすると、コンソール窓を出さずに起動するショートカットをこのフォルダーに作ります。デスクトップとスタートメニューに作るかどうかは、途中で聞かれます。フォルダーを移動したときや `.venv` を作り直したときは、もう一度実行してください。

起動中にもう一度起動すると、新しいウィンドウが開きます。起動していなければ、前回のウィンドウをすべて復元します。

## 操作

| 操作 | 最初のキー |
|---|---|
| 新しいタブ（操作中のペインと同じシェル） | Ctrl+Shift+T |
| 右に分割 | Ctrl+Shift+D |
| 下に分割 | Ctrl+Shift+E |
| ペインを閉じる（シェルも終了） | Ctrl+Shift+W |
| コピー | 選択して Ctrl+C、または右クリック |
| 設定 | Ctrl+, |
| 貼り付け | Ctrl+V、または選択なしで右クリック |

コピーと貼り付け以外のキーは、設定画面の「Shortcuts」で変えられます。タブとウィンドウの名前の変更、新しいウィンドウ、セッションマネージャー、再起動、終了にもキーを割り当てられます（最初は割り当てなし）。割り当てたキーは、ターミナルの中のプログラムには届かなくなります。

ダブルクリックで単語、トリプルクリックで行を選択します。Alt を押しながらドラッグすると、四角い範囲を選択できます。Vim など、自分でマウスを使うプログラムの中では、Shift を押しながら選択します。

コピーしたファイルや Snipping Tool で撮った画像は、パスとして貼り付けます。画像のパスは、Claude Code では `[Image #1]` になります。

Claude Code など、対応を問い合わせてくるプログラムには、Shift+Enter と Ctrl+Enter を Enter と区別して送ります。Claude Code では Shift+Enter で改行できます。変えたいときは、[Claude Code 側のキー設定](https://code.claude.com/docs/en/keybindings)（`~/.claude/keybindings.json`）で指定します。たとえば、Enter で改行し、Shift+Enter で送信するには次のように書きます。

```json
{
  "bindings": [
    {
      "context": "Chat",
      "bindings": { "enter": "chat:newline", "shift+enter": "chat:submit" }
    }
  ]
}
```

タブをドラッグすると、移動・タブ化・切り離しができます。タブの右クリックメニューからも切り離せます。

タブをダブルクリックするか、右クリックメニューの「タブの名前を変更...」を選ぶと、名前を変えられます。空にすると自動の名前に戻ります。変えた名前は、次回の起動やセッションを開いたときにも復元します。

左上のアイコンをクリックすると、メニューが出ます。「ウィンドウの名前を変更...」で付けた名前はタスクバーに出るので、ウィンドウを見分けられます。名前は、タブの名前と同じように復元します。

同じメニューから、RoomTerm を再起動・終了できます。どちらもすべてのウィンドウが対象で、Claude Code が作業中のときは確認が出ます。×ボタンは、そのウィンドウだけを閉じます。

ペインを別のウィンドウへ移すことはできません。

## シェルの選択

タイトルバーに、このPCで見つかったシェル（PowerShell、PowerShell 7、コマンドプロンプト、WSL の各ディストリビューション、Git Bash）のボタンが並びます。

- クリック: 新しいタブで開く
- Alt+クリック: 右に分割して開く
- 右クリック: 開き方の選択、ツールバーに表示しない設定

分割ボタンは、操作中のペインと同じシェルで開きます。既定のシェル、ツールバーに出すシェルとその順番（ドラッグで並べ替え）は、設定画面の「Shells」で変えられます。

自分のシェルは `data/profiles.json` で追加できます。見つかったシェルと同じ `name` にすると、そのシェルの設定を置き換えます。`cwd` と `env` は省略できます。

```json
{
  "profiles": [
    {"name": "Project", "command": ["pwsh.exe", "-NoLogo"], "cwd": "C:/Dev", "env": {"MODE": "dev"}}
  ]
}
```

## フォントと配色

設定画面の「Appearance」で、フォントと大きさ、アンチエイリアス（Windows Terminal と同じグレースケールか、ClearType）、カーソルの形と点滅、配色を選べます。フォントとカーソルは右側の見本で確かめられ、OK を押すと開いているペインにも反映されます。配色は選んだ時点で窓全体が試し表示になり、キャンセルで元に戻ります。

「Tabs」では、タブのフォントと高さ、×ボタンの表示（常に表示、カーソルを合わせたときだけ、表示しない）を選べます。これも、選んだ時点で試し表示になります。

配色は、Windows ターミナルと同じ Campbell（既定）と、Nord・Catppuccin・Dracula・GitHub・Nightfox など、合わせて60種類です。端末の中だけでなく、タイトルバー・タブ・メニュー・設定画面の色も変わります。背景に近くて読みにくい文字は、読める明るさに自動で補正されます。

配色を足すには、`src/roomterm/color_schemes.json` に同じ形式で追加します（`window` が端末以外の色）。出典とライセンスは `docs/THIRD_PARTY_NOTICES.md` にあります。

## 配置の保存と復元

開いているウィンドウの位置と名前、ペインの配置・タブ名・プロファイル・現在のフォルダーを `data/session.json` に保存し、次回起動時に復元します。保存するのは終了時と、変化があったときの30秒ごとです。先に閉じたウィンドウは復元しませんが、最後のウィンドウまで3秒以内に続けて閉じたときは、まとめて復元します。

シェルは新しく起動するので、実行中だったプログラムや画面の内容は戻りません。

フォルダーは、シェルがプロンプトを出すたびに、画面に見えない制御文字で RoomTerm に知らせます（シェルの設定ファイルは変更しません）。対応するのは PowerShell、PowerShell 7、コマンドプロンプト、Git Bash で、ネットワーク上のフォルダー（`\\server\...`）は復元しません。

Claude Code は、同じフォルダーで `claude --resume` を実行して元の会話を開き直します（起動時に付けたオプションは引き継ぎません）。そのために `~/.claude` のセッション情報を読みますが、書き換えることも、外部に送ることもありません。

最初の配置に戻すには、アプリを閉じた状態で `data/session.json` を削除してください。

設定や配置のファイルは、すべてリポジトリの `data/` に置きます（Git の管理対象外）。

## セッションマネージャー

左上のアイコンのメニューの「セッション...」で開きます。ウィンドウやセッションを選んでダブルクリックするか、Enter を押すと開きます。

- 開いているウィンドウ: 選ぶとそのウィンドウに切り替わる。「名前を付けて保存」で、保存したセッションになる
- 保存したセッション: 開いている間は、ウィンドウの変化に合わせて自動で更新される。削除するまで消えない
- 自動保存: 15分ごと、ウィンドウを閉じたとき、終了したときの状態。それぞれ最新の10件を残す。名前を付けると、保存したセッションになる

セッションは `data/sessions/` に1つずつファイルで保存します。

## 言語

画面は英語が標準です。設定画面の「General」で言語を選ぶと、次回の起動から変わります（`data/settings.json` に保存）。

翻訳は `src/roomterm/translations/<言語コード>.json` です。英語の原文をキーにし、`_language` に言語名を書きます。ファイルを追加すると選択肢に現れます。

```powershell
uv run python -m roomterm.translation_check                # 訳の抜け・未使用・{} の不一致を検査
uv run python -m roomterm.translation_check --missing fr   # 足りない項目を JSON で出力
```

## 構成

`src/roomterm/` の中の主なファイルです。

- `conpty.py`: Windows の疑似コンソール（ConPTY）API の呼び出し
- `pty_session.py`: シェルを起動し、入出力を中継
- `terminal_widget.py`: 端末のペイン。画面とシェルをつなぐ（次に開くペインの分を1つ、裏で先に用意しておく。シェルは開くまで起動しない）
- `terminal_view.py`, `terminal_font.py`, `terminal_glyphs.py`: 端末画面の描画と、キー・マウスの処理
- `ghostty_vt.py`: シェルの出力を解釈する `libghostty-vt` の呼び出し
- `window_manager.py`: 複数のウィンドウの管理と、まとめての保存・復元
- `main_window.py`: 1つのウィンドウと、`PySide6-QtAds` によるドッキング
- `single_instance.py`: 二重起動の検出（起動中の RoomTerm に新しいウィンドウを頼む）
- `native_frame.py`, `title_bar.py`: ツールバーと一体化したタイトルバー（枠・影・スナップは Windows 標準のまま）
- `appearance.py`, `color_schemes.json`: フォント・配色・カーソル・タブ
- `theme.py`, `icons/`: 端末以外の部分の色とスタイル、アイコン
- `i18n.py`, `translations/`: 翻訳
- `session_store.py`: 配置の保存と読み込み
- `session_library.py`, `session_dialog.py`: 名前付きセッションと自動保存の履歴、その画面
- `shell_integration.py`: シェルに現在のフォルダーを知らせてもらう設定
- `claude_sessions.py`: ペインで動いている Claude Code のセッションの検出（次の起動での再開用）
- `shells.py`, `profiles.py`: シェルの検出と定義
- `settings_dialog.py`, `settings.py`: 設定画面と保存
- `shortcuts.py`: キーを割り当てられる操作と、そのキー

`vendor/` は、[Ghostty](https://ghostty.org) の端末ライブラリ `libghostty-vt` の Windows 用配布ファイルです（MIT、バージョンと入手元は `versions.json`）。

## テスト

```powershell
uv run pytest
```

## ライセンス

[MIT License](../LICENSE) です。

配色と `libghostty-vt` の出典とライセンス、別途インストールされるライブラリ（PySide6 と PySide6-QtAds、いずれも LGPL）については、[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) を見てください。
