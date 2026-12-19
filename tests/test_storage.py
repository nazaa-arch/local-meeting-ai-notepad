import unittest

from meeting_notepad.storage import MeetingStore
from meeting_notepad.summarizer import summarize_meeting
from meeting_notepad.transcriber import parse_transcript


class TestMeetingStore(unittest.TestCase):
    def setUp(self) -> None:
        self.store = MeetingStore(":memory:")
        self.store.initialize()

    def tearDown(self) -> None:
        self.store.close()

    def test_create_get_list_delete_and_fts5_search(self) -> None:
        self.assertTrue(self.store.fts5_enabled())
        doc = parse_transcript(
            "WEBVTT\n\n"
            "00:00:01.000 --> 00:00:05.000\n"
            "<v Rina>We decided to adopt SQLite FTS5 for instant offline search.</v>\n\n"
            "00:00:06.000 --> 00:00:11.000\n"
            "<v Adi>ACTION: Adi will benchmark Whisper latency by Friday.</v>\n"
        )
        summary = summarize_meeting(doc, title="Architecture Sync", notes="Check backup strategy")
        meeting_id = self.store.create_meeting(
            title="Architecture Sync",
            document=doc,
            notes="Check backup strategy",
            summary=summary,
        )

        record = self.store.get_meeting(meeting_id)
        self.assertIsNotNone(record)
        assert record is not None
        self.assertEqual(record["title"], "Architecture Sync")
        self.assertEqual(len(record["segments"]), 2)
        self.assertGreaterEqual(len(record["action_items"]), 1)
        self.assertGreaterEqual(len(record["decisions"]), 1)

        meetings = self.store.list_meetings()
        self.assertEqual(len(meetings), 1)
        self.assertTrue(meetings[0]["has_summary"])
        self.assertEqual(meetings[0]["open_action_items"], len(record["action_items"]))

        hits = self.store.search("offline search")
        self.assertGreaterEqual(len(hits), 1)
        self.assertEqual(hits[0]["meeting_id"], meeting_id)

        # Toggle action item status
        first_item_id = record["action_items"][0]["id"]
        updated = self.store.update_action_item_status(first_item_id, "done")
        self.assertIsNotNone(updated)
        assert updated is not None
        self.assertEqual(updated["status"], "done")

        md = self.store.export_markdown(meeting_id)
        self.assertIn("# Architecture Sync", md)
        self.assertIn("## Executive Summary", md)
        self.assertIn("- [x]", md)

        self.assertTrue(self.store.delete_meeting(meeting_id))
        self.assertIsNone(self.store.get_meeting(meeting_id))
        self.assertEqual(self.store.search("offline search"), [])


if __name__ == "__main__":
    unittest.main()
