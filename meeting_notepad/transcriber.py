"""Transcript parsers & exporters (VTT, SRT, JSONL, JSON, plain text) and Whisper CLI wrapper."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

_TIMESTAMP_RE = re.compile(
    r"(?:(?P<hours>\d{1,2}):)?(?P<minutes>\d{2}):(?P<seconds>\d{2})(?:[.,](?P<ms>\d{1,3}))?"
)
_VTT_VOICE_RE = re.compile(r"^<v\s+([^>]+)>(.*?)(?:</v>)?$", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"</?[^>]+>")
_SPEAKER_PREFIX_RE = re.compile(r"^([A-Za-z0-9_.\- ]{1,40}):\s+(.+)$")
_TEXT_TS_LINE_RE = re.compile(
    r"^\[?((?:\d{1,2}:)?\d{2}:\d{2}(?:[.,]\d{1,3})?)\]?\s*(?:-\s*)?(.*)$"
)


def parse_timestamp(value: str | float | int | None) -> float:
    """Parse a timestamp string (`HH:MM:SS.mmm`, `MM:SS`, or numeric) into seconds."""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    text = value.strip()
    if not text:
        return 0.0
    match = _TIMESTAMP_RE.search(text)
    if not match:
        try:
            return max(0.0, float(text))
        except ValueError:
            return 0.0
    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes"))
    seconds = int(match.group("seconds"))
    ms_raw = match.group("ms") or "0"
    ms = int(ms_raw.ljust(3, "0")[:3])
    return round(hours * 3600 + minutes * 60 + seconds + ms / 1000.0, 3)


def format_timestamp(seconds: float) -> str:
    """Format seconds as `HH:MM:SS`."""
    total = max(0, int(round(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds as SRT timestamp `HH:MM:SS,mmm`."""
    total_ms = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def format_vtt_timestamp(seconds: float) -> str:
    """Format seconds as WebVTT timestamp `HH:MM:SS.mmm`."""
    return format_srt_timestamp(seconds).replace(",", ".")


@dataclass(slots=True)
class TranscriptSegment:
    """A single speaker-attributed segment of a meeting transcript."""

    start_seconds: float
    end_seconds: float
    speaker: str
    text: str

    @property
    def timestamp_label(self) -> str:
        return format_timestamp(self.start_seconds)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["timestamp_label"] = self.timestamp_label
        return data


@dataclass(slots=True)
class TranscriptDocument:
    """Normalized representation of an ingested meeting transcript."""

    format: str
    segments: list[TranscriptSegment] = field(default_factory=list)
    source_path: str | None = None
    raw_text: str = ""

    @property
    def duration_seconds(self) -> float:
        if not self.segments:
            return 0.0
        return max(seg.end_seconds or seg.start_seconds for seg in self.segments)

    @property
    def participants(self) -> list[str]:
        seen: list[str] = []
        for seg in self.segments:
            speaker = seg.speaker.strip()
            if speaker and speaker.lower() != "unknown" and speaker not in seen:
                seen.append(speaker)
        return seen

    @property
    def plain_text(self) -> str:
        lines: list[str] = []
        for seg in self.segments:
            prefix = f"[{seg.timestamp_label}] "
            if seg.speaker and seg.speaker != "Unknown":
                lines.append(f"{prefix}{seg.speaker}: {seg.text}")
            else:
                lines.append(f"{prefix}{seg.text}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": self.format,
            "source_path": self.source_path,
            "duration_seconds": self.duration_seconds,
            "participants": self.participants,
            "segments": [seg.to_dict() for seg in self.segments],
        }


def _extract_speaker_and_text(raw_line: str, default_speaker: str = "Unknown") -> tuple[str, str]:
    text = raw_line.strip()
    voice_match = _VTT_VOICE_RE.match(text)
    if voice_match:
        speaker = voice_match.group(1).strip()
        body = _HTML_TAG_RE.sub("", voice_match.group(2)).strip()
        return speaker or default_speaker, body

    cleaned = _HTML_TAG_RE.sub("", text).strip()
    speaker_match = _SPEAKER_PREFIX_RE.match(cleaned)
    if speaker_match:
        candidate = speaker_match.group(1).strip()
        # Avoid treating URLs or timestamps as speakers.
        if not candidate.isdigit() and candidate.lower() not in {"http", "https"}:
            return candidate, speaker_match.group(2).strip()
    return default_speaker, cleaned


