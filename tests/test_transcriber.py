import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from meeting_notepad.transcriber import (
    WhisperCLIWrapper,
    format_timestamp,
    load_transcript_file,
    parse_timestamp,
    parse_transcript,
)


class TestTranscriber(unittest.TestCase):
    def test_timestamp_parsing_and_formatting(self) -> None:
        self.assertEqual(parse_timestamp("00:01:05.500"), 65.5)
        self.assertEqual(parse_timestamp("02:30,250"), 150.25)
        self.assertEqual(format_timestamp(3661), "01:01:01")

    def test_parse_vtt_with_voice_tags(self) -> None:
        vtt = (
            "WEBVTT\n\n"
            "00:00:01.000 --> 00:00:04.500\n"
            "<v Alice>Hello team, let's start.</v>\n\n"
            "00:00:05.000 --> 00:00:09.000\n"
            "<v Bob>Sounds good to me.</v>\n"
        )
        doc = parse_transcript(vtt)
        self.assertEqual(doc.format, "vtt")
        self.assertEqual(len(doc.segments), 2)
        self.assertEqual(doc.segments[0].speaker, "Alice")
        self.assertEqual(doc.segments[0].text, "Hello team, let's start.")
        self.assertEqual(doc.participants, ["Alice", "Bob"])
        self.assertEqual(doc.duration_seconds, 9.0)

    def test_parse_srt_with_speaker_prefix(self) -> None:
        srt = (
            "1\n"
            "00:00:10,000 --> 00:00:14,000\n"
            "Rina: We decided to launch locally.\n\n"
            "2\n"
            "00:00:15,500 --> 00:00:19,000\n"
            "Adi: ACTION: Adi will write tests by Friday.\n"
        )
        doc = parse_transcript(srt)
        self.assertEqual(doc.format, "srt")
        self.assertEqual(len(doc.segments), 2)
        self.assertEqual(doc.segments[0].speaker, "Rina")
        self.assertEqual(doc.segments[1].start_seconds, 15.5)

    def test_parse_json_and_text_formats(self) -> None:
        payload = json.dumps(
            {
                "segments": [
                    {"start": 0, "end": 4, "speaker": "Maya", "text": "Welcome everyone."},
                    {"start": 5, "end": 10, "speaker": "Leo", "text": "Reviewing metrics."},
                ]
            }
        )
        json_doc = parse_transcript(payload, fmt="json")
        self.assertEqual(json_doc.format, "json")
        self.assertEqual(len(json_doc.segments), 2)
        self.assertEqual(json_doc.participants, ["Maya", "Leo"])

        txt = "[00:00:12] Maya: Please check the FTS5 index.\n[00:00:25] Leo: Will do!"
        text_doc = parse_transcript(txt, fmt="text")
        self.assertEqual(text_doc.format, "text")
        self.assertEqual(text_doc.segments[0].start_seconds, 12.0)
        self.assertEqual(text_doc.segments[1].speaker, "Leo")

    def test_load_sample_files(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        vtt_doc = load_transcript_file(repo_root / "examples" / "sample_meeting.vtt")
        self.assertGreaterEqual(len(vtt_doc.segments), 5)
        self.assertIn("Maya", vtt_doc.participants)

        txt_doc = load_transcript_file(repo_root / "examples" / "sample_notes.txt")
        self.assertEqual(txt_doc.format, "text")
        self.assertGreaterEqual(len(txt_doc.segments), 4)

    def test_whisper_cli_wrapper(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            audio = tmp / "demo.wav"
            audio.write_bytes(b"RIFF")

            def fake_runner(cmd, **kwargs):
                out_dir = Path(cmd[cmd.index("--output_dir") + 1])
                (out_dir / "demo.vtt").write_text(
                    "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\n<v Host>Recorded locally.</v>\n",
                    encoding="utf-8",
                )
                return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

            wrapper = WhisperCLIWrapper(binary="whisper", model="small", language="en", runner=fake_runner)
            cmd = wrapper.build_command(audio, tmp, output_format="vtt")
            self.assertIn("--language", cmd)
            doc = wrapper.transcribe_audio(audio, output_dir=tmp, output_format="vtt")
            self.assertEqual(len(doc.segments), 1)
            self.assertEqual(doc.segments[0].text, "Recorded locally.")

            with self.assertRaises(FileNotFoundError):
                wrapper.transcribe_audio(tmp / "missing.wav")


if __name__ == "__main__":
    unittest.main()
