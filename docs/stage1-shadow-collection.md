# 第1段階：影の収集

RSS／Atomを設定ファイルの範囲だけで取得し、記事候補をSQLiteへ保存します。AI編集、版生成、スペース登録は行いません。

## 設定

`pipeline/sources.example.json` を基に、永続領域へ実設定を置きます。実設定とSQLiteはリポジトリへ入れません。

```json
{
  "sources": [
    {
      "name": "媒体名",
      "feed_url": "https://example.com/feed.xml",
      "tag": "AI・開発",
      "enabled": true,
      "max_items": 50
    }
  ]
}
```

## 実行

```bash
python3 pipeline/collect.py \
  --config /path/to/sources.json \
  --db /path/to/articles.sqlite3
```

結果は1行JSONで返ります。記事本文や候補一覧は出力しません。

## 保存するもの

- `sources`：媒体、タグ、ETag、Last-Modified、連続失敗回数、最終状態
- `articles`：canonical URL、タイトル、短い抜粋、公開・更新・観測日時、内容ハッシュ
- `article_sources`：記事と取得元フィード、フィード内GUID
- `article_versions`：同じ記事の内容変更履歴
- `collection_runs`：取得成功、未変更、失敗、新規、更新、重複、日時欠落の件数

## 取得規則

- 条件付きGETを使う
- User-Agentで取得主体を名乗る
- 応答は2MBまで
- HTTP(S)以外の記事URLは保存しない
- 追跡用クエリとフラグメントを除いてcanonical URLを作る
- GUIDは同じ取得元フィード内だけで同一性判定に使う
- 403、429、その他の取得失敗は媒体単位で記録し、回避策を使わない
- 一部媒体の失敗で全体を止めない

## 測るもの

- 取得成功率
- 重複率
- 古い記事の混入率
- 公開日時の欠落・異常率
- 候補数
- 媒体の偏り
