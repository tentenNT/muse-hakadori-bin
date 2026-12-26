import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect


RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Example</title>
<item><guid>article-1</guid><link>https://example.com/a?utm_source=rss</link>
<title> First &amp; article </title><description>&lt;p&gt;Summary&lt;/p&gt;</description>
<pubDate>Sun, 27 Dec 2026 00:00:00 GMT</pubDate></item>
<item><guid>article-2</guid><link>javascript:alert(1)</link><title>Bad</title></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>tag:example.com,2026:1</id><link href="https://example.com/b"/>
<title>Atom article</title><summary>Atom summary</summary>
<published>2026-12-27T01:00:00+09:00</published>
<updated>2026-12-27T02:00:00+09:00</updated></entry></feed>"""


class CollectTest(unittest.TestCase):
    def test_canonical_url_removes_tracking_and_fragment(self):
        self.assertEqual(
            collect.canonical_url("HTTPS://Example.COM/a/?utm_source=x&id=1#part"),
            "https://example.com/a/?id=1",
        )
        self.assertNotEqual(
            collect.canonical_url("https://example.com/story"),
            collect.canonical_url("https://example.com/story/"),
        )
        self.assertEqual(collect.canonical_url("javascript:alert(1)"), "")

    def test_parse_rss(self):
        items = collect.parse_feed(RSS, 50)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].url, "https://example.com/a")
        self.assertEqual(items[0].title, "First & article")
        self.assertEqual(items[0].summary, "Summary")
        self.assertEqual(items[0].published_at, "2026-12-27T00:00:00Z")

    def test_parse_atom(self):
        items = collect.parse_feed(ATOM, 50)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].published_at, "2026-12-26T16:00:00Z")
        self.assertEqual(items[0].updated_at, "2026-12-26T17:00:00Z")

    def test_store_item_deduplicates_and_versions_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = collect.connect(Path(tmp) / "articles.sqlite3")
            source = collect.SourceConfig("Example", "https://example.com/feed.xml")
            row = collect.upsert_source(conn, source)
            item = collect.parse_feed(RSS, 50)[0]
            self.assertEqual(
                collect.store_item(conn, row["id"], item, "2026-12-27T00:00:00Z"),
                "new",
            )
            self.assertEqual(
                collect.store_item(conn, row["id"], item, "2026-12-27T01:00:00Z"),
                "duplicate",
            )
            changed = collect.FeedItem(
                guid=item.guid,
                url=item.url,
                title="Updated title",
                summary=item.summary,
                published_at=item.published_at,
                updated_at="2026-12-27T02:00:00Z",
            )
            self.assertEqual(
                collect.store_item(conn, row["id"], changed, "2026-12-27T02:00:00Z"),
                "updated",
            )
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0], 1)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM article_versions").fetchone()[0], 2
            )
            conn.close()

    def test_save_items_rolls_back_without_returning_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = collect.connect(Path(tmp) / "articles.sqlite3")
            source = collect.SourceConfig("Example", "https://example.com/feed.xml")
            row = collect.upsert_source(conn, source)
            conn.commit()
            conn.execute(
                """
                CREATE TRIGGER reject_second_article
                BEFORE INSERT ON articles
                WHEN NEW.title = 'Reject'
                BEGIN
                    SELECT RAISE(ABORT, 'reject');
                END
                """
            )
            items = [
                collect.FeedItem(
                    guid="1",
                    url="https://example.com/1",
                    title="First",
                    summary="",
                    published_at="2026-12-27T00:00:00Z",
                    updated_at="",
                ),
                collect.FeedItem(
                    guid="2",
                    url="https://example.com/2",
                    title="Reject",
                    summary="",
                    published_at="2026-12-27T00:00:00Z",
                    updated_at="",
                ),
            ]
            with self.assertRaises(sqlite3.IntegrityError):
                collect.save_items(
                    conn, row["id"], items, "2026-12-27T00:00:00Z", "", ""
                )
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0], 0)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM article_versions").fetchone()[0], 0
            )
            conn.close()

    def test_load_sources_validates_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sources.json"
            path.write_text(
                json.dumps({"sources": [{"name": "Bad", "feed_url": "file:///tmp/feed"}]}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                collect.load_sources(path)


if __name__ == "__main__":
    unittest.main()
