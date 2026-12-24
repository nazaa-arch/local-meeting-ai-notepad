"""Expert-level tests: multi-day FTS5 search, scale latency, JSONL/SRT/VTT batch ingest, and daily digests."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

from meeting_notepad.cli import main as cli_main
from meeting_notepad.digest import generate_daily_digest, render_digest_markdown
from meeting_notepad.mcp_server import MeetingMCPServer
from meeting_notepad.server import create_http_server
from meeting_notepad.storage import MeetingStore, _sanitize_fts_query
from meeting_notepad.summarizer import summarize_meeting
from meeting_notepad.transcriber import (
    TranscriptDocument,
    TranscriptSegment,
    export_transcript,
    load_transcript_file,
    parse_transcript,
)


class TestMultiDayFTS5SearchAndScale(unittest.TestCase):
    def setUp(self) -> None:
        self.store = MeetingStore(":memory:")
        self.store.initialize()

    def tearDown(self) -> None:
        self.store.close()

    def test_sanitize_fts_query_phrases_prefixes_and_or(self) -> None:
        self.assertEqual(_sanitize_fts_query('"checkout latency"'), '"checkout latency"')
        self.assertEqual(_sanitize_fts_query("optim*"), '"optim"*')
        self.assertEqual(_sanitize_fts_query("alpha OR beta"), '"alpha"* OR "beta"*')
        self.assertEqual(_sanitize_fts_query("sqlite fts5"), '"sqlite"* AND "fts5"*')
        # Malformed punctuation must never break FTS5 syntax
        safe = _sanitize_fts_query('!!! "unclosed (query) [test] -- *')
        self.assertTrue(len(safe) > 0)

    def test_multi_day_filtered_search_and_pagination(self) -> None:
        sessions = [
            (
                "Day 1 Architecture",
                "2026-12-18",
                "meeting",
                ["backend", "sqlite"],
                "WEBVTT\n\n00:00:05.000 --> 00:00:12.000\n<v Alice>We must reduce checkout latency using WAL mode.</v>\n"
                "\n00:00:15.000 --> 00:00:22.000\n<v Bob>Optimizing query plans will help scaling.</v>\n",
            ),
            (
                "Day 2 Live Q&A",
                "2026-12-19",
                "live-session",
                ["growth", "live"],
                "WEBVTT\n\n00:01:00.000 --> 00:01:10.000\n<v Host>Checkout latency is now under 5ms! Sign up for a free trial.</v>\n"
                "\n00:01:12.000 --> 00:01:20.000\n<v Alice>We also added prefix optimization for multi-day search.</v>\n",
            ),
            (
                "Day 3 Sprint Review",
                "2026-12-20",
                "standup",
                ["backend", "release"],
                "WEBVTT\n\n00:00:02.000 --> 00:00:09.000\n<v Carol>Checkout latency regression test passed across 10 days.</v>\n",
            ),
        ]

        for title, s_date, s_type, tags, content in sessions:
            doc = parse_transcript(content)
            self.store.create_meeting(
                title=title,
                document=doc,
                session_date=s_date,
                session_type=s_type,
                tags=tags,
                created_at=f"{s_date}T10:00:00+00:00",
            )

        # Exact phrase across all days
        all_phrase = self.store.search_paginated('"checkout latency"', chunk_type="segment")
        self.assertEqual(all_phrase["total"], 3)
        self.assertFalse(all_phrase["has_more"])
        self.assertIn("[", all_phrase["results"][0]["snippet"])

        # Date range filter
        mid_range = self.store.search_paginated(
            '"checkout latency"',
            date_from="2026-12-19",
            date_to="2026-12-20",
            chunk_type="segment",
        )
        self.assertEqual(mid_range["total"], 2)
        self.assertTrue(all("2026-12-19" <= r["session_date"] <= "2026-12-20" for r in mid_range["results"]))

        # Speaker filter (case-insensitive)
        alice_hits = self.store.search_paginated("optim*", speaker="alice", chunk_type="segment")
        self.assertEqual(alice_hits["total"], 1)
        self.assertEqual(alice_hits["results"][0]["speaker"], "Alice")

        # Tag filter
        backend_hits = self.store.search_paginated('"checkout latency"', tag="backend", chunk_type="segment")
        self.assertEqual(backend_hits["total"], 2)

        # Session type filter
        live_hits = self.store.search_paginated('"checkout latency"', session_type="live-session", chunk_type="segment")
        self.assertEqual(live_hits["total"], 1)
        self.assertEqual(live_hits["results"][0]["session_type"], "live-session")
        self.assertEqual(live_hits["results"][0]["timestamp_label"], "00:01:00")

        # Pagination: limit=1, offset=0 then offset=1
        page1 = self.store.search_paginated('"checkout latency"', limit=1, offset=0, chunk_type="segment")
        page2 = self.store.search_paginated('"checkout latency"', limit=1, offset=1, chunk_type="segment")
        self.assertEqual(page1["total"], 3)
        self.assertTrue(page1["has_more"])
        self.assertEqual(len(page1["results"]), 1)
        self.assertEqual(len(page2["results"]), 1)
        self.assertNotEqual(page1["results"][0]["meeting_id"], page2["results"][0]["meeting_id"])

    def test_high_volume_multi_day_fts5_scale_and_latency(self) -> None:
        """Ingest 1,200 transcript lines across 10 days and verify fast indexed FTS5 queries."""
        speakers = ["Host", "Maya", "Leo", "Rina"]
        for day_idx in range(1, 11):
            s_date = f"2026-12-{day_idx:02d}"
            segments: list[TranscriptSegment] = []
            for seg_idx in range(120):
                speaker = speakers[seg_idx % len(speakers)]
                extra = " special_needle_conversion_spike" if (seg_idx == 60 and day_idx in {3, 7, 9}) else ""
                segments.append(
                    TranscriptSegment(
                        start_seconds=float(seg_idx * 5),
                        end_seconds=float(seg_idx * 5 + 4),
                        speaker=speaker,
                        text=f"Line {seg_idx} discussing quarterly retention workflow and onboarding metrics.{extra}",
                    )
                )
            doc = TranscriptDocument(format="jsonl", segments=segments)
            self.store.create_meeting(
                title=f"Daily Session {day_idx}",
                document=doc,
                session_date=s_date,
                session_type="live-session" if day_idx % 2 == 0 else "meeting",
                tags=["ops", f"week-{(day_idx - 1) // 5 + 1}"],
                created_at=f"{s_date}T09:00:00+00:00",
            )

        t0 = time.perf_counter()
        page = self.store.search_paginated(
            "special_needle_conversion_spike",
            date_from="2026-12-02",
            date_to="2026-12-08",
            chunk_type="segment",
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(page["total"], 2)  # Days 3 and 7 only
        self.assertLess(elapsed_ms, 250.0)

        # Broad query across 1,200 segments with pagination
        broad = self.store.search_paginated("retention onboarding", limit=25, offset=50, chunk_type="segment")
        self.assertEqual(broad["total"], 1200)
        self.assertEqual(len(broad["results"]), 25)
        self.assertTrue(broad["has_more"])
        self.assertLess(broad["query_ms"], 250.0)

    def test_schema_migration_from_v02_database(self) -> None:
        """Ensure pre-0.3.0 SQLite databases migrate cleanly without data loss."""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE meetings (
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
                CREATE TABLE segments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    meeting_id INTEGER NOT NULL,
                    seq INTEGER NOT NULL,
                    start_seconds REAL NOT NULL DEFAULT 0.0,
                    end_seconds REAL NOT NULL DEFAULT 0.0,
                    speaker TEXT NOT NULL DEFAULT 'Unknown',
                    text TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE meeting_search_fts USING fts5(
                    meeting_id UNINDEXED,
                    chunk_type UNINDEXED,
                    title,
                    speaker,
                    body,
                    tokenize = 'porter unicode61'
                );
                INSERT INTO meetings (id, title, created_at) VALUES (1, 'Legacy Sync', '2026-12-10T08:00:00+00:00');
                INSERT INTO segments (meeting_id, seq, start_seconds, end_seconds, speaker, text)
                VALUES (1, 0, 10.0, 15.0, 'Rina', 'Legacy migration verification transcript.');
                """
            )
            conn.commit()
            conn.close()

            with MeetingStore(db_path) as store:
                meeting = store.get_meeting(1)
                self.assertIsNotNone(meeting)
                assert meeting is not None
                self.assertEqual(meeting["session_date"], "2026-12-10")
                hits = store.search("migration verification")
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0]["start_seconds"], 10.0)


