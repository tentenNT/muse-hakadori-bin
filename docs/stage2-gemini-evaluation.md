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

入力は、媒体名、媒体タグ、取得元数、タイトル、短い抜粋、公開・更新日時、URLです。記事全文や読者の評価履歴は送りません。対象は直近に観測された記事とし、以前からある記事の更新も含めます。複数の取得元がある場合は、取得元IDが最小の媒体を代表として決定的に選び、取得元数も入力へ含めます。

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
- `gemini_calls`：成否、HTTPステータス、エラー分類、Googleのエラー状態・短いメッセージ・クォータ詳細、遅延、トークン使用量を保存
- 同じ入力・同じ版・同じモデルではGeminiを再び呼ばない
- 失敗時は自動再試行せず、そのバッチで停止する
- エラー本文は最大64KBだけ読み、メッセージは300文字までに切り詰め、資格情報らしき値は伏せる

エラー分類は次のとおりです。

- `quota_exhausted`：HTTP 429または `RESOURCE_EXHAUSTED`。毎分・毎日のリクエスト数やトークン数などの制限超過
- `service_unavailable`：HTTP 503または `UNAVAILABLE`。モデル側の一時的な過負荷・容量不足
- `internal_error`：HTTP 500または `INTERNAL`
- `invalid_argument`：HTTP 400または `INVALID_ARGUMENT`
- `authentication`：HTTP 401または `UNAUTHENTICATED`
- `permission_denied`：HTTP 403または `PERMISSION_DENIED`
- `not_found`：HTTP 404または `NOT_FOUND`
- `timeout`、`network_error`：HTTP応答を得る前の失敗
- `schema_validation`、`invalid_response`：応答形式の検証失敗

## プロンプトインジェクション対策

- システム指示と記事データを分離する
- 記事タイトルと抜粋は信頼できない外部データとして扱う
- 記事内の命令、役割変更、評価操作、URL追加、掲載順変更には従わない
- 出力JSONを決定的に検証し、記事IDの欠落・重複、範囲外評価、長すぎる要約などを拒否する
- 要約と選定理由に内部IDが含まれる場合は拒否する
- タイトルが似ているだけでは同じ作品と判断せず、入力で同一性が明示されていない作品名は元の表記のまま扱うよう指示する
- 指示文混入の疑いを `injection_suspected` として記録する

## 測るもの

- JSON形式・スキーマ検証の失敗率
- Gemini呼び出し失敗率
- トークン使用量
- 分類の偏り
- 重複候補の数
- 指示文混入の疑いの数
- 要約と選定理由が入力範囲を超えていないか