def _parse_cue_blocks(content: str, is_vtt: bool) -> list[TranscriptSegment]:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    blocks = re.split(r"\n\s*\n", normalized.strip())
    segments: list[TranscriptSegment] = []

    for block in blocks:
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        if is_vtt and lines[0].upper().startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            continue

        timing_idx = -1
        for idx, line in enumerate(lines[:2]):
            if "-->" in line:
                timing_idx = idx
                break
        if timing_idx == -1:
            continue

        timing_line = lines[timing_idx]
        start_part, rest_part = timing_line.split("-->", 1)
        end_part = rest_part.strip().split()[0] if rest_part.strip() else ""
        start_sec = parse_timestamp(start_part)
        end_sec = parse_timestamp(end_part) if end_part else start_sec

        body_lines = lines[timing_idx + 1 :]
        if not body_lines:
            continue
        joined = " ".join(body_lines)
        speaker, text = _extract_speaker_and_text(joined)
        if text:
            segments.append(
                TranscriptSegment(
                    start_seconds=start_sec,
                    end_seconds=max(end_sec, start_sec),
                    speaker=speaker,
                    text=text,
                )
            )
    return segments


def _parse_json_transcript(content: str) -> list[TranscriptSegment]:
    payload = json.loads(content)
    if isinstance(payload, dict):
        items = payload.get("segments") or payload.get("utterances") or payload.get("transcript") or []
    elif isinstance(payload, list):
        items = payload
    else:
        raise ValueError("JSON transcript must be a list of segments or an object with 'segments'.")

    segments: list[TranscriptSegment] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or item.get("content") or "").strip()
        if not text:
            continue
        start_sec = parse_timestamp(item.get("start_seconds") or item.get("start") or 0.0)
        end_raw = item.get("end_seconds") or item.get("end")
        end_sec = parse_timestamp(end_raw) if end_raw is not None else start_sec
        speaker = str(item.get("speaker") or "Unknown").strip() or "Unknown"
        segments.append(
            TranscriptSegment(
                start_seconds=start_sec,
                end_seconds=max(end_sec, start_sec),
                speaker=speaker,
                text=text,
            )
        )
    return segments


def _parse_jsonl_transcript(content: str) -> list[TranscriptSegment]:
    """Parse newline-delimited JSON (JSONL/NDJSON) ASR or live-session transcript lines."""
    segments: list[TranscriptSegment] = []
    fallback_seconds = 0.0
    for line_no, raw_line in enumerate(content.lstrip("\ufeff").splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSONL on line {line_no}: {exc}") from exc
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or item.get("content") or item.get("utterance") or "").strip()
        if not text:
            continue
        start_raw = item.get("start_seconds")
        if start_raw is None:
            start_raw = item.get("start")
        if start_raw is None:
            start_raw = item.get("timestamp")
        if start_raw is not None:
            start_sec = parse_timestamp(start_raw)
            fallback_seconds = start_sec
        else:
            start_sec = fallback_seconds
            fallback_seconds += 5.0

        end_raw = item.get("end_seconds")
        if end_raw is None:
            end_raw = item.get("end")
        end_sec = parse_timestamp(end_raw) if end_raw is not None else start_sec
        speaker = str(item.get("speaker") or item.get("author") or "Unknown").strip() or "Unknown"
        segments.append(
            TranscriptSegment(
                start_seconds=start_sec,
                end_seconds=max(end_sec, start_sec),
                speaker=speaker,
                text=text,
            )
        )
    return segments


