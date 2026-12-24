"""SQLite + FTS5 local storage for multi-day meetings, transcripts, summaries, and batch ingestion."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from .summarizer import MeetingSummary, summarize_meeting
from .transcriber import (
    TranscriptDocument,
    TranscriptSegment,
    export_transcript,
    format_timestamp,
    load_transcript_file,
)

SUPPORTED_BATCH_EXTENSIONS = frozenset({".vtt", ".srt", ".jsonl", ".ndjson", ".json", ".txt"})
_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_FTS_TOKEN_RE = re.compile(r'"([^"]+)"|(\S+)')
_WORD_CHARS_RE = re.compile(r"[A-Za-z0-9_]+")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _normalize_date(value: str | None, fallback_iso: str | None = None) -> str:
    """Extract a canonical `YYYY-MM-DD` date string from a date or ISO timestamp."""
    if value:
        match = _DATE_RE.search(value.strip())
        if match:
            return match.group(1)
    if fallback_iso:
        match = _DATE_RE.search(fallback_iso.strip())
        if match:
            return match.group(1)
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _normalize_tags(tags: Sequence[str] | None) -> list[str]:
    if not tags:
        return []
    seen: list[str] = []
    for raw in tags:
        cleaned = str(raw).strip().lower()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return seen


def _sanitize_fts_query(query: str) -> str:
    """Convert user search text into a safe FTS5 MATCH expression.

    Supports:
    - Exact quoted phrases: `"checkout latency"`
    - Prefix matching: `optim*` (bare words also default to prefix matching `"word"*`)
    - Boolean `OR` between terms (default operator is `AND`)
    """
    raw = query.strip()
    if not raw:
        return ""

    clauses: list[str] = []
    pending_or = False

    for phrase, token in _FTS_TOKEN_RE.findall(raw):
        if phrase:
            words = _WORD_CHARS_RE.findall(phrase)
            if not words:
                continue
            expr = f'"{" ".join(words)}"'
        else:
            if token == "OR" and clauses:
                pending_or = True
                continue
            if token in {"AND", "NOT"}:
                continue
            has_wildcard = token.endswith("*")
            words = _WORD_CHARS_RE.findall(token)
            if not words:
                continue
            if len(words) == 1:
                expr = f'"{words[0]}"*' if (has_wildcard or True) else f'"{words[0]}"'
            else:
                expr = f'"{" ".join(words)}"'

        if clauses:
            clauses.append("OR" if pending_or else "AND")
        clauses.append(expr)
        pending_or = False

    return " ".join(clauses)


@dataclass(slots=True)
class BatchIngestReport:
    """Summary report returned by batch directory or file ingestion."""

    ingested: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    meeting_ids: list[int] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class MeetingStore:
    """Local SQLite + FTS5 persistence layer for private multi-day meeting & session records."""

    def __init__(self, db_path: str | Path = "meeting_notepad.db") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        if self.db_path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL;")

    def __enter__(self) -> MeetingStore:
        self.initialize()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def fts5_enabled(self) -> bool:
        with self._lock:
            row = self.conn.execute(
                "SELECT 1 FROM pragma_compile_options WHERE compile_options LIKE 'ENABLE_FTS5%'"
            ).fetchone()
            return row is not None

    def initialize(self) -> None:
        """Create schema, run idempotent migrations, and ensure FTS5 index tables exist."""
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meetings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    session_date TEXT NOT NULL DEFAULT '',
                    session_type TEXT NOT NULL DEFAULT 'meeting',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    source_file TEXT,
                    source_hash TEXT,
                    transcript_format TEXT NOT NULL DEFAULT 'text',
                    duration_seconds REAL NOT NULL DEFAULT 0.0,
                    participants_json TEXT NOT NULL DEFAULT '[]',
                    notes TEXT NOT NULL DEFAULT '',
                    summary_json TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS meeting_tags (
                    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                    tag TEXT NOT NULL,
                    PRIMARY KEY (meeting_id, tag)
                );

                CREATE INDEX IF NOT EXISTS idx_meeting_tags_tag
                    ON meeting_tags (tag, meeting_id);

                CREATE TABLE IF NOT EXISTS segments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                    seq INTEGER NOT NULL,
                    start_seconds REAL NOT NULL DEFAULT 0.0,
                    end_seconds REAL NOT NULL DEFAULT 0.0,
                    speaker TEXT NOT NULL DEFAULT 'Unknown',
                    text TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_segments_meeting_seq
                    ON segments (meeting_id, seq);

                CREATE INDEX IF NOT EXISTS idx_segments_meeting_speaker
                    ON segments (meeting_id, speaker);

                CREATE TABLE IF NOT EXISTS action_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                    owner TEXT NOT NULL DEFAULT 'Unassigned',
                    task TEXT NOT NULL,
                    due_date TEXT,
                    status TEXT NOT NULL DEFAULT 'open',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_action_items_meeting
                    ON action_items (meeting_id, status);

                CREATE TABLE IF NOT EXISTS decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                    text TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._migrate_schema()
            self.conn.executescript(
                """
                CREATE INDEX IF NOT EXISTS idx_meetings_date_type
                    ON meetings (session_date, session_type);

                CREATE INDEX IF NOT EXISTS idx_meetings_source_file
                    ON meetings (source_file);
                """
            )
            self._ensure_fts_table()
            self.conn.commit()

    def _migrate_schema(self) -> None:
        """Add new columns safely to pre-0.3.0 databases."""
        cols = {
            row["name"]
            for row in self.conn.execute("PRAGMA table_info(meetings)").fetchall()
        }
        if "session_date" not in cols:
            self.conn.execute("ALTER TABLE meetings ADD COLUMN session_date TEXT NOT NULL DEFAULT ''")
            self.conn.execute(
                "UPDATE meetings SET session_date = substr(created_at, 1, 10) WHERE session_date = ''"
            )
        if "session_type" not in cols:
            self.conn.execute(
                "ALTER TABLE meetings ADD COLUMN session_type TEXT NOT NULL DEFAULT 'meeting'"
            )
        if "tags_json" not in cols:
            self.conn.execute("ALTER TABLE meetings ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'")
        if "source_hash" not in cols:
            self.conn.execute("ALTER TABLE meetings ADD COLUMN source_hash TEXT")

    def _ensure_fts_table(self) -> None:
        """Create or upgrade the FTS5 virtual table to include `start_seconds`."""
        exists = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meeting_search_fts'"
        ).fetchone()
        needs_rebuild = False
        if exists:
            fts_cols = {
                row["name"]
                for row in self.conn.execute("PRAGMA table_info(meeting_search_fts)").fetchall()
            }
            if "start_seconds" not in fts_cols:
                self.conn.execute("DROP TABLE meeting_search_fts")
                needs_rebuild = True

        self.conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS meeting_search_fts USING fts5(
                meeting_id UNINDEXED,
                chunk_type UNINDEXED,
                start_seconds UNINDEXED,
                title,
                speaker,
                body,
                tokenize = 'porter unicode61'
            );
            """
        )
        if needs_rebuild:
            self._rebuild_all_fts_locked()

    def _sync_meeting_tags(self, meeting_id: int, tags: Sequence[str]) -> list[str]:
        normalized = _normalize_tags(tags)
        self.conn.execute("DELETE FROM meeting_tags WHERE meeting_id = ?", (meeting_id,))
        if normalized:
            self.conn.executemany(
                "INSERT OR IGNORE INTO meeting_tags (meeting_id, tag) VALUES (?, ?)",
                [(meeting_id, tag) for tag in normalized],
            )
        return normalized

    def create_meeting(
        self,
        title: str,
        document: TranscriptDocument,
        notes: str = "",
        summary: MeetingSummary | dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        created_at: str | None = None,
        session_date: str | None = None,
        session_type: str = "meeting",
        tags: Sequence[str] | None = None,
        source_hash: str | None = None,
    ) -> int:
        """Persist a new meeting, its segments, tags, optional notes, and optional summary."""
        self.initialize()
        now_iso = created_at or _utc_now_iso()
        resolved_date = _normalize_date(session_date, fallback_iso=now_iso)
        resolved_type = (session_type or "meeting").strip().lower() or "meeting"
        normalized_tags = _normalize_tags(tags)
        clean_title = title.strip() or "Untitled Meeting"

        with self._lock:
            cur = self.conn.execute(
                """
                INSERT INTO meetings (
                    title, created_at, session_date, session_type, tags_json,
                    source_file, source_hash, transcript_format,
                    duration_seconds, participants_json, notes, summary_json, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_title,
                    now_iso,
                    resolved_date,
                    resolved_type,
                    json.dumps(normalized_tags),
                    document.source_path,
                    source_hash,
                    document.format,
                    document.duration_seconds,
                    json.dumps(document.participants),
                    notes,
                    None,
                    json.dumps(metadata or {}),
                ),
            )
            meeting_id = int(cur.lastrowid)
            self._sync_meeting_tags(meeting_id, normalized_tags)

            segment_rows = [
                (
                    meeting_id,
                    seq,
                    seg.start_seconds,
                    seg.end_seconds,
                    seg.speaker or "Unknown",
                    seg.text,
                )
                for seq, seg in enumerate(document.segments)
            ]
            if segment_rows:
                self.conn.executemany(
                    """
                    INSERT INTO segments (meeting_id, seq, start_seconds, end_seconds, speaker, text)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    segment_rows,
                )

            self._rebuild_fts_for_meeting(
                meeting_id=meeting_id,
                title=clean_title,
                segments=document.segments,
                notes=notes,
                summary_dict=None,
            )
            self.conn.commit()

        if summary is not None:
            self.save_summary(meeting_id, summary)
        return meeting_id

    def update_meeting_transcript(
        self,
        meeting_id: int,
        document: TranscriptDocument,
        title: str | None = None,
        notes: str | None = None,
        summary: MeetingSummary | dict[str, Any] | None = None,
        session_date: str | None = None,
        session_type: str | None = None,
        tags: Sequence[str] | None = None,
        source_hash: str | None = None,
    ) -> dict[str, Any] | None:
        """Replace a meeting's segments and incrementally re-index its FTS5 rows."""
        with self._lock:
            row = self.conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
            if row is None:
                return None

            new_title = (title.strip() if title else row["title"]) or "Untitled Meeting"
            new_notes = notes if notes is not None else row["notes"]
            new_date = _normalize_date(session_date, fallback_iso=row["session_date"] or row["created_at"])
            new_type = (session_type or row["session_type"] or "meeting").strip().lower()
            existing_tags = json.loads(row["tags_json"] or "[]")
            new_tags = _normalize_tags(tags) if tags is not None else existing_tags
            new_hash = source_hash if source_hash is not None else row["source_hash"]

            self.conn.execute(
                """
                UPDATE meetings
                SET title = ?, session_date = ?, session_type = ?, tags_json = ?,
                    source_file = ?, source_hash = ?, transcript_format = ?,
                    duration_seconds = ?, participants_json = ?, notes = ?
                WHERE id = ?
                """,
                (
                    new_title,
                    new_date,
                    new_type,
                    json.dumps(new_tags),
                    document.source_path or row["source_file"],
                    new_hash,
                    document.format,
                    document.duration_seconds,
                    json.dumps(document.participants),
                    new_notes,
                    meeting_id,
                ),
            )
            self._sync_meeting_tags(meeting_id, new_tags)

            self.conn.execute("DELETE FROM segments WHERE meeting_id = ?", (meeting_id,))
            segment_rows = [
                (
                    meeting_id,
                    seq,
                    seg.start_seconds,
                    seg.end_seconds,
                    seg.speaker or "Unknown",
                    seg.text,
                )
                for seq, seg in enumerate(document.segments)
            ]
            if segment_rows:
                self.conn.executemany(
                    """
                    INSERT INTO segments (meeting_id, seq, start_seconds, end_seconds, speaker, text)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    segment_rows,
                )

            summary_dict = json.loads(row["summary_json"]) if row["summary_json"] else None
            self._rebuild_fts_for_meeting(
                meeting_id=meeting_id,
                title=new_title,
                segments=document.segments,
                notes=new_notes,
                summary_dict=summary_dict,
            )
            self.conn.commit()

        if summary is not None:
            self.save_summary(meeting_id, summary)
        return self.get_meeting(meeting_id)

    def _rebuild_fts_for_meeting(
        self,
        meeting_id: int,
        title: str,
        segments: list[TranscriptSegment],
        notes: str,
        summary_dict: dict[str, Any] | None,
    ) -> None:
        self.conn.execute("DELETE FROM meeting_search_fts WHERE meeting_id = ?", (meeting_id,))
        fts_rows: list[tuple[int, str, float, str, str, str]] = [
            (meeting_id, "meeting", 0.0, title, "", notes or "")
        ]
        for seg in segments:
            fts_rows.append(
                (meeting_id, "segment", float(seg.start_seconds), title, seg.speaker or "Unknown", seg.text)
            )
        if summary_dict:
            parts = [
                str(summary_dict.get("executive_summary") or ""),
                " ".join(str(x) for x in (summary_dict.get("key_points") or [])),
                " ".join(str(x) for x in (summary_dict.get("decisions") or [])),
            ]
            summary_body = " ".join(part for part in parts if part).strip()
            if summary_body:
                fts_rows.append((meeting_id, "summary", 0.0, title, "Summary", summary_body))

        self.conn.executemany(
            """
            INSERT INTO meeting_search_fts (meeting_id, chunk_type, start_seconds, title, speaker, body)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            fts_rows,
        )

    def _rebuild_all_fts_locked(self) -> dict[str, int]:
        self.conn.execute("DELETE FROM meeting_search_fts")
        meeting_rows = self.conn.execute(
            "SELECT id, title, notes, summary_json FROM meetings ORDER BY id ASC"
        ).fetchall()
        indexed_segments = 0
        for row in meeting_rows:
            mid = int(row["id"])
            seg_rows = self.conn.execute(
                "SELECT start_seconds, end_seconds, speaker, text FROM segments WHERE meeting_id = ? ORDER BY seq ASC",
                (mid,),
            ).fetchall()
            segments = [
                TranscriptSegment(
                    start_seconds=r["start_seconds"],
                    end_seconds=r["end_seconds"],
                    speaker=r["speaker"],
                    text=r["text"],
                )
                for r in seg_rows
            ]
            indexed_segments += len(segments)
            summary_dict = json.loads(row["summary_json"]) if row["summary_json"] else None
            self._rebuild_fts_for_meeting(
                meeting_id=mid,
                title=row["title"],
                segments=segments,
                notes=row["notes"],
                summary_dict=summary_dict,
            )
        return {"meetings_indexed": len(meeting_rows), "segments_indexed": indexed_segments}

    def rebuild_fts_index(self) -> dict[str, int]:
        """Rebuild the entire FTS5 search index from stored meetings and segments."""
        self.initialize()
        with self._lock:
            stats = self._rebuild_all_fts_locked()
            self.conn.commit()
        return stats

    def save_summary(self, meeting_id: int, summary: MeetingSummary | dict[str, Any]) -> dict[str, Any]:
        """Store or replace the structured summary, decisions, and action items for a meeting."""
        summary_obj = (
            summary if isinstance(summary, MeetingSummary) else MeetingSummary.from_dict(summary)
        )
        summary_dict = summary_obj.to_dict()
        now_iso = _utc_now_iso()

        with self._lock:
            row = self.conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
            if row is None:
                raise KeyError(f"Meeting {meeting_id} not found.")

            self.conn.execute(
                "UPDATE meetings SET summary_json = ? WHERE id = ?",
                (json.dumps(summary_dict), meeting_id),
            )
            self.conn.execute("DELETE FROM action_items WHERE meeting_id = ?", (meeting_id,))
            self.conn.execute("DELETE FROM decisions WHERE meeting_id = ?", (meeting_id,))

            for item in summary_obj.action_items:
                self.conn.execute(
                    """
                    INSERT INTO action_items (meeting_id, owner, task, due_date, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (meeting_id, item.owner, item.task, item.due_date, item.status, now_iso),
                )

            for decision in summary_obj.decisions:
                self.conn.execute(
                    "INSERT INTO decisions (meeting_id, text, created_at) VALUES (?, ?, ?)",
                    (meeting_id, decision, now_iso),
                )

            seg_rows = self.conn.execute(
                "SELECT start_seconds, end_seconds, speaker, text FROM segments WHERE meeting_id = ? ORDER BY seq ASC",
                (meeting_id,),
            ).fetchall()
            segments = [
                TranscriptSegment(
                    start_seconds=r["start_seconds"],
                    end_seconds=r["end_seconds"],
                    speaker=r["speaker"],
                    text=r["text"],
                )
                for r in seg_rows
            ]
            self._rebuild_fts_for_meeting(
                meeting_id=meeting_id,
                title=row["title"],
                segments=segments,
                notes=row["notes"],
                summary_dict=summary_dict,
            )
            self.conn.commit()
        return summary_dict

    def get_meeting(self, meeting_id: int) -> dict[str, Any] | None:
        """Fetch a complete meeting record including segments, action items, and decisions."""
        with self._lock:
            row = self.conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
            if row is None:
                return None

            seg_rows = self.conn.execute(
                "SELECT id, seq, start_seconds, end_seconds, speaker, text FROM segments WHERE meeting_id = ? ORDER BY seq ASC",
                (meeting_id,),
            ).fetchall()
            action_rows = self.conn.execute(
                "SELECT id, meeting_id, owner, task, due_date, status, created_at FROM action_items WHERE meeting_id = ? ORDER BY id ASC",
                (meeting_id,),
            ).fetchall()
            decision_rows = self.conn.execute(
                "SELECT id, text, created_at FROM decisions WHERE meeting_id = ? ORDER BY id ASC",
                (meeting_id,),
            ).fetchall()

        summary_data = json.loads(row["summary_json"]) if row["summary_json"] else None
        segments_list = [
            {
                "id": s["id"],
                "seq": s["seq"],
                "start_seconds": s["start_seconds"],
                "end_seconds": s["end_seconds"],
                "timestamp_label": format_timestamp(s["start_seconds"]),
                "speaker": s["speaker"],
                "text": s["text"],
            }
            for s in seg_rows
        ]
        return {
            "id": row["id"],
            "title": row["title"],
            "created_at": row["created_at"],
            "session_date": row["session_date"] or _normalize_date(None, row["created_at"]),
            "session_type": row["session_type"] or "meeting",
            "tags": json.loads(row["tags_json"] or "[]"),
            "source_file": row["source_file"],
            "source_hash": row["source_hash"],
            "transcript_format": row["transcript_format"],
            "duration_seconds": row["duration_seconds"],
            "participants": json.loads(row["participants_json"]),
            "notes": row["notes"],
            "metadata": json.loads(row["metadata_json"]),
            "summary": summary_data,
            "speaker_stats": self._compute_speaker_stats(segments_list),
            "segments": segments_list,
            "action_items": [dict(a) for a in action_rows],
            "decisions": [dict(d) for d in decision_rows],
        }

    @staticmethod
    def _compute_speaker_stats(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Calculate per-speaker talk time, turn count, word count, and share percentage."""
        stats: dict[str, dict[str, Any]] = {}
        for seg in segments:
            speaker = str(seg.get("speaker") or "Unknown")
            start = float(seg.get("start_seconds") or 0.0)
            end = float(seg.get("end_seconds") or 0.0)
            words = len(str(seg.get("text") or "").split())
            dur = max(0.0, end - start)
            if dur <= 0.0:
                dur = round(words / 2.5, 2)
            entry = stats.setdefault(
                speaker,
                {"speaker": speaker, "talk_seconds": 0.0, "turns": 0, "words": 0},
            )
            entry["talk_seconds"] += dur
            entry["turns"] += 1
            entry["words"] += words

        total_seconds = sum(v["talk_seconds"] for v in stats.values()) or 1.0
        ranked = sorted(stats.values(), key=lambda x: (-x["talk_seconds"], x["speaker"]))
        return [
            {
                "speaker": item["speaker"],
                "talk_seconds": round(item["talk_seconds"], 1),
                "share_pct": round((item["talk_seconds"] / total_seconds) * 100.0, 1),
                "turns": item["turns"],
                "words": item["words"],
            }
            for item in ranked
        ]

    def update_notes(self, meeting_id: int, notes: str) -> dict[str, Any] | None:
        """Update manual scratchpad notes for a meeting and refresh the FTS5 index."""
        with self._lock:
            row = self.conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
            if row is None:
                return None
            self.conn.execute("UPDATE meetings SET notes = ? WHERE id = ?", (notes, meeting_id))
            seg_rows = self.conn.execute(
                "SELECT start_seconds, end_seconds, speaker, text FROM segments WHERE meeting_id = ? ORDER BY seq ASC",
                (meeting_id,),
            ).fetchall()
            segments = [
                TranscriptSegment(
                    start_seconds=r["start_seconds"],
                    end_seconds=r["end_seconds"],
                    speaker=r["speaker"],
                    text=r["text"],
                )
                for r in seg_rows
            ]
            summary_dict = json.loads(row["summary_json"]) if row["summary_json"] else None
            self._rebuild_fts_for_meeting(
                meeting_id=meeting_id,
                title=row["title"],
                segments=segments,
                notes=notes,
                summary_dict=summary_dict,
            )
            self.conn.commit()
        return self.get_meeting(meeting_id)

    def get_transcript_document(self, meeting_id: int) -> TranscriptDocument | None:
        """Reconstruct a TranscriptDocument from stored segments."""
        record = self.get_meeting(meeting_id)
        if record is None:
            return None
        segments = [
            TranscriptSegment(
                start_seconds=seg["start_seconds"],
                end_seconds=seg["end_seconds"],
                speaker=seg["speaker"],
                text=seg["text"],
            )
            for seg in record["segments"]
        ]
        return TranscriptDocument(
            format=record["transcript_format"],
            segments=segments,
            source_path=record["source_file"],
        )

    def list_meetings(
        self,
        limit: int = 50,
        offset: int = 0,
        date_from: str | None = None,
        date_to: str | None = None,
        session_type: str | None = None,
        tag: str | None = None,
    ) -> list[dict[str, Any]]:
        """List meetings ordered newest first with optional date, session_type, and tag filters."""
        clauses: list[str] = []
        params: list[Any] = []
        if date_from:
            clauses.append("m.session_date >= ?")
            params.append(_normalize_date(date_from))
        if date_to:
            clauses.append("m.session_date <= ?")
            params.append(_normalize_date(date_to))
        if session_type:
            clauses.append("LOWER(m.session_type) = LOWER(?)")
            params.append(session_type.strip())
        if tag:
            clauses.append(
                "EXISTS (SELECT 1 FROM meeting_tags mt WHERE mt.meeting_id = m.id AND mt.tag = LOWER(?))"
            )
            params.append(tag.strip())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.extend([limit, offset])

        with self._lock:
            rows = self.conn.execute(
                f"""
                SELECT
                    m.id,
                    m.title,
                    m.created_at,
                    m.session_date,
                    m.session_type,
                    m.tags_json,
                    m.source_file,
                    m.transcript_format,
                    m.duration_seconds,
                    m.participants_json,
                    m.summary_json IS NOT NULL AS has_summary,
                    (SELECT COUNT(*) FROM segments s WHERE s.meeting_id = m.id) AS segment_count,
                    (SELECT COUNT(*) FROM action_items a WHERE a.meeting_id = m.id AND a.status = 'open') AS open_action_items
                FROM meetings m
                {where_sql}
                ORDER BY m.session_date DESC, m.id DESC
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()

        return [
            {
                "id": r["id"],
                "title": r["title"],
                "created_at": r["created_at"],
                "session_date": r["session_date"] or _normalize_date(None, r["created_at"]),
                "session_type": r["session_type"] or "meeting",
                "tags": json.loads(r["tags_json"] or "[]"),
                "source_file": r["source_file"],
                "transcript_format": r["transcript_format"],
                "duration_seconds": r["duration_seconds"],
                "participants": json.loads(r["participants_json"]),
                "has_summary": bool(r["has_summary"]),
                "segment_count": r["segment_count"],
                "open_action_items": r["open_action_items"],
            }
            for r in rows
        ]

    def delete_meeting(self, meeting_id: int) -> bool:
        """Delete a meeting and all indexed FTS5/child rows."""
        with self._lock:
            self.conn.execute("DELETE FROM meeting_search_fts WHERE meeting_id = ?", (meeting_id,))
            cur = self.conn.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,))
            self.conn.commit()
            return cur.rowcount > 0

    def add_action_item(
        self,
        meeting_id: int,
        task: str,
        owner: str = "Unassigned",
        due_date: str | None = None,
        status: str = "open",
    ) -> int:
        with self._lock:
            cur = self.conn.execute(
                """
                INSERT INTO action_items (meeting_id, owner, task, due_date, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (meeting_id, owner, task, due_date, status, _utc_now_iso()),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def update_action_item_status(self, item_id: int, status: str) -> dict[str, Any] | None:
        normalized = status.lower().strip()
        if normalized not in {"open", "done"}:
            raise ValueError("Action item status must be 'open' or 'done'.")
        with self._lock:
            cur = self.conn.execute(
                "UPDATE action_items SET status = ? WHERE id = ?",
                (normalized, item_id),
            )
            self.conn.commit()
            if cur.rowcount == 0:
                return None
            row = self.conn.execute("SELECT * FROM action_items WHERE id = ?", (item_id,)).fetchone()
            return dict(row) if row else None

    def list_action_items(
        self,
        meeting_id: int | None = None,
        status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if meeting_id is not None:
            clauses.append("a.meeting_id = ?")
            params.append(meeting_id)
        if status is not None:
            clauses.append("a.status = ?")
            params.append(status)
        if date_from:
            clauses.append("m.session_date >= ?")
            params.append(_normalize_date(date_from))
        if date_to:
            clauses.append("m.session_date <= ?")
            params.append(_normalize_date(date_to))
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._lock:
            rows = self.conn.execute(
                f"""
                SELECT a.*, m.title AS meeting_title, m.session_date
                FROM action_items a
                JOIN meetings m ON m.id = a.meeting_id
                {where_sql}
                ORDER BY a.id DESC
                """,
                params,
            ).fetchall()
        return [dict(r) for r in rows]

    def search_paginated(
        self,
        query: str,
        limit: int = 20,
        offset: int = 0,
        date_from: str | None = None,
        date_to: str | None = None,
        speaker: str | None = None,
        tag: str | None = None,
        session_type: str | None = None,
        chunk_type: str | None = None,
        highlight_start: str = "[",
        highlight_end: str = "]",
    ) -> dict[str, Any]:
        """Multi-day cross-session SQLite FTS5 BM25 search with filters and pagination."""
        t0 = time.perf_counter()
        fts_expr = _sanitize_fts_query(query)
        safe_limit = max(1, min(int(limit), 500))
        safe_offset = max(0, int(offset))

        if not fts_expr:
            return {
                "query": query,
                "fts_query": "",
                "total": 0,
                "limit": safe_limit,
                "offset": safe_offset,
                "has_more": False,
                "query_ms": 0.0,
                "results": [],
            }

        where_clauses = ["meeting_search_fts MATCH ?"]
        filter_params: list[Any] = [fts_expr]

        if date_from:
            where_clauses.append("m.session_date >= ?")
            filter_params.append(_normalize_date(date_from))
        if date_to:
            where_clauses.append("m.session_date <= ?")
            filter_params.append(_normalize_date(date_to))
        if speaker:
            where_clauses.append("LOWER(meeting_search_fts.speaker) = LOWER(?)")
            filter_params.append(speaker.strip())
        if session_type:
            where_clauses.append("LOWER(m.session_type) = LOWER(?)")
            filter_params.append(session_type.strip())
        if chunk_type:
            where_clauses.append("meeting_search_fts.chunk_type = ?")
            filter_params.append(chunk_type.strip().lower())
        if tag:
            where_clauses.append(
                "EXISTS (SELECT 1 FROM meeting_tags mt WHERE mt.meeting_id = m.id AND mt.tag = LOWER(?))"
            )
            filter_params.append(tag.strip())

        where_sql = " AND ".join(where_clauses)

        with self._lock:
            total_row = self.conn.execute(
                f"""
                SELECT COUNT(*) AS total
                FROM meeting_search_fts
                JOIN meetings m ON m.id = meeting_search_fts.meeting_id
                WHERE {where_sql}
                """,
                filter_params,
            ).fetchone()
            total = int(total_row["total"]) if total_row else 0

            rows = self.conn.execute(
                f"""
                SELECT
                    meeting_search_fts.meeting_id,
                    meeting_search_fts.chunk_type,
                    meeting_search_fts.start_seconds,
                    meeting_search_fts.title,
                    meeting_search_fts.speaker,
                    m.session_date,
                    m.session_type,
                    m.tags_json,
                    snippet(meeting_search_fts, 5, ?, ?, '...', 18) AS snippet,
                    bm25(meeting_search_fts, 0.0, 0.0, 0.0, 2.0, 1.0, 1.5) AS rank
                FROM meeting_search_fts
                JOIN meetings m ON m.id = meeting_search_fts.meeting_id
                WHERE {where_sql}
                ORDER BY rank ASC, m.session_date DESC, meeting_search_fts.meeting_id DESC
                LIMIT ? OFFSET ?
                """,
                [highlight_start, highlight_end, *filter_params, safe_limit, safe_offset],
            ).fetchall()

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        results = [
            {
                "meeting_id": int(r["meeting_id"]),
                "chunk_type": r["chunk_type"],
                "start_seconds": float(r["start_seconds"] or 0.0),
                "timestamp_label": format_timestamp(float(r["start_seconds"] or 0.0)),
                "title": r["title"],
                "speaker": r["speaker"],
                "session_date": r["session_date"],
                "session_type": r["session_type"],
                "tags": json.loads(r["tags_json"] or "[]"),
                "snippet": r["snippet"],
                "rank": float(r["rank"]),
            }
            for r in rows
        ]
        return {
            "query": query,
            "fts_query": fts_expr,
            "total": total,
            "limit": safe_limit,
            "offset": safe_offset,
            "has_more": (safe_offset + len(results)) < total,
            "query_ms": elapsed_ms,
            "results": results,
        }

    def search(
        self,
        query: str,
        limit: int = 20,
        offset: int = 0,
        date_from: str | None = None,
        date_to: str | None = None,
        speaker: str | None = None,
        tag: str | None = None,
        session_type: str | None = None,
        chunk_type: str | None = None,
    ) -> list[dict[str, Any]]:
        """Full-text search across meeting titles, notes, summaries, and transcript segments."""
        page = self.search_paginated(
            query=query,
            limit=limit,
            offset=offset,
            date_from=date_from,
            date_to=date_to,
            speaker=speaker,
            tag=tag,
            session_type=session_type,
            chunk_type=chunk_type,
        )
        return page["results"]

    def ingest_files(
        self,
        files: Sequence[str | Path],
        session_type: str = "meeting",
        tags: Sequence[str] | None = None,
        auto_summarize: bool = True,
        force: bool = False,
        default_date: str | None = None,
    ) -> BatchIngestReport:
        """Batch-ingest transcript files with SHA-256 incremental change detection."""
        self.initialize()
        t0 = time.perf_counter()
        report = BatchIngestReport()

        for raw_path in files:
            path = Path(raw_path).resolve()
            if not path.is_file():
                report.failed += 1
                report.errors.append({"file": str(path), "error": "File not found"})
                continue

            try:
                content_bytes = path.read_bytes()
                file_hash = hashlib.sha256(content_bytes).hexdigest()
                source_key = str(path)

                with self._lock:
                    existing = self.conn.execute(
                        "SELECT id, source_hash FROM meetings WHERE source_file = ? ORDER BY id DESC LIMIT 1",
                        (source_key,),
                    ).fetchone()

                if existing and not force and existing["source_hash"] == file_hash:
                    report.skipped += 1
                    report.meeting_ids.append(int(existing["id"]))
                    continue

                doc = load_transcript_file(path)
                inferred_date = _DATE_RE.search(path.stem)
                session_date = (
                    inferred_date.group(1)
                    if inferred_date
                    else _normalize_date(default_date)
                )
                title = re.sub(r"^\d{4}-\d{2}-\d{2}[_\-\s]*", "", path.stem)
                title = (title or path.stem).replace("_", " ").replace("-", " ").strip().title()
                summary = summarize_meeting(doc, title=title, provider="local") if auto_summarize else None

                if existing:
                    mid = int(existing["id"])
                    self.update_meeting_transcript(
                        meeting_id=mid,
                        document=doc,
                        title=title,
                        summary=summary,
                        session_date=session_date,
                        session_type=session_type,
                        tags=tags,
                        source_hash=file_hash,
                    )
                    report.updated += 1
                    report.meeting_ids.append(mid)
                else:
                    mid = self.create_meeting(
                        title=title,
                        document=doc,
                        summary=summary,
                        created_at=f"{session_date}T09:00:00+00:00",
                        session_date=session_date,
                        session_type=session_type,
                        tags=tags,
                        source_hash=file_hash,
                    )
                    report.ingested += 1
                    report.meeting_ids.append(mid)
            except Exception as exc:  # noqa: BLE001
                report.failed += 1
                report.errors.append({"file": str(path), "error": str(exc)})

        report.duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return report

    def ingest_directory(
        self,
        directory: str | Path,
        recursive: bool = False,
        session_type: str = "meeting",
        tags: Sequence[str] | None = None,
        auto_summarize: bool = True,
        force: bool = False,
        default_date: str | None = None,
    ) -> BatchIngestReport:
        """Scan a directory for supported transcript files and batch-ingest them incrementally."""
        root = Path(directory)
        if not root.is_dir():
            raise FileNotFoundError(f"Transcript directory not found: {root}")
        iterator = root.rglob("*") if recursive else root.glob("*")
        candidates = sorted(
            p for p in iterator if p.is_file() and p.suffix.lower() in SUPPORTED_BATCH_EXTENSIONS
        )
        return self.ingest_files(
            candidates,
            session_type=session_type,
            tags=tags,
            auto_summarize=auto_summarize,
            force=force,
            default_date=default_date,
        )

    def export_transcript(self, meeting_id: int, fmt: str = "markdown") -> str:
        """Export a meeting record as `markdown`, `srt`, `vtt`, `jsonl`, `json`, or `text`."""
        resolved = fmt.lower().strip()
        if resolved in {"markdown", "md"}:
            return self.export_markdown(meeting_id)
        doc = self.get_transcript_document(meeting_id)
        if doc is None:
            raise KeyError(f"Meeting {meeting_id} not found.")
        return export_transcript(doc, fmt=resolved)

    def export_markdown(self, meeting_id: int) -> str:
        """Render a meeting record into a clean Markdown document."""
        meeting = self.get_meeting(meeting_id)
        if meeting is None:
            raise KeyError(f"Meeting {meeting_id} not found.")

        lines: list[str] = [f"# {meeting['title']}", ""]
        participants = ", ".join(meeting["participants"]) if meeting["participants"] else "None detected"
        tags_str = ", ".join(meeting["tags"]) if meeting.get("tags") else "None"
        lines.extend(
            [
                f"- **Date:** {meeting['session_date']} ({meeting['created_at']})",
                f"- **Session Type:** {meeting['session_type']}",
                f"- **Tags:** {tags_str}",
                f"- **Duration:** {format_timestamp(meeting['duration_seconds'])}",
                f"- **Participants:** {participants}",
                f"- **Format:** {meeting['transcript_format']}",
                "",
            ]
        )

        summary = meeting.get("summary")
        if summary:
            lines.extend(["## Executive Summary", "", summary.get("executive_summary", ""), ""])
            if summary.get("key_points"):
                lines.append("## Key Points")
                lines.append("")
                for point in summary["key_points"]:
                    lines.append(f"- {point}")
                lines.append("")

        if meeting["decisions"]:
            lines.append("## Decisions")
            lines.append("")
            for dec in meeting["decisions"]:
                lines.append(f"- {dec['text']}")
            lines.append("")

        if meeting["action_items"]:
            lines.append("## Action Items")
            lines.append("")
            for item in meeting["action_items"]:
                mark = "x" if item["status"] == "done" else " "
                due = f" *(due: {item['due_date']})*" if item.get("due_date") else ""
                lines.append(f"- [{mark}] **{item['owner']}**: {item['task']}{due}")
            lines.append("")

        if meeting.get("speaker_stats"):
            lines.extend(["## Speaker Talk-Time Breakdown", ""])
            for sp in meeting["speaker_stats"]:
                lines.append(
                    f"- **{sp['speaker']}**: {sp['share_pct']}% ({format_timestamp(sp['talk_seconds'])}, "
                    f"{sp['turns']} turns, {sp['words']} words)"
                )
            lines.append("")

        if meeting["notes"].strip():
            lines.extend(["## Notes", "", meeting["notes"].strip(), ""])

        lines.extend(["## Transcript", ""])
        for seg in meeting["segments"]:
            speaker = seg["speaker"] if seg["speaker"] != "Unknown" else "Speaker"
            lines.append(f"- **[{seg['timestamp_label']}] {speaker}:** {seg['text']}")
        lines.append("")
        return "\n".join(lines)
