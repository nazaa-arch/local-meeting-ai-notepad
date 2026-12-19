# Local-First Private Meeting AI Notepad (`anarlog`-lite)

[![CI](https://github.com/nazaa-arch/local-meeting-ai-notepad/actions/workflows/ci.yml/badge.svg)](https://github.com/nazaa-arch/local-meeting-ai-notepad/actions/workflows/ci.yml) ![Update](https://img.shields.io/badge/label-update%20%7C%202026--12--19-2ea44f) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab.svg) ![Zero Dependencies](https://img.shields.io/badge/core%20deps-zero-16a34a.svg) ![MCP Ready](https://img.shields.io/badge/MCP-stdio%20JSON--RPC%202.0-f59e0b.svg) ![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)

**Stop inviting awkward cloud bots into your meetings.**  
`local-meeting-ai-notepad` is a **100% local-first, zero-dependency** private meeting workspace with **SQLite FTS5** instant full-text search, **speaker talk-time analytics**, **offline summarization**, **in-memory BYOK** (OpenAI / Ollama / Gemini), a **1-command built-in Web Studio**, and a native **MCP stdio server** so your AI coding/chat agents can search your meeting history privately.

![Local Meeting AI Notepad Studio Preview](assets/preview.svg)

---

## Try It in 1 Command (Zero `npm install`, Zero `pip install`)

Requires only **Python 3.10+**:

```bash
git clone https://github.com/nazaa-arch/local-meeting-ai-notepad.git
cd local-meeting-ai-notepad
python -m meeting_notepad demo
```

Then open **`http://127.0.0.1:8765/`** in your browser.  
It automatically seeds 3 realistic sample meetings (English Architecture Sync, Bilingual ID/EN Product Sprint, and Incident Postmortem) into a local SQLite FTS5 database and launches the built-in dark/light adaptive **Meeting Studio**.

Or run with Docker:

```bash
docker compose up --build
```

---

## Why Local-First vs. Cloud Meeting Bots?

| Capability | Local Meeting AI Notepad | Typical Cloud Bots (Otter / Fireflies / Read.ai) |
| :--- | :---: | :---: |
| No awkward bot joins your Zoom / Meet call | **Yes** | No |
| 100% offline SQLite + FTS5 search (`<5ms`) | **Yes** | Cloud-only |
| Zero external Python runtime dependencies | **Yes** | Heavy SaaS |
| Built-in MCP server for Claude / Cursor / Antigravity | **Yes** | Limited / Paid |
| Speaker talk-time & turn breakdown | **Yes** | Paid tier |
| BYOK (OpenAI / Ollama / Gemini, never saved to disk) | **Yes** | Vendor lock-in |
| Cost & License | **Free (MIT)** | \$15–\$30/user/mo |

---

## Key Features

- **1-Command Built-In Web Studio (`GET /`):** Self-contained, accessible (`light dark` color scheme, keyboard shortcuts `/` & `n`, native `<dialog>` modal, drag-and-drop `.vtt`/`.srt`/`.txt`/`.json` upload, live editable scratchpad notes, one-click Copy/Download Markdown).
- **Native MCP Server (`python -m meeting_notepad mcp`):** Expose `list_meetings`, `search_meetings`, `get_meeting_summary`, `list_open_action_items`, and `meeting://<id>/markdown` resources over JSON-RPC 2.0 stdio.
- **SQLite FTS5 (`porter unicode61`):** Portable single-file `.db` indexing meeting titles, speakers, transcript segments, summaries, and manual notes.
- **Speaker Talk-Time Analytics:** Automatic per-speaker duration, share percentage, turn count, and word count in API responses, Studio UI, and Markdown exports.
- **Offline Summarizer + In-Memory BYOK:** Deterministic local extractive summarization with decision & action-item extraction out of the box, plus optional OpenAI-compatible (OpenAI, Ollama, LM Studio) or Google Gemini REST summarization.
- **Next.js App Router Companion UI (`web/`):** Optional standalone Next.js frontend ready for customization or deployment.

---

## Connect to Claude Desktop, Cursor, or Antigravity (MCP)

Add this snippet to your MCP client config (e.g., `claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "local-meeting-notepad": {
      "command": "python",
      "args": [
        "-m",
        "meeting_notepad",
        "mcp",
        "--db",
        "/absolute/path/to/meeting_notepad.db"
      ]
    }
  }
}
```

Your AI assistant can now ask questions like:
- *"Search my local meetings for SQLite FTS5 benchmarks"*
- *"List all open action items from this week's meetings"*
- *"Read the Markdown summary of meeting #1"*

---

## CLI Reference

```bash
# 1-command demo studio (seeds 3 sample meetings + starts web UI on :8765)
python -m meeting_notepad demo

# Initialize an empty database
python -m meeting_notepad init --db meeting_notepad.db

# Ingest WebVTT, SRT, JSON, or plain-text transcripts
python -m meeting_notepad ingest examples/sample_meeting.vtt --title "Q4 Release" --summarize

# Instant offline SQLite FTS5 search
python -m meeting_notepad search "SQLite FTS5"

# Re-summarize with BYOK OpenAI, Ollama, or Gemini
export GEMINI_API_KEY="AIza..."
python -m meeting_notepad summarize 1 --provider gemini --model gemini-2.5-flash

# Export complete Markdown report (includes Speaker Talk-Time Breakdown)
python -m meeting_notepad export-md 1 --output q4-release.md

# Run the local REST API + built-in Web Studio
python -m meeting_notepad serve --host 127.0.0.1 --port 8765 --seed-demo

# Run the stdio MCP server
python -m meeting_notepad mcp --db meeting_notepad.db
```

---

## REST API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Built-in zero-build Web Studio UI |
| `GET` | `/health` | Health check and SQLite FTS5 status |
| `POST` | `/api/demo/seed` | Seed 3 sample meetings if database is empty |
| `GET` | `/api/meetings` | List stored meetings |
| `POST` | `/api/meetings` | Ingest a transcript (`title`, `content`, `format`, `notes`, `auto_summarize`) |
| `GET` | `/api/meetings/{id}` | Retrieve meeting, segments, `speaker_stats`, summary, decisions, action items |
| `PATCH` | `/api/meetings/{id}` | Update manual scratchpad notes and re-index FTS5 |
| `DELETE` | `/api/meetings/{id}` | Delete a meeting and its FTS5 rows |
| `POST` | `/api/meetings/{id}/summarize` | Re-run local or BYOK summarization |
| `GET` | `/api/meetings/{id}/export` | Export Markdown (`?raw=1` for `text/markdown`) |
| `GET` | `/api/search?q=...` | Full-text FTS5 search with highlighted snippets |
| `GET` | `/api/action-items` | List action items (filter by `meeting_id`, `status`) |
| `PATCH` | `/api/action-items/{id}` | Toggle action item status (`open` / `done`) |

---

## Architecture

```text
local-meeting-ai-notepad/
├── assets/
│   └── preview.svg         # Studio UI preview graphic
├── meeting_notepad/
│   ├── transcriber.py      # VTT/SRT/JSON/text parsers + WhisperCLIWrapper
│   ├── storage.py          # SQLite + FTS5 MeetingStore, speaker analytics & Markdown export
│   ├── summarizer.py       # LocalExtractiveSummarizer + BYOK OpenAI/Ollama/Gemini client
│   ├── demo.py             # 3-meeting bilingual demo seeder
│   ├── mcp_server.py       # JSON-RPC 2.0 stdio MCP server
│   ├── ui_html.py          # Zero-build built-in Web Studio (light/dark + accessible)
│   ├── server.py           # Stdlib ThreadingHTTPServer + optional FastAPI router
│   └── cli.py              # CLI (`demo`, `init`, `ingest`, `list`, `search`, `summarize`, `export-md`, `serve`, `mcp`)
├── web/                    # Optional Next.js App Router companion UI
├── examples/               # Sample VTT transcript & plain-text notes
├── tests/                  # Zero-dependency stdlib `unittest` suite
├── Dockerfile
├── docker-compose.yml
└── pyproject.toml
```

---

## Running Tests

```bash
python -m unittest discover -s tests -v
```

---

## License

MIT License — Copyright (c) 2026 Muhammad Naza Firmansyah. See [LICENSE](LICENSE).
