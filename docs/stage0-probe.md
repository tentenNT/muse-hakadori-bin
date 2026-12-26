# 第0段階: 実行環境の検証

## 目的

RSS取得やAI編集の精度を評価する前に、この構成が技術的に成立するかだけを確認する。

## 検証項目

1. Muse cronエージェントから決定的なスクリプトを起動できること
2. SQLiteが永続領域で再実行後も残ること
3. cron文脈でSecure Vaultの代理資格情報を使い、実キーを露出させずにGeminiを呼べること
4. スペースへ版JSONを登録して表示できること
5. 同じ版IDを2回登録しても1件だけになり、内容が異なる場合はエラーになること

## ローカル探針

```bash
python3 pipeline/probe.py --db /path/to/persistent/probe.sqlite3 record-run
python3 pipeline/probe.py --db /path/to/persistent/probe.sqlite3 record-run
python3 pipeline/probe.py --db /path/to/persistent/probe.sqlite3 register-edition \
  --edition-id 2026-12-27-morning \
  --content-hash example-hash
python3 pipeline/probe.py --db /path/to/persistent/probe.sqlite3 register-edition \
  --edition-id 2026-12-27-morning \
  --content-hash example-hash
```

2回目の `record-run` で実行回数が増え、2回目の `register-edition` が `existing` を返せば、SQLite永続化とSQLite上の版登録の冪等性を確認できる。

内容ハッシュを変えて同じ版IDを登録した場合は、エラーになることを確認する。

これはローカル探針であり、Museスペース登録アクションの検証ではない。スペース実体を作成した後、実環境探針として同じ版ID・同じ内容、同じ版ID・異なる内容の両方を登録アクションで確認する。

## Gemini探針

```bash
python3 pipeline/probe.py check-gemini --model gemini-3.5-flash-lite
```

この探針はモデル情報だけを読み、記事や画像を送信しない。実キーは引数、環境変数、ログへ出さない。モデル名は `--model`、または環境変数 `HAKADORI_GEMINI_MODEL` で指定できる。エラー出力は例外クラス、HTTPステータス、エラー分類に留め、例外文字列やリクエスト内容は出さない。

対話実行で成功しても、cron文脈で成功したことにはならない。cronから同じコマンドを起動し、承認待ちで止まらないことを確認する。

## 合格条件

- cron実行が最後まで完了する
- SQLiteの実行回数が再実行で増える
- Geminiモデル情報取得がHTTP 200になる
- スペースに登録した版が表示される
- 同じ版ID・同じ内容の再登録で件数が増えない
- 同じ版ID・異なる内容の登録がエラーになる
- ログ、DB、版JSONにAPIキーが含まれない

## 失敗時の扱い

- cron起動に失敗した場合は、RSS取得や編集機能を作り込まず、実行方式を見直す
- Secure Vaultがcron文脈で使えない場合は、秘密情報の置き場所を増やす前に代替案を検討する
- スペース登録が冪等でない場合は、定期発行を開始しない