def _parse_text_transcript(content: str) -> list[TranscriptSegment]:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    segments: list[TranscriptSegment] = []
    fallback_seconds = 0.0

    for raw_line in normalized.split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        # Skip markdown headers / horizontal rules if notes contain them, keep bullets/text.
        if line.startswith("#") or set(line) <= {"-", "=", "*"}:
            continue

        ts_match = _TEXT_TS_LINE_RE.match(line)
        if ts_match:
            start_sec = parse_timestamp(ts_match.group(1))
            remainder = ts_match.group(2).strip()
            fallback_seconds = start_sec
        else:
            start_sec = fallback_seconds
            remainder = line
            fallback_seconds += 5.0

        speaker, text = _extract_speaker_and_text(remainder)
        if text:
            segments.append(
                TranscriptSegment(
                    start_seconds=start_sec,
                    end_seconds=start_sec,
                    speaker=speaker,
                    text=text,
                )
            )
    return segments


def detect_transcript_format(content: str, source_path: str | None = None) -> str:
    """Detect transcript format (`vtt`, `srt`, `jsonl`, `json`, or `text`)."""
    if source_path:
        suffix = Path(source_path).suffix.lower()
        if suffix == ".vtt":
            return "vtt"
        if suffix == ".srt":
            return "srt"
        if suffix in {".jsonl", ".ndjson"}:
            return "jsonl"
        if suffix == ".json":
            return "json"
        if suffix in {".txt", ".md", ".log"}:
            return "text"

    stripped = content.lstrip("\ufeff").strip()
    if stripped.upper().startswith("WEBVTT"):
        return "vtt"
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            json.loads(stripped)
            return "json"
        except json.JSONDecodeError:
            lines = [ln.strip() for ln in stripped.splitlines() if ln.strip()]
            if lines and all(ln.startswith("{") and ln.endswith("}") for ln in lines[:5]):
                try:
                    for ln in lines[:5]:
                        json.loads(ln)
                    return "jsonl"
                except json.JSONDecodeError:
                    pass
    if "-->" in stripped and re.search(r"\d{2}:\d{2},\d{3}\s*-->", stripped):
        return "srt"
    if "-->" in stripped:
        return "vtt"
    return "text"


def parse_transcript(
    content: str,
    fmt: str | None = None,
    source_path: str | None = None,
) -> TranscriptDocument:
    """Parse VTT, SRT, JSONL, JSON, or plain-text transcript content into a TranscriptDocument."""
    resolved_fmt = (fmt or detect_transcript_format(content, source_path=source_path)).lower()
    if resolved_fmt == "txt":
        resolved_fmt = "text"
    elif resolved_fmt == "ndjson":
        resolved_fmt = "jsonl"

    if resolved_fmt == "vtt":
        segments = _parse_cue_blocks(content, is_vtt=True)
    elif resolved_fmt == "srt":
        segments = _parse_cue_blocks(content, is_vtt=False)
    elif resolved_fmt == "jsonl":
        segments = _parse_jsonl_transcript(content)
    elif resolved_fmt == "json":
        segments = _parse_json_transcript(content)
    elif resolved_fmt == "text":
        segments = _parse_text_transcript(content)
    else:
        raise ValueError(f"Unsupported transcript format: {resolved_fmt}")

    return TranscriptDocument(
        format=resolved_fmt,
        segments=segments,
        source_path=source_path,
        raw_text=content,
    )


