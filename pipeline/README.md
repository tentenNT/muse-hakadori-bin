# pipeline/

RSS取得、記事DB、AI編集、紙面配分、版JSON生成を行う決定的なパイプラインを置きます。

現在の実装は第0段階の探針と、第1段階の影の収集です。

- `probe.py`：SQLite永続化、SQLite上の版登録の冪等性、Geminiモデル情報取得を確認する
- `collect.py`：RSS／Atomを取得し、記事候補、取得元、内容変更履歴、実行件数をSQLiteへ保存する。AI編集と版発行は行わない
- `sources.example.json`：取得元設定の例。実設定は永続領域へ置く
- `tests/`：探針と収集の単体テスト

実行例と合格条件は `../docs/stage0-probe.md` と `../docs/stage1-shadow-collection.md` を参照してください。

SQLite、評価履歴、成分表の実データ、APIキーはこのリポジトリへ含めません。
