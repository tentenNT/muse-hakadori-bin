#!/usr/bin/env python3
"""評価済み候補から有限の版を決定的に構成する第3段階パイプライン。

Gemini評価をそのまま掲載順にはしない。タグ枠、媒体上限、出来事上限、
重複候補と指示文混入の疑いの除外、過去版への掲載履歴を制約として適用する。
生成した版JSONはスペースの registeredition へ渡せる形にする。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import evaluate

DEFAULT_QUOTAS = {
    "AI・開発": 3,
    "MTG": 2,
    "ゲーム・アニメ・東方": 3,
    "科学・社会": 1,
    "その他": 1,
}
DEFAULT_TOTAL = 12
SOURCE_LIMIT = 2
INTERNAL_REFERENCE_RE = re.compile(
    r"(?i)(?:\bID\s*\d+|article[_ ]?id(?![A-Za-z])|_articleId(?![A-Za-z])|記事ID|内部ID)"
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS composed_editions (
            edition_id TEXT PRIMARY KEY,
            content_hash TEXT NOT NULL,
            date TEXT NOT NULL,
            slot TEXT NOT NULL,
            title TEXT NOT NULL,
            published_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS composed_items (
            edition_id TEXT NOT NULL REFERENCES composed_editions(edition_id),
            article_id INTEGER NOT NULL REFERENCES articles(id),
            position INTEGER NOT NULL,
            PRIMARY KEY (edition_id, article_id),
            UNIQUE (edition_id, position)
        );
        """
    )
    conn.commit()
    return conn


