import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect
import compose
import evaluate


def candidate(article_id, tag, source, event, importance=3, novelty=3):
    return {
        "article_id": article_id,
        "tag": tag,
        "title": f"Article {article_id}",
        "sourceName": source,
        "sourceUrl": f"https://example.com/{article_id}",
        "publishedAt": "2026-12-27T00:00:00Z",
        "summary": "Summary",
        "selectionReason": "Reason",
        "importance": importance,
        "novelty": novelty,
        "event_key": event,
        "last_observed_at": "2026-12-27T00:00:00Z",
    }


class ComposeTest(unittest.TestCase):
    def test_select_items_respects_source_and_event_limits(self):
        candidates = [
            candidate(1, "AI・開発", "A", "same-event", 5),
            candidate(2, "AI・開発", "B", "same-event", 5),
            candidate(3, "AI・開発", "A", "event-3", 4),
            candidate(4, "AI・開発", "A", "event-4", 4),
            candidate(5, "MTG", "C", "event-5", 3),
        ]
        selected = compose.select_items(candidates, total=4)
        self.assertEqual([item["article_id"] for item in selected], [1, 3, 5])
        self.assertEqual(
            len([item for item in selected if item["sourceName"] == "A"]), 2
        )
        self.assertEqual(
            len([item for item in selected if item["event_key"] == "same-event"]), 1
        )

    def test_select_items_fills_quota_before_exploration(self):
        candidates = [
            candidate(1, "ゲーム・アニメ・東方", "A", "event-1", 5),
            candidate(2, "ゲーム・アニメ・東方", "B", "event-2", 5),
            candidate(3, "ゲーム・アニメ・東方", "C", "event-3", 5),
            candidate(4, "ゲーム・アニメ・東方", "D", "event-4", 5),
            candidate(5, "AI・開発", "E", "event-5", 2),
        ]
        selected = compose.select_items(candidates, total=4)
        self.assertEqual([item["article_id"] for item in selected], [1, 2, 3, 5])

    def test_content_hash_ignores_internal_article_id(self):
        edition = {
            "editionId": "2026-12-27-evening",
            "date": "2026-12-27",
            "slot": "evening",
            "title": "捗り便 2026年12月27日 夕刊",
            "items": [
                {
                    "tag": "AI・開発",
                    "title": "Article",
                    "sourceName": "Example",
                    "sourceUrl": "https://example.com/article",
                    "publishedAt": "2026-12-27T00:00:00Z",
                    "summary": "Summary",
                    "selectionReason": "Reason",
                    "_articleId": 1,
                }
            ],
        }
        public = compose.public_edition({**edition, "contentHash": "x"})
        self.assertNotIn("_articleId", public["items"][0])
        self.assertEqual(compose.content_hash(edition), compose.content_hash(public))

    def test_internal_reference_pattern(self):
        self.assertIsNotNone(
            compose.INTERNAL_REFERENCE_RE.search("ID179と関連する。")
        )
        self.assertIsNone(
            compose.INTERNAL_REFERENCE_RE.search("通常の新情報である。")
        )
        self.assertIsNone(
            compose.INTERNAL_REFERENCE_RE.search("article identity")
        )
        self.assertIsNotNone(
            compose.INTERNAL_REFERENCE_RE.search("article_idと関連する。")
        )

    def test_compose_and_mark_published_excludes_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "articles.sqlite3"
            conn = collect.connect(db)
            source = collect.SourceConfig(
                "Example", "https://example.com/feed.xml", "AI・開発"
            )
            row = collect.upsert_source(conn, source)
            conn.commit()
            item = collect.FeedItem(
                guid="1",
                url="https://example.com/article",
                title="Article",
                summary="Summary",
                published_at="2026-12-27T00:00:00Z",
                updated_at="",
            )
            collect.store_item(conn, row["id"], item, "2999-01-01T00:00:00Z")
            conn.commit()
            conn.close()

            conn = evaluate.connect(db)
            result = {
                "article_id": 1,
                "category": "AI・開発",
                "summary_ja": "要約。",
                "importance": 4,
                "novelty": 3,
                "selection_reason": "重要だから。",
                "event_key": "example-article",
                "duplicate_of_article_id": None,
                "injection_suspected": False,
            }
            conn.execute(
                """
                INSERT INTO gemini_results(
                    article_id, input_hash, prompt_version, schema_version,
                    model, result_json, created_at
                ) VALUES (1, 'hash', 'stage2-v1', 'stage2-v1', 'model', ?, ?)
                """,
                (json.dumps(result, ensure_ascii=False), "2999-01-01T00:00:00Z"),
            )
            conn.commit()
            conn.close()

            old_only = compose.compose(db, "2026-12-27", "evening", total=12)
            self.assertEqual(len(old_only["items"]), 0)

            conn = evaluate.connect(db)
            current_result = dict(result)
            current_result["summary_ja"] = "現行プロンプトの要約。"
            conn.execute(
                """
                INSERT INTO gemini_results(
                    article_id, input_hash, prompt_version, schema_version,
                    model, result_json, created_at
                ) VALUES (1, 'hash-v2', ?, 'stage2-v1', 'model', ?, ?)
                """,
                (
                    evaluate.PROMPT_VERSION,
                    json.dumps(current_result, ensure_ascii=False),
                    "2999-01-01T00:00:00Z",
                ),
            )
            newer_old_result = dict(result)
            newer_old_result["summary_ja"] = "旧プロンプトの新しい要約。"
            conn.execute(
                """
                INSERT INTO gemini_results(
                    article_id, input_hash, prompt_version, schema_version,
                    model, result_json, created_at
                ) VALUES (1, 'hash-v1-newer', 'stage2-v1', 'stage2-v1', 'model', ?, ?)
                """,
                (
                    json.dumps(newer_old_result, ensure_ascii=False),
                    "2999-01-01T00:00:00Z",
                ),
            )
            conn.commit()
            conn.close()

            edition = compose.compose(db, "2026-12-27", "evening", total=12)
            self.assertEqual(len(edition["items"]), 1)
            self.assertEqual(
                edition["items"][0]["summary"], "現行プロンプトの要約。"
            )
            excluded = compose.compose(
                db,
                "2026-12-27",
                "evening",
                total=12,
                excluded_article_ids={1},
            )
            self.assertEqual(len(excluded["items"]), 0)
            self.assertEqual(
                compose.mark_published(db, edition)["status"], "recorded"
            )
            self.assertEqual(
                compose.mark_published(db, edition)["status"], "existing"
            )

            bool_edition = json.loads(json.dumps(edition))
            bool_edition["items"][0]["_articleId"] = True
            with self.assertRaises(ValueError):
                compose.mark_published(db, bool_edition)

            duplicate_edition = json.loads(json.dumps(edition))
            duplicate_edition["items"].append(
                dict(duplicate_edition["items"][0])
            )
            duplicate_edition["contentHash"] = compose.content_hash(
                duplicate_edition
            )
            with self.assertRaises(ValueError):
                compose.mark_published(db, duplicate_edition)

            mismatched_edition = json.loads(json.dumps(edition))
            mismatched_edition["items"][0]["_articleId"] = 999
            with self.assertRaises(ValueError):
                compose.mark_published(db, mismatched_edition)

            next_edition = compose.compose(db, "2026-12-28", "evening", total=12)
            self.assertEqual(len(next_edition["items"]), 0)


if __name__ == "__main__":
    unittest.main()
