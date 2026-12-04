"""Persistent local SQLite draft store for TextTrace.

Stores named drafts and auto-saved workspace text locally so drafts survive
browser reloads and server port changes without leaving the device.
"""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import uuid

from .spans import MAX_CHARS, digest

MAX_TITLE_CHARS = 160
MAX_DRAFTS = 200


def default_db_path() -> Path:
    override = os.environ.get("TEXTTRACE_WORKSPACE_DB", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".texttrace" / "workspace.sqlite"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class WorkspaceStore:
    """Thread-safe local SQLite store for user drafts."""

    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path is not None else default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS drafts (
                    draft_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    text TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    char_count INTEGER NOT NULL,
                    is_autosave INTEGER NOT NULL DEFAULT 0,
                    created_utc TEXT NOT NULL,
                    updated_utc TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def list_drafts(self, *, include_text: bool = False) -> list[dict]:
        cols = (
            "draft_id, title, text, sha256, char_count, is_autosave, created_utc, updated_utc"
            if include_text
            else "draft_id, title, sha256, char_count, is_autosave, created_utc, updated_utc"
        )
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {cols} FROM drafts ORDER BY updated_utc DESC LIMIT ?",
                (MAX_DRAFTS,),
            ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["is_autosave"] = bool(item["is_autosave"])
            out.append(item)
        return out

    def get_draft(self, draft_id: str) -> dict | None:
        if not isinstance(draft_id, str) or not draft_id.strip():
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT draft_id, title, text, sha256, char_count, is_autosave, created_utc, updated_utc "
                "FROM drafts WHERE draft_id = ?",
                (draft_id.strip(),),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["is_autosave"] = bool(item["is_autosave"])
        return item

    def save_draft(
        self,
        *,
        title: str,
        text: str,
        draft_id: str | None = None,
        is_autosave: bool = False,
    ) -> dict:
        if not isinstance(text, str) or "\x00" in text or len(text) > MAX_CHARS:
            raise ValueError(f"Draft text must be valid UTF-8 up to {MAX_CHARS:,} characters.")
        text.encode("utf-8")
        clean_title = (title or "").strip()[:MAX_TITLE_CHARS] or ("Auto-saved draft" if is_autosave else "Untitled draft")
        now = _utc_now()
        sha = digest(text)
        chars = len(text)

        if is_autosave and not draft_id:
            target_id = "autosave"
        else:
            target_id = (draft_id or "").strip() or uuid.uuid4().hex[:12]

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT created_utc FROM drafts WHERE draft_id = ?", (target_id,)
            ).fetchone()
            if existing is None:
                count = conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
                if count >= MAX_DRAFTS:
                    raise ValueError(f"Local workspace limit ({MAX_DRAFTS} drafts) reached. Delete older drafts first.")
                created = now
            else:
                created = existing["created_utc"]

            conn.execute(
                """
                INSERT INTO drafts (draft_id, title, text, sha256, char_count, is_autosave, created_utc, updated_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(draft_id) DO UPDATE SET
                    title = excluded.title,
                    text = excluded.text,
                    sha256 = excluded.sha256,
                    char_count = excluded.char_count,
                    is_autosave = excluded.is_autosave,
                    updated_utc = excluded.updated_utc
                """,
                (target_id, clean_title, text, sha, chars, int(bool(is_autosave)), created, now),
            )
            conn.commit()
        return self.get_draft(target_id)

    def delete_draft(self, draft_id: str) -> bool:
        if not isinstance(draft_id, str) or not draft_id.strip():
            return False
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM drafts WHERE draft_id = ?", (draft_id.strip(),))
            conn.commit()
            return cur.rowcount > 0
