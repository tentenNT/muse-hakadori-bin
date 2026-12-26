#!/usr/bin/env python3
"""RSS/Atomの影の収集。

設定ファイルに書かれたフィードだけを取得し、記事候補をSQLiteへ保存する。
AI編集、版生成、スペース登録は行わない。
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Iterable

USER_AGENT = "Muse-Hakadori-Bin/0.1"
MAX_FEED_BYTES = 2_000_000
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "mc_cid", "mc_eid",
}


@dataclass(frozen=True)
class SourceConfig:
    name: str
    feed_url: str
    tag: str = ""
    enabled: bool = True
    max_items: int = 50


@dataclass(frozen=True)
class FeedItem:
    guid: str
    url: str
    title: str
    summary: str
    published_at: str
    updated_at: str


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def canonical_url(raw: str) -> str:
    parsed = urllib.parse.urlsplit(raw.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    query = [
        (key, value)
        for key, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if key not in TRACKING_PARAMS
    ]
    path = parsed.path or "/"
    return urllib.parse.urlunsplit(
        (parsed.scheme.lower(), parsed.netloc.lower(), path, urllib.parse.urlencode(query), "")
    )


def clean_text(raw: str, limit: int) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def parse_datetime(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def child_text(element: ET.Element, names: Iterable[str]) -> str:
    wanted = set(names)
    for child in element:
        if local_name(child.tag) in wanted:
            return "".join(child.itertext()).strip()
    return ""


def atom_link(element: ET.Element) -> str:
    fallback = ""
    for child in element:
        if local_name(child.tag) != "link":
            continue
        href = child.attrib.get("href", "").strip()
        rel = child.attrib.get("rel", "alternate")
        if href and rel == "alternate":
            return href
        fallback = fallback or href
    return fallback


def parse_feed(data: bytes, max_items: int) -> list[FeedItem]:
    if b"<!ENTITY" in data[:4096].upper():
        raise ValueError("XML entities are not allowed")
    root = ET.fromstring(data)
    entries = [node for node in root.iter() if local_name(node.tag) in {"item", "entry"}]
    items: list[FeedItem] = []
    for entry in entries[:max_items]:
        url = canonical_url(child_text(entry, ["link"]) or atom_link(entry))
        title = clean_text(child_text(entry, ["title"]), 500)
        if not url or not title:
            continue
        items.append(
            FeedItem(
                guid=child_text(entry, ["guid", "id"])[:500],
                url=url,
                title=title,
                summary=clean_text(
                    child_text(entry, ["description", "summary", "content"]), 2000
                ),
                published_at=parse_datetime(
                    child_text(entry, ["pubdate", "published", "date"])
                ),
                updated_at=parse_datetime(child_text(entry, ["updated"])),
            )
        )
    return items


def content_hash(item: FeedItem) -> str:
    payload = json.dumps(
        {
            "url": item.url,
            "title": item.title,
            "summary": item.summary,
            "published_at": item.published_at,
            "updated_at": item.updated_at,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sources (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            feed_url TEXT NOT NULL UNIQUE,
            tag TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            etag TEXT NOT NULL DEFAULT '',
            last_modified TEXT NOT NULL DEFAULT '',
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            last_status TEXT NOT NULL DEFAULT '',
            last_fetched_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY,
            canonical_url TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            published_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '',
            first_observed_at TEXT NOT NULL,
            last_observed_at TEXT NOT NULL,
            content_hash TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS article_sources (
            article_id INTEGER NOT NULL REFERENCES articles(id),
            source_id INTEGER NOT NULL REFERENCES sources(id),
            guid TEXT NOT NULL DEFAULT '',
            first_observed_at TEXT NOT NULL,
            last_observed_at TEXT NOT NULL,
            PRIMARY KEY (article_id, source_id)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS article_sources_guid_unique
            ON article_sources(source_id, guid) WHERE guid <> '';
        CREATE TABLE IF NOT EXISTS article_versions (
            id INTEGER PRIMARY KEY,
            article_id INTEGER NOT NULL REFERENCES articles(id),
            version INTEGER NOT NULL,
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            published_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '',
            observed_at TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            UNIQUE(article_id, version)
        );
        CREATE TABLE IF NOT EXISTS collection_runs (
            id INTEGER PRIMARY KEY,
            started_at TEXT NOT NULL,
            finished_at TEXT NOT NULL DEFAULT '',
            source_count INTEGER NOT NULL DEFAULT 0,
            fetched_count INTEGER NOT NULL DEFAULT 0,
            not_modified_count INTEGER NOT NULL DEFAULT 0,
            failed_count INTEGER NOT NULL DEFAULT 0,
            item_count INTEGER NOT NULL DEFAULT 0,
            new_article_count INTEGER NOT NULL DEFAULT 0,
            updated_article_count INTEGER NOT NULL DEFAULT 0,
            duplicate_count INTEGER NOT NULL DEFAULT 0,
            missing_published_at_count INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    return conn


def load_sources(path: Path) -> list[SourceConfig]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("sources"), list):
        raise ValueError("config must contain a sources array")
    sources: list[SourceConfig] = []
    for raw in data["sources"]:
        if not isinstance(raw, dict):
            raise ValueError("each source must be an object")
        name = str(raw.get("name", "")).strip()
        feed_url = str(raw.get("feed_url", "")).strip()
        parsed = urllib.parse.urlsplit(feed_url)
        if not name or parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("each source needs name and http(s) feed_url")
        max_items = int(raw.get("max_items", 50))
        if not 1 <= max_items <= 200:
            raise ValueError("max_items must be between 1 and 200")
        sources.append(
            SourceConfig(
                name=name,
                feed_url=feed_url,
                tag=str(raw.get("tag", "")).strip(),
                enabled=bool(raw.get("enabled", True)),
                max_items=max_items,
            )
        )
    return sources


def upsert_source(conn: sqlite3.Connection, source: SourceConfig) -> sqlite3.Row:
    conn.execute(
        """
        INSERT INTO sources(name, feed_url, tag, enabled)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(feed_url) DO UPDATE SET
            name = excluded.name,
            tag = excluded.tag,
            enabled = excluded.enabled
        """,
        (source.name, source.feed_url, source.tag, int(source.enabled)),
    )
    row = conn.execute(
        "SELECT * FROM sources WHERE feed_url = ?", (source.feed_url,)
    ).fetchone()
    assert row is not None
    return row


def store_item(
    conn: sqlite3.Connection, source_id: int, item: FeedItem, observed_at: str
) -> str:
    digest = content_hash(item)
    existing = conn.execute(
        "SELECT * FROM articles WHERE canonical_url = ?", (item.url,)
    ).fetchone()
    if existing is None and item.guid:
        existing = conn.execute(
            """
            SELECT a.* FROM articles a
            JOIN article_sources s ON s.article_id = a.id
            WHERE s.source_id = ? AND s.guid = ?
            """,
            (source_id, item.guid),
        ).fetchone()

    if existing is None:
        cursor = conn.execute(
            """
            INSERT INTO articles(
                canonical_url, title, summary, published_at, updated_at,
                first_observed_at, last_observed_at, content_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.url, item.title, item.summary, item.published_at,
                item.updated_at, observed_at, observed_at, digest,
            ),
        )
        article_id = int(cursor.lastrowid)
        conn.execute(
            """
            INSERT INTO article_versions(
                article_id, version, title, summary, published_at, updated_at,
                observed_at, content_hash
            ) VALUES (?, 1, ?, ?, ?, ?, ?, ?)
            """,
            (
                article_id, item.title, item.summary, item.published_at,
                item.updated_at, observed_at, digest,
            ),
        )
        result = "new"
    else:
        article_id = int(existing["id"])
        if existing["content_hash"] == digest and existing["canonical_url"] == item.url:
            conn.execute(
                "UPDATE articles SET last_observed_at = ? WHERE id = ?",
                (observed_at, article_id),
            )
            result = "duplicate"
        else:
            version = conn.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 FROM article_versions WHERE article_id = ?",
                (article_id,),
            ).fetchone()[0]
            conn.execute(
                """
                UPDATE articles SET
                    canonical_url = ?, title = ?, summary = ?, published_at = ?,
                    updated_at = ?, last_observed_at = ?, content_hash = ?
                WHERE id = ?
                """,
                (
                    item.url, item.title, item.summary, item.published_at,
                    item.updated_at, observed_at, digest, article_id,
                ),
            )
            conn.execute(
                """
                INSERT INTO article_versions(
                    article_id, version, title, summary, published_at, updated_at,
                    observed_at, content_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    article_id, version, item.title, item.summary,
                    item.published_at, item.updated_at, observed_at, digest,
                ),
            )
            result = "updated"

    conn.execute(
        """
        INSERT INTO article_sources(
            article_id, source_id, guid, first_observed_at, last_observed_at
        ) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(article_id, source_id) DO UPDATE SET
            guid = CASE WHEN excluded.guid <> '' THEN excluded.guid ELSE guid END,
            last_observed_at = excluded.last_observed_at
        """,
        (article_id, source_id, item.guid, observed_at, observed_at),
    )
    return result


def save_items(
    conn: sqlite3.Connection,
    source_id: int,
    items: list[FeedItem],
    observed_at: str,
    etag: str,
    last_modified: str,
) -> dict[str, int]:
    local = {
        "item_count": 0,
        "new_article_count": 0,
        "updated_article_count": 0,
        "duplicate_count": 0,
        "missing_published_at_count": 0,
    }
    with conn:
        for item in items:
            result = store_item(conn, source_id, item, observed_at)
            local["item_count"] += 1
            local[
                f"{result}_article_count" if result != "duplicate" else "duplicate_count"
            ] += 1
            if not item.published_at:
                local["missing_published_at_count"] += 1
        conn.execute(
            """
            UPDATE sources SET etag = ?, last_modified = ?,
                consecutive_failures = 0, last_status = 'ok',
                last_fetched_at = ?
            WHERE id = ?
            """,
            (etag, last_modified, observed_at, source_id),
        )
    return local


def fetch_feed(source: SourceConfig, row: sqlite3.Row, timeout: float) -> tuple[int, bytes, Any]:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml"}
    if row["etag"]:
        headers["If-None-Match"] = row["etag"]
    if row["last_modified"]:
        headers["If-Modified-Since"] = row["last_modified"]
    request = urllib.request.Request(source.feed_url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read(MAX_FEED_BYTES + 1)
            if len(data) > MAX_FEED_BYTES:
                raise ValueError("feed response too large")
            return int(response.status), data, response.headers
    except urllib.error.HTTPError as error:
        if error.code == 304:
            return 304, b"", error.headers
        raise


def collect(config_path: Path, db_path: Path, timeout: float = 15.0) -> dict[str, Any]:
    sources = [source for source in load_sources(config_path) if source.enabled]
    conn = connect(db_path)
    started_at = utc_now()
    cursor = conn.execute(
        "INSERT INTO collection_runs(started_at, source_count) VALUES (?, ?)",
        (started_at, len(sources)),
    )
    run_id = int(cursor.lastrowid)
    conn.commit()

    totals = {
        "run_id": run_id,
        "source_count": len(sources),
        "fetched_count": 0,
        "not_modified_count": 0,
        "failed_count": 0,
        "item_count": 0,
        "new_article_count": 0,
        "updated_article_count": 0,
        "duplicate_count": 0,
        "missing_published_at_count": 0,
        "failures": [],
    }

    for source in sources:
        observed_at = utc_now()
        row = upsert_source(conn, source)
        conn.commit()
        try:
            status, data, headers = fetch_feed(source, row, timeout)
            if status == 304:
                totals["not_modified_count"] += 1
                conn.execute(
                    """
                    UPDATE sources SET consecutive_failures = 0,
                        last_status = 'not_modified', last_fetched_at = ?
                    WHERE id = ?
                    """,
                    (observed_at, row["id"]),
                )
                conn.commit()
                continue
            items = parse_feed(data, source.max_items)
            local = save_items(
                conn,
                int(row["id"]),
                items,
                observed_at,
                headers.get("ETag", "") if headers else "",
                headers.get("Last-Modified", "") if headers else "",
            )
            for key, value in local.items():
                totals[key] += value
            totals["fetched_count"] += 1
        except Exception as error:  # 媒体単位で止め、全体は続ける
            conn.rollback()
            totals["failed_count"] += 1
            category = type(error).__name__
            if isinstance(error, urllib.error.HTTPError):
                category = f"HTTP{error.code}"
            totals["failures"].append({"source": source.name, "error_category": category})
            conn.execute(
                """
                UPDATE sources SET consecutive_failures = consecutive_failures + 1,
                    last_status = ?, last_fetched_at = ?
                WHERE id = ?
                """,
                (category, observed_at, row["id"]),
            )
            conn.commit()

    finished_at = utc_now()
    conn.execute(
        """
        UPDATE collection_runs SET
            finished_at = ?, fetched_count = ?, not_modified_count = ?,
            failed_count = ?, item_count = ?, new_article_count = ?,
            updated_article_count = ?, duplicate_count = ?,
            missing_published_at_count = ?
        WHERE id = ?
        """,
        (
            finished_at, totals["fetched_count"], totals["not_modified_count"],
            totals["failed_count"], totals["item_count"],
            totals["new_article_count"], totals["updated_article_count"],
            totals["duplicate_count"], totals["missing_published_at_count"], run_id,
        ),
    )
    conn.commit()
    conn.close()
    return totals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RSS/Atomの影の収集")
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args(argv)
    try:
        result = collect(args.config, args.db, args.timeout)
    except Exception as error:
        print(json.dumps({"status": "error", "error_category": type(error).__name__}, ensure_ascii=False))
        return 1
    print(json.dumps({"status": "ok", **result}, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
