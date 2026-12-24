"""Tests for flagship features: demo seeder, speaker analytics, live notes PATCH, Web Studio UI, and MCP server."""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from meeting_notepad.cli import main as cli_main
from meeting_notepad.demo import seed_demo_meetings
from meeting_notepad.mcp_server import MeetingMCPServer
from meeting_notepad.server import create_http_server
from meeting_notepad.storage import MeetingStore


class TestFlagshipFeatures(unittest.TestCase):
    def test_demo_seeder_idempotency_and_speaker_analytics(self) -> None:
        with MeetingStore(":memory:") as store:
            created = seed_demo_meetings(store)
            self.assertEqual(len(created), 3)
            # Idempotent second call
            self.assertEqual(seed_demo_meetings(store), [])

            meeting = store.get_meeting(created[0])
            self.assertIsNotNone(meeting)
            assert meeting is not None
            stats = meeting["speaker_stats"]
            self.assertGreaterEqual(len(stats), 3)
            total_pct = sum(s["share_pct"] for s in stats)
            self.assertAlmostEqual(total_pct, 100.0, delta=0.5)

            md = store.export_markdown(created[0])
            self.assertIn("## Speaker Talk-Time Breakdown", md)

            # Live notes update + FTS5 re-index
            updated = store.update_notes(created[0], "UniqueKeywordFlagship2026 private note")
            self.assertIsNotNone(updated)
            hits = store.search("UniqueKeywordFlagship2026")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["meeting_id"], created[0])

    def test_mcp_server_tools_resources_and_stdio(self) -> None:
        with MeetingStore(":memory:") as store:
            created = seed_demo_meetings(store)
            mcp = MeetingMCPServer(store)

            init_resp = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
            assert init_resp is not None
            self.assertEqual(init_resp["result"]["serverInfo"]["name"], "local-meeting-ai-notepad")

            tools_resp = mcp.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            assert tools_resp is not None
            tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
            self.assertEqual(
                tool_names,
                {
                    "list_meetings",
                    "search_meetings",
                    "get_meeting_summary",
                    "list_open_action_items",
                    "generate_daily_digest",
                },
            )

            search_resp = mcp.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "search_meetings", "arguments": {"query": "SQLite"}},
                }
            )
            assert search_resp is not None
            search_data = json.loads(search_resp["result"]["content"][0]["text"])
            self.assertGreaterEqual(len(search_data["results"]), 1)

            res_list = mcp.handle_request({"jsonrpc": "2.0", "id": 4, "method": "resources/list"})
            assert res_list is not None
            uri = res_list["result"]["resources"][0]["uri"]
            res_read = mcp.handle_request(
                {"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": uri}}
            )
            assert res_read is not None
            self.assertIn("## Executive Summary", res_read["result"]["contents"][0]["text"])

            # Stdio roundtrip
            in_buf = io.StringIO(
                json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "list_open_action_items", "arguments": {}}})
                + "\n"
            )
            out_buf = io.StringIO()
            mcp.serve_stdio(stdin=in_buf, stdout=out_buf)
            line_resp = json.loads(out_buf.getvalue().strip())
            self.assertEqual(line_resp["id"], 9)
            action_payload = json.loads(line_resp["result"]["content"][0]["text"])
            self.assertGreaterEqual(len(action_payload["action_items"]), 1)
            self.assertEqual(len(created), 3)

    def test_builtin_studio_html_demo_seed_and_notes_patch(self) -> None:
        with MeetingStore(":memory:") as store:
            server = create_http_server(store, host="127.0.0.1", port=0, quiet=True)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base}/") as resp:
                    html = resp.read().decode("utf-8")
                    self.assertEqual(resp.status, 200)
                    self.assertIn("Meeting AI Notepad", html)
                    self.assertIn('name="color-scheme"', html)

                req = urllib.request.Request(
                    f"{base}/api/demo/seed",
                    data=b"{}",
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req) as resp:
                    seeded = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(seeded["count"], 3)
                    mid = seeded["created_ids"][0]

                patch_req = urllib.request.Request(
                    f"{base}/api/meetings/{mid}",
                    data=json.dumps({"notes": "Updated via PATCH endpoint"}).encode("utf-8"),
                    method="PATCH",
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(patch_req) as resp:
                    updated = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(updated["notes"], "Updated via PATCH endpoint")
            finally:
                server.shutdown()
                server.server_close()

    def test_cli_demo_seed_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "demo.db"
            rc = cli_main(["demo", "--seed-only", "--db", str(db_path)])
            self.assertEqual(rc, 0)
            with MeetingStore(db_path) as store:
                self.assertEqual(len(store.list_meetings()), 3)


if __name__ == "__main__":
    unittest.main()
