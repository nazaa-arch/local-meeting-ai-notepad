"""SQLite + FTS5 local storage for meetings, transcripts, summaries, and action items."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .summarizer import ActionItem, MeetingSummary
from .transcriber import TranscriptDocument, TranscriptSegment, format_timestamp


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sanitize_fts_query(query: str) -> str:
    """Convert arbitrary user search text into a safe FTS5 MATCH expression."""
    tokens = re.findall(r"[A-Za-z0-9_]+", query.strip())
    if not tokens:
        return ""
    return " AND ".join(f'"{token}"*' for token in tokens)


class MeetingStore:
    """Local SQLite + FTS5 persistence layer for private meeting records."""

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
        """Create schema and FTS5 index tables if they do not exist."""
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meetings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    source_file TEXT,
                    transcript_format TEXT NOT NULL DEFAULT 'text',
                    duration_seconds REAL NOT NULL DEFAULT 0.0,
                    participants_json TEXT NOT NULL DEFAULT '[]',
                    notes TEXT NOT NULL DEFAULT '',
                    summary_json TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );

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

                CREATE VIRTUAL TABLE IF NOT EXISTS meeting_search_fts USING fts5(
                    meeting_id UNINDEXED,
                    chunk_type UNINDEXED,
                    title,
                    speaker,
                    body,
                    tokenize = 'porter unicode61'
                );
                """
            )
            self.conn.commit()

    def create_meeting(
        self,
        title: str,
        document: TranscriptDocument,
        notes: str = "",
        summary: MeetingSummary | dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        created_at: str | None = None,
    ) -> int:
        """Persist a new meeting, its segments, optional notes, and optional summary."""
        self.initialize()
        now_iso = created_at or _utc_now_iso()
        clean_title = title.strip() or "Untitled Meeting"

        with self._lock:
            cur = self.conn.execute(
                """
                INSERT INTO meetings (
                    title, created_at, source_file, transcript_format,
                    duration_seconds, participants_json, notes, summary_json, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_title,
                    now_iso,
                    document.source_path,
                    document.format,
                    document.duration_seconds,
                    json.dumps(document.participants),
                    notes,
                    None,
                    json.dumps(metadata or {}),
                ),
            )
            meeting_id = int(cur.lastrowid)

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

    def _rebuild_fts_for_meeting(
        self,
        meeting_id: int,
        title: str,
        segments: list[TranscriptSegment],
        notes: str,
        summary_dict: dict[str, Any] | None,
    ) -> None:
        self.conn.execute("DELETE FROM meeting_search_fts WHERE meeting_id = ?", (meeting_id,))
        fts_rows: list[tuple[int, str, str, str, str]] = [
            (meeting_id, "meeting", title, "", notes or "")
        ]
        for seg in segments:
            fts_rows.append((meeting_id, "segment", title, seg.speaker or "Unknown", seg.text))
        if summary_dict:
            parts = [
                str(summary_dict.get("executive_summary") or ""),
                " ".join(str(x) for x in (summary_dict.get("key_points") or [])),
                " ".join(str(x) for x in (summary_dict.get("decisions") or [])),
            ]
            summary_body = " ".join(part for part in parts if part).strip()
            if summary_body:
                fts_rows.append((meeting_id, "summary", title, "Summary", summary_body))

        self.conn.executemany(
            """
            INSERT INTO meeting_search_fts (meeting_id, chunk_type, title, speaker, body)
            VALUES (?, ?, ?, ?, ?)
            """,
            fts_rows,
        )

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
            "source_file": row["source_file"],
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
                # Fallback estimate (~2.5 words/sec) when transcript lacks explicit end timestamps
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

    def list_meetings(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """List meetings ordered newest first with counts for segments and open action items."""
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT
                    m.id,
                    m.title,
                    m.created_at,
                    m.source_file,
                    m.transcript_format,
                    m.duration_seconds,
                    m.participants_json,
                    m.summary_json IS NOT NULL AS has_summary,
                    (SELECT COUNT(*) FROM segments s WHERE s.meeting_id = m.id) AS segment_count,
                    (SELECT COUNT(*) FROM action_items a WHERE a.meeting_id = m.id AND a.status = 'open') AS open_action_items
                FROM meetings m
                ORDER BY m.id DESC
                LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()

        return [
            {
                "id": r["id"],
                "title": r["title"],
                "created_at": r["created_at"],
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
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if meeting_id is not None:
            clauses.append("a.meeting_id = ?")
            params.append(meeting_id)
        if status is not None:
            clauses.append("a.status = ?")
            params.append(status)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._lock:
            rows = self.conn.execute(
                f"""
                SELECT a.*, m.title AS meeting_title
                FROM action_items a
                JOIN meetings m ON m.id = a.meeting_id
                {where_sql}
                ORDER BY a.id DESC
                """,
                params,
            ).fetchall()
        return [dict(r) for r in rows]

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Full-text search across meeting titles, notes, summaries, and transcript segments."""
        fts_expr = _sanitize_fts_query(query)
        if not fts_expr:
            return []

        with self._lock:
            rows = self.conn.execute(
                """
                SELECT
                    meeting_id,
                    chunk_type,
                    title,
                    speaker,
                    snippet(meeting_search_fts, 4, '[', ']', '...', 18) AS snippet,
                    bm25(meeting_search_fts) AS rank
                FROM meeting_search_fts
                WHERE meeting_search_fts MATCH ?
                ORDER BY rank ASC
                LIMIT ?
                """,
                (fts_expr, limit),
            ).fetchall()

        return [
            {
                "meeting_id": int(r["meeting_id"]),
                "chunk_type": r["chunk_type"],
                "title": r["title"],
                "speaker": r["speaker"],
                "snippet": r["snippet"],
                "rank": float(r["rank"]),
            }
            for r in rows
        ]

    def export_markdown(self, meeting_id: int) -> str:
        """Render a meeting record into a clean Markdown document."""
        meeting = self.get_meeting(meeting_id)
        if meeting is None:
            raise KeyError(f"Meeting {meeting_id} not found.")

        lines: list[str] = [f"# {meeting['title']}", ""]
        participants = ", ".join(meeting["participants"]) if meeting["participants"] else "None detected"
        lines.extend(
            [
                f"- **Created:** {meeting['created_at']}",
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