class TestBatchIngestionAndFormats(unittest.TestCase):
    def test_jsonl_parsing_and_multiformat_export_roundtrip(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        jsonl_doc = load_transcript_file(repo_root / "examples" / "sample_live_session.jsonl")
        self.assertEqual(jsonl_doc.format, "jsonl")
        self.assertEqual(len(jsonl_doc.segments), 5)
        self.assertIn("Host", jsonl_doc.participants)

        for fmt in ("srt", "vtt", "jsonl", "json", "text"):
            exported = export_transcript(jsonl_doc, fmt=fmt)
            reparsed = parse_transcript(exported, fmt=fmt)
            self.assertEqual(len(reparsed.segments), len(jsonl_doc.segments))
            self.assertIn("free trial", reparsed.segments[0].text.lower())

    def test_batch_directory_ingestion_incremental_and_reindex(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            transcripts_dir = root / "transcripts"
            transcripts_dir.mkdir()

            f1 = transcripts_dir / "2026-12-20_morning_sync.srt"
            f1.write_text(
                "1\n00:00:01,000 --> 00:00:04,000\nAlice: Initial morning sync on caching.\n",
                encoding="utf-8",
            )
            f2 = transcripts_dir / "2026-12-21_live_qna.jsonl"
            f2.write_text(
                '{"start": 0, "end": 5, "speaker": "Host", "text": "Welcome! Sign up for our free trial."}\n'
                '{"start": 6, "end": 12, "speaker": "Guest", "text": "Any pricing concern for startups?"}\n',
                encoding="utf-8",
            )

            with MeetingStore(root / "batch.db") as store:
                # 1st run: ingests both
                r1 = store.ingest_directory(transcripts_dir, session_type="live-session", tags=["q4", "batch"])
                self.assertEqual(r1.ingested, 2)
                self.assertEqual(r1.updated, 0)
                self.assertEqual(r1.skipped, 0)
                self.assertEqual(r1.failed, 0)

                # Verify inferred dates from filenames
                meetings = store.list_meetings()
                dates = {m["session_date"] for m in meetings}
                self.assertEqual(dates, {"2026-12-20", "2026-12-21"})

                # 2nd run: unchanged files are skipped
                r2 = store.ingest_directory(transcripts_dir, session_type="live-session", tags=["q4", "batch"])
                self.assertEqual(r2.ingested, 0)
                self.assertEqual(r2.updated, 0)
                self.assertEqual(r2.skipped, 2)

                # Modify 1 file -> incremental update & re-index
                f1.write_text(
                    "1\n00:00:01,000 --> 00:00:04,000\nAlice: Updated transcript mentioning RedisClusterToken.\n",
                    encoding="utf-8",
                )
                r3 = store.ingest_directory(transcripts_dir, session_type="live-session", tags=["q4", "batch"])
                self.assertEqual(r3.ingested, 0)
                self.assertEqual(r3.updated, 1)
                self.assertEqual(r3.skipped, 1)

                hits = store.search("RedisClusterToken", chunk_type="segment")
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0]["chunk_type"], "segment")

                # Full reindex
                stats = store.rebuild_fts_index()
                self.assertEqual(stats["meetings_indexed"], 2)
                self.assertEqual(stats["segments_indexed"], 3)


