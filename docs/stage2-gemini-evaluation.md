# 第2段階：凍結データでGemini評価

SQLiteに保存済みの記事候補だけをGeminiへ渡し、分類、要約、重要度、新規性、選定理由、出来事キー、重複候補、指示文混入の疑いを受け取ります。記事の発見、紙面配分、版発行、スペース登録は行いません。

## 実行

まず、APIを呼ばずに対象件数とキャッシュ件数を確認します。

```bash
python3 pipeline/evaluate.py --db /path/to/articles.sqlite3 --limit 30 --dry-run
```

評価を実行します。

```bash
python3 pipeline/evaluate.py --db /path/to/articles.sqlite3 --limit 30
```

モデルは `--model` または環境変数 `HAKADORI_GEMINI_MODEL` で指定できます。既定値は `gemini-3.5-flash-lite` です。

## 入力と出力

入力は、媒体名、媒体タグ、タイトル、短い抜粋、公開・更新日時、URLです。記事全文や読者の評価履歴は送りません。

出力は記事ごとに次の項目を持ちます。

- `category`
- `summary_ja`
- `importance`（1〜5）
- `novelty`（1〜5）
- `selection_reason`
- `event_key`
- `duplicate_of_article_id`
- `injection_suspected`

結果は件数だけの1行JSONで返ります。記事本文、要約一覧、候補一覧は標準出力へ出しません。

## キャッシュと記録

- `gemini_results`：入力ハッシュ、プロンプト版、スキーマ版、モデル名をキーに結果を保存
- `gemini_calls`：成否、HTTPステータス、エラー分類、遅延、トークン使用量を保存
- 同じ入力・同じ版・同じモデルではGeminiを再び呼ばない
- 失敗時は自動再試行せず、そのバッチで停止する
- エラー出力に例外メッセージや資格情報を含めない

## プロンプトインジェクション対策

- システム指示と記事データを分離する
- 記事タイトルと抜粋は信頼できない外部データとして扱う
- 記事内の命令、役割変更、評価操作、URL追加、掲載順変更には従わない
- 出力JSONを決定的に検証し、記事IDの欠落・重複、範囲外評価、長すぎる要約などを拒否する
- 指示文混入の疑いを `injection_suspected` として記録する

## 測るもの

- JSON形式・スキーマ検証の失敗率
- Gemini呼び出し失敗率
- トークン使用量
- 分類の偏り
- 重複候補の数
- 指示文混入の疑いの数
- 要約と選定理由が入力範囲を超えていないか