def export_transcript(document: TranscriptDocument, fmt: str = "vtt") -> str:
    """Export a TranscriptDocument to `srt`, `vtt`, `jsonl`, `json`, or `text`."""
    resolved = fmt.lower().strip()
    if resolved == "txt":
        resolved = "text"
    elif resolved == "ndjson":
        resolved = "jsonl"

    if resolved == "text":
        return document.plain_text + ("\n" if document.segments else "")

    if resolved == "json":
        return json.dumps(document.to_dict(), indent=2, ensure_ascii=False) + "\n"

    if resolved == "jsonl":
        lines = [
            json.dumps(
                {
                    "start_seconds": seg.start_seconds,
                    "end_seconds": seg.end_seconds,
                    "speaker": seg.speaker,
                    "text": seg.text,
                },
                ensure_ascii=False,
            )
            for seg in document.segments
        ]
        return "\n".join(lines) + ("\n" if lines else "")

    if resolved == "srt":
        blocks: list[str] = []
        for idx, seg in enumerate(document.segments, start=1):
            end_sec = seg.end_seconds if seg.end_seconds > seg.start_seconds else seg.start_seconds + 2.0
            body = f"{seg.speaker}: {seg.text}" if seg.speaker and seg.speaker != "Unknown" else seg.text
            blocks.append(
                f"{idx}\n{format_srt_timestamp(seg.start_seconds)} --> {format_srt_timestamp(end_sec)}\n{body}"
            )
        return "\n\n".join(blocks) + ("\n" if blocks else "")

    if resolved == "vtt":
        blocks = ["WEBVTT"]
        for seg in document.segments:
            end_sec = seg.end_seconds if seg.end_seconds > seg.start_seconds else seg.start_seconds + 2.0
            body = (
                f"<v {seg.speaker}>{seg.text}</v>"
                if seg.speaker and seg.speaker != "Unknown"
                else seg.text
            )
            blocks.append(
                f"{format_vtt_timestamp(seg.start_seconds)} --> {format_vtt_timestamp(end_sec)}\n{body}"
            )
        return "\n\n".join(blocks) + "\n"

    raise ValueError(f"Unsupported export format: {fmt}")


def load_transcript_file(path: str | Path, fmt: str | None = None) -> TranscriptDocument:
    """Load and parse a transcript file from disk."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Transcript file not found: {file_path}")
    content = file_path.read_text(encoding="utf-8")
    return parse_transcript(content, fmt=fmt, source_path=str(file_path))


class WhisperCLIWrapper:
    """Thin stdlib wrapper for local Whisper / whisper.cpp / faster-whisper CLI binaries."""

    def __init__(
        self,
        binary: str = "whisper",
        model: str = "base",
        language: str | None = None,
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    ) -> None:
        self.binary = binary
        self.model = model
        self.language = language
        self._runner = runner or subprocess.run

    def is_available(self) -> bool:
        """Return True if the configured Whisper binary is discoverable on PATH."""
        return shutil.which(self.binary) is not None

    def build_command(
        self,
        audio_path: str | Path,
        output_dir: str | Path,
        output_format: str = "vtt",
        extra_args: Sequence[str] = (),
    ) -> list[str]:
        """Construct the local Whisper CLI command."""
        cmd = [
            self.binary,
            str(audio_path),
            "--model",
            self.model,
            "--output_dir",
            str(output_dir),
            "--output_format",
            output_format,
        ]
        if self.language:
            cmd.extend(["--language", self.language])
        cmd.extend(extra_args)
        return cmd

    def transcribe_audio(
        self,
        audio_path: str | Path,
        output_dir: str | Path | None = None,
        output_format: str = "vtt",
        extra_args: Sequence[str] = (),
    ) -> TranscriptDocument:
        """Invoke the local Whisper CLI and parse its generated transcript."""
        audio = Path(audio_path)
        if not audio.is_file():
            raise FileNotFoundError(f"Audio file not found: {audio}")
        if not self.is_available() and self._runner is subprocess.run:
            raise RuntimeError(
                f"Whisper CLI '{self.binary}' not found on PATH. "
                "Install OpenAI Whisper / faster-whisper or pass an already exported transcript."
            )

        target_dir = Path(output_dir) if output_dir else audio.parent
        target_dir.mkdir(parents=True, exist_ok=True)

        cmd = self.build_command(audio, target_dir, output_format=output_format, extra_args=extra_args)
        result = self._runner(cmd, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            raise RuntimeError(
                f"Whisper transcription failed (exit {result.returncode}): {result.stderr.strip()}"
            )

        expected_output = target_dir / f"{audio.stem}.{output_format}"
        if not expected_output.is_file():
            raise FileNotFoundError(
                f"Whisper finished but expected output was not created: {expected_output}"
            )
        return load_transcript_file(expected_output, fmt=output_format)
