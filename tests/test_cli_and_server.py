import contextlib
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from meeting_notepad.cli import main as cli_main
from meeting_notepad.server import create_http_server
from meeting_notepad.storage import MeetingStore


class TestCLIAndServer(unittest.TestCase):
    def test_cli_end_to_end(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        sample_vtt = repo_root / "examples" / "sample_meeting.vtt"

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            db_path = tmp / "test.db"
            export_path = tmp / "meeting.md"

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(cli_main(["init", "--db", str(db_path)]), 0)
            self.assertIn("Initialized database", buf.getvalue())

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(
                    cli_main(
                        [
                            "ingest",
                            str(sample_vtt),
                            "--title",
                            "Sample Sync",
                            "--summarize",
                            "--db",
                            str(db_path),
                        ]
                    ),
                    0,
                )
            self.assertIn("Ingested meeting #1", buf.getvalue())

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(cli_main(["list", "--json", "--db", str(db_path)]), 0)
            listed = json.loads(buf.getvalue())
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["title"], "Sample Sync")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(
                    cli_main(["search", "SQLite", "--json", "--db", str(db_path)]),
                    0,
                )
            hits = json.loads(buf.getvalue())
            self.assertGreaterEqual(len(hits), 1)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(
                    cli_main(["summarize", "1", "--provider", "local", "--db", str(db_path)]),
                    0,
                )
            self.assertIn("Summary for Meeting #1", buf.getvalue())

            self.assertEqual(
                cli_main(["export-md", "1", "-o", str(export_path), "--db", str(db_path)]),
                0,
            )
            self.assertIn("# Sample Sync", export_path.read_text(encoding="utf-8"))

    def test_stdlib_http_server_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "api.db"
            store = MeetingStore(db_path)
            server = create_http_server(store, host="127.0.0.1", port=0, quiet=True)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            try:
                base = f"http://127.0.0.1:{port}"

                # Health
                with urllib.request.urlopen(f"{base}/health") as resp:
                    health = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(health["status"], "ok")
                self.assertTrue(health["fts5"])

                # Create meeting
                create_req = urllib.request.Request(
                    f"{base}/api/meetings",
                    data=json.dumps(
                        {
                            "title": "API Test Meeting",
                            "content": "WEBVTT\n\n00:00:01.000 --> 00:00:05.000\n<v Naza>Decided to test the HTTP server locally.</v>\n\n00:00:06.000 --> 00:00:10.000\n<v Sara>ACTION: Sara will review API endpoints tomorrow.</v>",
                            "auto_summarize": True,
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(create_req) as resp:
                    self.assertEqual(resp.status, 201)
                    created = json.loads(resp.read().decode("utf-8"))
                meeting_id = created["id"]
                self.assertEqual(created["title"], "API Test Meeting")
                self.assertEqual(len(created["action_items"]), 1)

                # Search
                with urllib.request.urlopen(f"{base}/api/search?q=HTTP") as resp:
                    search_data = json.loads(resp.read().decode("utf-8"))
                self.assertGreaterEqual(len(search_data["results"]), 1)

                # PATCH action item status
                action_id = created["action_items"][0]["id"]
                patch_req = urllib.request.Request(
                    f"{base}/api/action-items/{action_id}",
                    data=json.dumps({"status": "done"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="PATCH",
                )
                with urllib.request.urlopen(patch_req) as resp:
                    patched = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(patched["status"], "done")

                # Export markdown
                with urllib.request.urlopen(f"{base}/api/meetings/{meeting_id}/export") as resp:
                    exported = json.loads(resp.read().decode("utf-8"))
                self.assertIn("# API Test Meeting", exported["markdown"])

                # 404 on unknown meeting
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"{base}/api/meetings/9999")
                self.assertEqual(ctx.exception.code, 404)
                ctx.exception.close()
            finally:
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
