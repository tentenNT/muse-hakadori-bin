# pipeline/

RSS取得、記事DB、AI編集、紙面配分、版JSON生成を行う決定的なパイプラインを置きます。

現在の初期ソースは第0段階の探針だけです。

- `probe.py`：SQLite永続化、SQLite上の版登録の冪等性、Geminiモデル情報取得を確認する。Museスペース登録アクションの検証は含まない
- `tests/test_probe.py`：探針の単体テスト

実行例と合格条件は `../docs/stage0-probe.md` を参照してください。

SQLite、評価履歴、成分表の実データ、APIキーはこのリポジトリへ含めません。