class TestDailyDigestAndInterfaces(unittest.TestCase):
    def _seed_multi_day_sessions(self, store: MeetingStore) -> None:
        s1_doc = parse_transcript(
            '{"start": 0, "end": 10, "speaker": "Host", "text": "Check the link and sign up for our free trial today!"}\n'
            '{"start": 10, "end": 20, "speaker": "Viewer", "text": "I have a pricing concern, it feels too expensive for our budget."}\n'
            '{"start": 20, "end": 30, "speaker": "Host", "text": "We decided to offer a startup discount. ACTION: Host will send proposal to Viewer by Friday."}\n',
            fmt="jsonl",
        )
        store.create_meeting(
            title="Morning Live Demo",
            document=s1_doc,
            summary=summarize_meeting(s1_doc, title="Morning Live Demo"),
            session_date="2026-12-20",
            session_type="live-session",
            tags=["sales", "live"],
            created_at="2026-12-20T09:00:00+00:00",
        )

        s2_doc = parse_transcript(
            "1\n00:00:00,000 --> 00:00:15,000\n"
            "Maya: We have a latency blocker on checkout. Book a demo after we fix it.\n\n"
            "2\n00:00:15,000 --> 00:00:30,000\n"
            "Host: ACTION: Maya will optimize checkout latency by Monday.\n",
            fmt="srt",
        )
        store.create_meeting(
            title="Afternoon Sync",
            document=s2_doc,
            summary=summarize_meeting(s2_doc, title="Afternoon Sync"),
            session_date="2026-12-20",
            session_type="meeting",
            tags=["engineering"],
            created_at="2026-12-20T15:00:00+00:00",
        )

        s3_doc = parse_transcript(
            "[00:00:05] Leo: Next day retrospective went smoothly.\n",
            fmt="text",
        )
        store.create_meeting(
            title="Next Day Retro",
            document=s3_doc,
            summary=summarize_meeting(s3_doc, title="Next Day Retro"),
            session_date="2026-12-21",
            session_type="meeting",
            tags=["engineering"],
            created_at="2026-12-21T10:00:00+00:00",
        )

    def test_daily_and_multiday_digest_accuracy(self) -> None:
        with MeetingStore(":memory:") as store:
            self._seed_multi_day_sessions(store)

            # Single-day digest
            digest = generate_daily_digest(store, date="2026-12-20", track_keywords=["checkout", "startup"])
            self.assertEqual(digest.session_count, 2)
            self.assertEqual(digest.total_segments, 5)
            self.assertGreaterEqual(len(digest.decisions), 1)
            self.assertGreaterEqual(len(digest.action_items), 2)
            self.assertGreaterEqual(digest.cta_signals["total_hits"], 4)  # check the link, sign up, free trial, send proposal, book a demo
            self.assertGreaterEqual(digest.objection_signals["total_hits"], 4)  # pricing, concern, too expensive, budget, latency, blocker
            self.assertEqual(digest.tracked_keywords["total_hits"], 3)  # checkout (2) + startup (1)
            self.assertEqual(digest.speaker_stats[0]["speaker"], "Host")
            self.assertEqual(digest.speaker_stats[0]["sessions_attended"], 2)

            md = render_digest_markdown(digest)
            self.assertIn("# Daily Performance & Action-Item Digest (2026-12-20)", md)
            self.assertIn("## Speaker Talk-Time & Turn Stats", md)
            self.assertIn("## Recurring Keywords, CTA & Objection Signals", md)

            # Multi-day digest
            multi = generate_daily_digest(store, date_from="2026-12-20", date_to="2026-12-21")
            self.assertEqual(multi.session_count, 3)
            self.assertEqual(len(multi.daily_breakdown), 2)
            multi_md = render_digest_markdown(multi)
            self.assertIn("## Multi-Day Breakdown", multi_md)

    def test_cli_http_and_mcp_expert_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "expert.db"
            repo_root = Path(__file__).resolve().parent.parent

            # CLI: ingest-batch on examples/
            rc = cli_main(
                [
                    "ingest-batch",
                    str(repo_root / "examples"),
                    "--session-type",
                    "live-session",
                    "--tags",
                    "demo,public",
                    "--db",
                    str(db_path),
                ]
            )
            self.assertEqual(rc, 0)

            # CLI: digest to markdown file
            digest_out = root / "digest.md"
            rc = cli_main(["digest", "--format", "markdown", "-o", str(digest_out), "--db", str(db_path)])
            self.assertEqual(rc, 0)
            self.assertIn("# Daily Performance & Action-Item Digest", digest_out.read_text(encoding="utf-8"))

            # CLI: export as srt
            srt_out = root / "meeting1.srt"
            rc = cli_main(["export", "1", "--format", "srt", "-o", str(srt_out), "--db", str(db_path)])
            self.assertEqual(rc, 0)
            self.assertIn("-->", srt_out.read_text(encoding="utf-8"))

            # CLI: reindex
            rc = cli_main(["reindex", "--db", str(db_path)])
            self.assertEqual(rc, 0)

            # HTTP API + MCP verification
            with MeetingStore(db_path) as store:
                # MCP generate_daily_digest + filtered search
                mcp = MeetingMCPServer(store)
                digest_resp = mcp.handle_request(
                    {
                        "jsonrpc": "2.0",
                        "id": 10,
                        "method": "tools/call",
                        "params": {"name": "generate_daily_digest", "arguments": {"format": "markdown"}},
                    }
                )
                assert digest_resp is not None
                self.assertIn("# Daily Performance & Action-Item Digest", digest_resp["result"]["content"][0]["text"])

                # HTTP server
                server = create_http_server(store, host="127.0.0.1", port=0, quiet=True)
                port = server.server_address[1]
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                base = f"http://127.0.0.1:{port}"
                try:
                    qs = urllib.parse.urlencode({"q": "free trial", "tag": "public", "limit": 5})
                    with urllib.request.urlopen(f"{base}/api/search?{qs}") as resp:
                        search_data = json.loads(resp.read().decode("utf-8"))
                        self.assertGreaterEqual(search_data["total"], 1)
                        self.assertIn("query_ms", search_data)

                    with urllib.request.urlopen(f"{base}/api/digest?format=json") as resp:
                        digest_json = json.loads(resp.read().decode("utf-8"))
                        self.assertGreaterEqual(digest_json["session_count"], 2)

                    with urllib.request.urlopen(f"{base}/api/meetings/1/export?format=jsonl&raw=1") as resp:
                        jsonl_text = resp.read().decode("utf-8")
                        self.assertTrue(jsonl_text.strip().startswith("{"))

                    req = urllib.request.Request(f"{base}/api/reindex", data=b"{}", method="POST")
                    with urllib.request.urlopen(req) as resp:
                        reindex_data = json.loads(resp.read().decode("utf-8"))
                        self.assertGreaterEqual(reindex_data["meetings_indexed"], 2)
                finally:
                    server.shutdown()
                    server.server_close()


if __name__ == "__main__":
    unittest.main()