def load_candidates(
    conn: sqlite3.Connection,
    since_hours: int,
    excluded_article_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    excluded_article_ids = excluded_article_ids or set()
    since = (
        datetime.now(timezone.utc) - timedelta(hours=since_hours)
    ).isoformat().replace("+00:00", "Z")
    rows = conn.execute(
        """
        WITH ranked_sources AS (
            SELECT
                rel.article_id,
                s.name AS source_name,
                ROW_NUMBER() OVER (
                    PARTITION BY rel.article_id ORDER BY s.id ASC
                ) AS source_rank
            FROM article_sources rel
            JOIN sources s ON s.id = rel.source_id
        ),
        latest_results AS (
            SELECT article_id, MAX(id) AS result_id
            FROM gemini_results
            WHERE prompt_version = ?
            GROUP BY article_id
        )
        SELECT
            a.id AS article_id,
            a.canonical_url,
            a.title,
            a.published_at,
            a.last_observed_at,
            ranked_sources.source_name,
            gr.result_json
        FROM articles a
        JOIN ranked_sources
          ON ranked_sources.article_id = a.id
         AND ranked_sources.source_rank = 1
        JOIN latest_results ON latest_results.article_id = a.id
        JOIN gemini_results gr ON gr.id = latest_results.result_id
        WHERE a.last_observed_at >= ?
          AND NOT EXISTS (
              SELECT 1 FROM composed_items ci WHERE ci.article_id = a.id
          )
        """,
        (evaluate.PROMPT_VERSION, since),
    ).fetchall()

    candidates: list[dict[str, Any]] = []
    for row in rows:
        if int(row["article_id"]) in excluded_article_ids:
            continue
        result = json.loads(row["result_json"])
        if INTERNAL_REFERENCE_RE.search(str(result.get("summary_ja", ""))) or (
            INTERNAL_REFERENCE_RE.search(str(result.get("selection_reason", "")))
        ):
            continue
        if result.get("injection_suspected"):
            continue
        if result.get("duplicate_of_article_id") is not None:
            continue
        if int(result.get("importance", 0)) < 2:
            continue
        candidates.append(
            {
                "article_id": int(row["article_id"]),
                "tag": result["category"],
                "title": row["title"][:300],
                "sourceName": row["source_name"][:120],
                "sourceUrl": row["canonical_url"],
                "publishedAt": row["published_at"] or "",
                "summary": result["summary_ja"][:1000],
                "selectionReason": result["selection_reason"][:1000],
                "importance": int(result["importance"]),
                "novelty": int(result["novelty"]),
                "event_key": result["event_key"],
                "last_observed_at": row["last_observed_at"],
            }
        )
    candidates.sort(
        key=lambda item: (
            item["importance"],
            item["novelty"],
            item["publishedAt"] or item["last_observed_at"],
            item["article_id"],
        ),
        reverse=True,
    )
    return candidates


def select_items(
    candidates: list[dict[str, Any]],
    total: int = DEFAULT_TOTAL,
    quotas: dict[str, int] | None = None,
    source_limit: int = SOURCE_LIMIT,
) -> list[dict[str, Any]]:
    quotas = quotas or DEFAULT_QUOTAS
    selected: list[dict[str, Any]] = []
    selected_ids: set[int] = set()
    source_counts: Counter[str] = Counter()
    event_keys: set[str] = set()
    tag_counts: Counter[str] = Counter()

    def can_add(item: dict[str, Any], respect_quota: bool) -> bool:
        if item["article_id"] in selected_ids:
            return False
        if source_counts[item["sourceName"]] >= source_limit:
            return False
        if item["event_key"] in event_keys:
            return False
        if respect_quota and tag_counts[item["tag"]] >= quotas.get(item["tag"], 0):
            return False
        return True

    def add(item: dict[str, Any]) -> None:
        selected.append(item)
        selected_ids.add(item["article_id"])
        source_counts[item["sourceName"]] += 1
        event_keys.add(item["event_key"])
        tag_counts[item["tag"]] += 1

    for item in candidates:
        if len(selected) >= total:
            break
        if can_add(item, respect_quota=True):
            add(item)

    for item in candidates:
        if len(selected) >= total:
            break
        if can_add(item, respect_quota=False):
            add(item)

    return selected


def canonical_edition_json(edition: dict[str, Any]) -> str:
    canonical = {
        "editionId": edition["editionId"],
        "date": edition["date"],
        "slot": edition["slot"],
        "title": edition["title"],
        "items": [
            {
                "tag": item["tag"],
                "title": item["title"],
                "sourceName": item["sourceName"],
                "sourceUrl": item["sourceUrl"],
                "publishedAt": item["publishedAt"],
                "summary": item["summary"],
                "selectionReason": item["selectionReason"],
            }
            for item in edition["items"]
        ],
    }
    return json.dumps(canonical, ensure_ascii=False, separators=(",", ":"))


def content_hash(edition: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_edition_json(edition).encode("utf-8")).hexdigest()


def compose(
    db_path: Path,
    date: str,
    slot: str,
    total: int = DEFAULT_TOTAL,
    since_hours: int = 72,
    excluded_article_ids: set[int] | None = None,
) -> dict[str, Any]:
    datetime.strptime(date, "%Y-%m-%d")
    if since_hours <= 0:
        raise ValueError("since_hours must be positive")
    conn = connect(db_path)
    candidates = load_candidates(conn, since_hours, excluded_article_ids)
    selected = select_items(candidates, total=total)
    conn.close()

    slot_label = "朝刊" if slot == "morning" else "夕刊"
    year, month, day = (int(part) for part in date.split("-"))
    edition: dict[str, Any] = {
        "editionId": f"{date}-{slot}",
        "date": date,
        "slot": slot,
        "title": f"捗り便 {year}年{month}月{day}日 {slot_label}",
        "items": [
            {
                "tag": item["tag"],
                "title": item["title"],
                "sourceName": item["sourceName"],
                "sourceUrl": item["sourceUrl"],
                "publishedAt": item["publishedAt"],
                "summary": item["summary"],
                "selectionReason": item["selectionReason"],
                "_articleId": item["article_id"],
            }
            for item in selected
        ],
    }
    edition["contentHash"] = content_hash(edition)
    return edition


def public_edition(edition: dict[str, Any]) -> dict[str, Any]:
    return {
        "editionId": edition["editionId"],
        "contentHash": edition["contentHash"],
        "date": edition["date"],
        "slot": edition["slot"],
        "title": edition["title"],
        "items": [
            {key: value for key, value in item.items() if not key.startswith("_")}
            for item in edition["items"]
        ],
    }


def validated_article_ids(edition: dict[str, Any]) -> list[int]:
    article_ids: list[int] = []
    for item in edition["items"]:
        article_id = item.get("_articleId")
        if type(article_id) is not int:
            raise ValueError("edition item _articleId must be an integer")
        article_ids.append(article_id)
    if len(article_ids) != len(set(article_ids)):
        raise ValueError("edition item _articleId values must be unique")
    return article_ids


def mark_published(db_path: Path, edition: dict[str, Any]) -> dict[str, Any]:
    expected_hash = content_hash(edition)
    if edition.get("contentHash") != expected_hash:
        raise ValueError("contentHash does not match edition content")
    article_ids = validated_article_ids(edition)
    conn = connect(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                INSERT INTO composed_editions(
                    edition_id, content_hash, date, slot, title, published_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(edition_id) DO NOTHING
                """,
                (
                    edition["editionId"],
                    edition["contentHash"],
                    edition["date"],
                    edition["slot"],
                    edition["title"],
                    utc_now(),
                ),
            )
            existing = conn.execute(
                "SELECT content_hash FROM composed_editions WHERE edition_id = ?",
                (edition["editionId"],),
            ).fetchone()
            if existing is None or existing["content_hash"] != edition["contentHash"]:
                raise ValueError("edition ID already exists with different content")
            expected_items = list(enumerate(article_ids))
            if cursor.rowcount == 0:
                existing_items = [
                    (row["position"], row["article_id"])
                    for row in conn.execute(
                        """
                        SELECT position, article_id
                        FROM composed_items
                        WHERE edition_id = ?
                        ORDER BY position ASC
                        """,
                        (edition["editionId"],),
                    ).fetchall()
                ]
                if existing_items != expected_items:
                    raise ValueError(
                        "edition ID already exists with different publication history"
                    )
            else:
                for position, article_id in expected_items:
                    conn.execute(
                        """
                        INSERT INTO composed_items(edition_id, article_id, position)
                        VALUES (?, ?, ?)
                        """,
                        (edition["editionId"], article_id, position),
                    )
        return {
            "status": "recorded" if cursor.rowcount else "existing",
            "editionId": edition["editionId"],
            "item_count": len(edition["items"]),
        }
    finally:
        conn.close()


def summary(edition: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": "composed",
        "editionId": edition["editionId"],
        "contentHash": edition["contentHash"],
        "item_count": len(edition["items"]),
        "tag_counts": dict(Counter(item["tag"] for item in edition["items"])),
        "source_counts": dict(
            Counter(item["sourceName"] for item in edition["items"])
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="評価済み候補から版を構成")
    parser.add_argument("--db", required=True, type=Path)
    subparsers = parser.add_subparsers(dest="command", required=True)

    compose_parser = subparsers.add_parser("compose")
    compose_parser.add_argument("--date", required=True)
    compose_parser.add_argument("--slot", choices=["morning", "evening"], required=True)
    compose_parser.add_argument("--total", type=int, default=DEFAULT_TOTAL)
    compose_parser.add_argument("--since-hours", type=int, default=72)
    compose_parser.add_argument(
        "--exclude-article-id", action="append", type=int, default=[]
    )
    compose_parser.add_argument("--output", required=True, type=Path)

    mark_parser = subparsers.add_parser("mark-published")
    mark_parser.add_argument("--edition", required=True, type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == "compose":
            if not 1 <= args.total <= 30:
                parser.error("--total must be between 1 and 30")
            edition = compose(
                args.db,
                date=args.date,
                slot=args.slot,
                total=args.total,
                since_hours=args.since_hours,
                excluded_article_ids=set(args.exclude_article_id),
            )
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(edition, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            result = summary(edition)
        else:
            edition = json.loads(args.edition.read_text(encoding="utf-8"))
            result = mark_published(args.db, edition)
    except Exception as error:
        print(
            json.dumps(
                {"status": "error", "error_category": type(error).__name__},
                ensure_ascii=False,
            )
        )
        return 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
