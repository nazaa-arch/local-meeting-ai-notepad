import io
import json
import unittest

from meeting_notepad.summarizer import BYOKSummarizerClient, summarize_meeting
from meeting_notepad.transcriber import parse_transcript


class _FakeHTTPResponse:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class TestSummarizer(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = parse_transcript(
            "WEBVTT\n\n"
            "00:00:02.000 --> 00:00:08.000\n"
            "<v Rina>We agreed to prioritize local transcription privacy for the Q3 desktop build.</v>\n\n"
            "00:00:09.000 --> 00:00:15.000\n"
            "<v Adi>ACTION: Adi will benchmark quantized models by Friday.</v>\n\n"
            "00:00:16.000 --> 00:00:22.000\n"
            "<v Maya>We decided to ship Markdown export for Obsidian users.</v>\n"
        )

    def test_local_extractive_summarizer(self) -> None:
        summary = summarize_meeting(self.doc, title="Q3 Sync", provider="local")
        self.assertEqual(summary.provider, "local")
        self.assertTrue(len(summary.executive_summary) > 10)
        self.assertGreaterEqual(len(summary.decisions), 2)
        self.assertEqual(len(summary.action_items), 1)
        self.assertEqual(summary.action_items[0].owner, "Adi")
        self.assertEqual(summary.action_items[0].due_date, "Friday")

    def test_byok_openai_client_with_mocked_urlopen(self) -> None:
        captured = {}

        def fake_urlopen(req, timeout=45):
            captured["url"] = req.full_url
            captured["auth"] = req.headers.get("Authorization")
            return _FakeHTTPResponse(
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "executive_summary": "Team aligned on local privacy and Markdown export.",
                                        "key_points": ["Local transcription priority", "Markdown export"],
                                        "decisions": ["Ship Markdown export"],
                                        "action_items": [
                                            {"task": "Benchmark quantized models", "owner": "Adi", "due_date": "Friday"}
                                        ],
                                        "topics": ["privacy", "whisper"],
                                    }
                                )
                            }
                        }
                    ]
                }
            )

        summary = summarize_meeting(
            self.doc,
            title="Q3 Sync",
            provider="openai",
            api_key="sk-test-key",
            model="gpt-4o-mini",
            urlopen_fn=fake_urlopen,
        )
        self.assertEqual(captured["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(captured["auth"], "Bearer sk-test-key")
        self.assertEqual(summary.provider, "openai")
        self.assertEqual(summary.action_items[0].owner, "Adi")

    def test_byok_gemini_client_with_mocked_urlopen(self) -> None:
        captured = {}

        def fake_urlopen(req, timeout=45):
            captured["url"] = req.full_url
            return _FakeHTTPResponse(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": '```json\n{"executive_summary":"Gemini summary.","key_points":["Point A"],"decisions":["Decided X"],"action_items":[],"topics":["gemini"]}\n```'
                                    }
                                ]
                            }
                        }
                    ]
                }
            )

        client = BYOKSummarizerClient(
            provider="gemini",
            api_key="gm-test-key",
            model="gemini-2.5-flash",
            urlopen_fn=fake_urlopen,
        )
        summary = client.summarize(self.doc, title="Gemini Test")
        self.assertIn("gemini-2.5-flash:generateContent?key=gm-test-key", captured["url"])
        self.assertEqual(summary.executive_summary, "Gemini summary.")
        self.assertEqual(summary.decisions, ["Decided X"])

    def test_missing_api_key_raises(self) -> None:
        with self.assertRaises(ValueError):
            BYOKSummarizerClient(provider="openai", api_key=None).summarize(self.doc)


if __name__ == "__main__":
    unittest.main()
