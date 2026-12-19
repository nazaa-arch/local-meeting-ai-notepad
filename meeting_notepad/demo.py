"""Built-in demo meeting dataset for zero-friction 1-command exploration."""

from __future__ import annotations

from typing import Any

from .storage import MeetingStore
from .summarizer import summarize_meeting
from .transcriber import parse_transcript

DEMO_MEETINGS: list[dict[str, Any]] = [
    {
        "title": "Q4 Local-First Architecture & Release Sync",
        "format": "vtt",
        "notes": "Focus on zero-cloud privacy posture and fast SQLite FTS5 indexing before public launch.",
        "content": """WEBVTT

00:00:02.000 --> 00:00:14.000
<v Maya>Welcome everyone. Our top goal this week is shipping the bot-free meeting notepad without requiring any cloud account.</v>

00:00:15.000 --> 00:00:31.000
<v Reza>SQLite FTS5 benchmarks look great: searching 10,000 transcript segments returns ranked snippets in under 4 milliseconds on a laptop.</v>

00:00:32.000 --> 00:00:48.000
<v Maya>We decided to keep the Python core zero-dependency so anyone can run a single command to launch the local studio and MCP server.</v>

00:00:49.000 --> 00:01:05.000
<v Nadia>Action item: Reza will finalize the Whisper CLI integration tests by Friday, and I will publish the Docker Compose setup by Monday.</v>

00:01:06.000 --> 00:01:22.000
<v Reza>Agreed. We also decided to support BYOK OpenAI, Ollama, and Gemini strictly in-memory without writing API keys to disk.</v>
""",
    },
    {
        "title": "Sinkronisasi Sprint Produk & Kepatuhan Privasi (ID/EN)",
        "format": "text",
        "notes": "Pastikan seluruh data transkrip tetap lokal di perangkat pengguna sesuai prinsip minimisasi data UU PDP.",
        "content": """[00:00:05] Dimas: Selamat pagi tim, hari ini kita bahas kesiapan fitur ekspor Markdown dan pencarian cepat untuk pengguna lokal.
[00:00:24] Sinta: Pengguna enterprise menanyakan apakah audio atau transkrip dikirim ke server pihak ketiga.
[00:00:42] Dimas: Kita putuskan semua pemrosesan default berjalan 100% offline di SQLite lokal tanpa bot rapat.
[00:01:04] Sinta: Action item: Sinta will prepare the privacy checklist documentation by Thursday for the PP 33/2026 review.
[00:01:25] Dimas: Action item: Dimas will add speaker talk-time analytics and keyboard shortcuts before release.
""",
    },
    {
        "title": "Incident Postmortem: Webhook Timeout Spike",
        "format": "srt",
        "notes": "Blameless review — add circuit breaker and retry jitter.",
        "content": """1
00:00:01,000 --> 00:00:16,000
Alex: Thanks for joining the postmortem. Yesterday at 14:10 UTC, webhook latency spiked to 8.4 seconds for 12 minutes.

2
00:00:17,000 --> 00:00:34,000
Priya: Root cause was an unbounded retry loop hitting the upstream transcription worker during a brief network blip.

3
00:00:35,000 --> 00:00:52,000
Alex: We decided to enforce exponential backoff with jitter and cap concurrent worker threads at 8.

4
00:00:53,000 --> 00:01:12,000
Priya: Action item: Priya will deploy the circuit breaker patch and dashboard alert threshold by tomorrow.
""",
    },
]


def seed_demo_meetings(store: MeetingStore, force: bool = False) -> list[int]:
    """Seed realistic demo meetings if the store is empty (or when force=True)."""
    store.initialize()
    if not force and store.list_meetings(limit=1):
        return []

    created_ids: list[int] = []
    for item in DEMO_MEETINGS:
        doc = parse_transcript(item["content"], fmt=item["format"])
        summary = summarize_meeting(doc, title=item["title"], notes=item["notes"], provider="local")
        mid = store.create_meeting(
            title=item["title"],
            document=doc,
            notes=item["notes"],
            summary=summary,
            metadata={"demo": True},
        )
        created_ids.append(mid)
    return created_ids
