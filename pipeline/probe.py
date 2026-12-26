#!/usr/bin/env python3
"""Stage-0 probe for Muse Hakadori Bin.

The probe verifies three small things without collecting articles:

- a SQLite database in a persistent location survives separate runs;
- edition registration is idempotent by edition ID and content hash;
- Gemini model metadata can be read through a dynamic-credential surrogate
  without exposing the real API key.

It never prints or stores an API key.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

GEMINI_HOST = "generativelanguage.googleapis.com"
GEMINI_CREDENTIAL = "custom.google-gemini"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


class EditionConflict(RuntimeError):
    """Raised when an edition ID is reused with different content."""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=5)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS probe_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS probe_editions (
            edition_id TEXT PRIMARY KEY,
            content_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def record_run(db_path: Path) -> dict:
    conn = connect(db_path)
    try:
        created_at = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO probe_runs (created_at) VALUES (?)", (created_at,)
        )
        conn.commit()
        count = conn.execute("SELECT COUNT(*) FROM probe_runs").fetchone()[0]
        return {"status": "recorded", "run_count": count, "created_at": created_at}
    finally:
        conn.close()


def register_edition(db_path: Path, edition_id: str, content_hash: str) -> dict:
    conn = connect(db_path)
    try:
        created_at = datetime.now(timezone.utc).isoformat()
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute(
            """
            INSERT INTO probe_editions (edition_id, content_hash, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(edition_id) DO NOTHING
            """,
            (edition_id, content_hash, created_at),
        )
        if cursor.rowcount == 1:
            conn.commit()
            return {
                "status": "created",
                "edition_id": edition_id,
                "created_at": created_at,
            }

        row = conn.execute(
            "SELECT content_hash FROM probe_editions WHERE edition_id = ?",
            (edition_id,),
        ).fetchone()
        conn.commit()
        if row is None:
            raise RuntimeError("edition registration did not produce a row")
        if row[0] != content_hash:
            raise EditionConflict(
                f"edition {edition_id!r} already exists with different content"
            )
        return {"status": "existing", "edition_id": edition_id}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError("redirect refused; verify the Gemini endpoint")


def check_gemini(model: str) -> dict:
    sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
    try:
        from dynamic_credentials import add_surrogate_to_request, read_json_response
    except Exception as exc:  # pragma: no cover - environment dependent
        return {
            "status": "unavailable",
            "model": model,
            "error_category": exc.__class__.__name__,
        }

    try:
        request = urllib.request.Request(
            f"https://{GEMINI_HOST}/v1beta/models/{model}", method="GET"
        )
        add_surrogate_to_request(
            request, GEMINI_CREDENTIAL, allowed_hosts=[GEMINI_HOST]
        )
        opener = urllib.request.build_opener(NoRedirect())
        with opener.open(request, timeout=30) as response:
            body = read_json_response(response)
            return {
                "status": "ok" if response.status == 200 else "error",
                "model": model,
                "http_status": response.status,
                "name": body.get("name"),
                "supported_generation_methods": body.get(
                    "supportedGenerationMethods"
                ),
            }
    except urllib.error.HTTPError as exc:
        return {
            "status": "error",
            "model": model,
            "http_status": exc.code,
            "error_category": "http_error",
        }
    except Exception as exc:
        return {
            "status": "error",
            "model": model,
            "error_category": exc.__class__.__name__,
        }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, help="SQLite database path")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("record-run")

    register = subparsers.add_parser("register-edition")
    register.add_argument("--edition-id", required=True)
    register.add_argument("--content-hash", required=True)

    check = subparsers.add_parser("check-gemini")
    check.add_argument(
        "--model",
        default=os.environ.get("HAKADORI_GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
        help="Gemini model name; defaults to HAKADORI_GEMINI_MODEL or the built-in default",
    )

    args = parser.parse_args()

    try:
        if args.command == "check-gemini":
            result = check_gemini(args.model)
        else:
            if args.db is None:
                parser.error("--db is required for this command")
            if args.command == "record-run":
                result = record_run(args.db)
            else:
                result = register_edition(
                    args.db, args.edition_id, args.content_hash
                )
    except EditionConflict as exc:
        print(json.dumps({"status": "conflict", "error_category": "edition_conflict"}))
        return 2

    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("status") in {"recorded", "created", "existing", "ok"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
