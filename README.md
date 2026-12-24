# Local-First Private Meeting AI Notepad (`anarlog`-lite)

[![CI](https://github.com/nazaa-arch/local-meeting-ai-notepad/actions/workflows/ci.yml/badge.svg)](https://github.com/nazaa-arch/local-meeting-ai-notepad/actions/workflows/ci.yml) ![Release](https://img.shields.io/badge/version-0.3.0-2ea44f) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab.svg) ![Zero Dependencies](https://img.shields.io/badge/core%20deps-zero-16a34a.svg) ![MCP Ready](https://img.shields.io/badge/MCP-stdio%20JSON--RPC%202.0-f59e0b.svg) ![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)

**Stop inviting awkward cloud bots into your meetings or live sessions.**  
`local-meeting-ai-notepad` is a **100% local-first, zero-dependency** private workspace for high-volume multi-day meeting & live-session transcripts — powered by **SQLite FTS5 (`BM25` + phrase/prefix + date/speaker/tag filters)**, **automated daily executive performance & action-item digests**, **incremental batch ingestion (`JSONL`/`SRT`/`VTT`/`TXT`)**, **speaker talk-time analytics**, **offline + BYOK summarization**, a **1-command built-in Web Studio**, and a native **MCP stdio server**.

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
It automatically seeds 3 realistic sample meetings into a local SQLite FTS5 database and launches the built-in dark/light adaptive **Meeting Studio**.

Or run with Docker:

```bash
docker compose up --build
```

---

## Key Features (v0.3.0)

- **Multi-Day Cross-Session SQLite FTS5 Search (`BM25`):** Search thousands of transcript lines spanning multiple days with quoted phrases (`"checkout latency"`), prefix wildcards (`optim*`), boolean `OR`, `date_from`/`date_to`, `speaker`, `tag`, `session_type`, and `chunk_type` filters, highlighted snippets, and fast indexed pagination (`limit`/`offset`/`total`/`has_more`/`query_ms`).
- **Automated Daily Performance & Action-Item Digest:** Aggregate all sessions on a date or date range into a structured **Markdown + JSON** executive digest with key topics, deduplicated decisions, action items by owner, recurring **CTA & objection/friction signal frequencies**, custom keyword tracking, speaker talk-time/turn tables, and multi-day rollups.
- **Batch Transcript Ingestion & Incremental Re-Indexing:** Ingest directories of Whisper/ASR outputs (`JSONL`, `SRT`, `VTT`, `JSON`, `TXT`) with SHA-256 content hashing (skipping unchanged files, updating modified transcripts in-place) and automatic filename date inference (`YYYY-MM-DD`).
- **Multi-Format Transcript Export:** Export any stored session to `Markdown`, `SRT`, `VTT`, `JSONL`, `JSON`, or plain `TXT`.
- **1-Command Built-In Web Studio (`GET /`):** Self-contained, accessible (`light dark` color scheme, keyboard shortcuts `/` & `n`, native `<dialog>` modal, drag-and-drop upload, live scratchpad notes).
- **Native MCP Server (`python -m meeting_notepad mcp`):** Expose `list_meetings`, `search_meetings` (with multi-day filters), `get_meeting_summary`, `list_open_action_items`, `generate_daily_digest`, and `meeting://<id>/markdown` resources over JSON-RPC 2.0 stdio.
- **Offline Summarizer + In-Memory BYOK:** Deterministic local extractive summarization out of the box, plus optional OpenAI-compatible (OpenAI, Ollama, LM Studio) or Google Gemini REST summarization.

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

---

## CLI Reference

```bash
# 1-command demo studio (seeds 3 sample meetings + starts web UI on :8765)
python -m meeting_notepad demo

# Batch-ingest a directory of JSONL/SRT/VTT/TXT transcripts (incremental SHA-256)
python -m meeting_notepad ingest-batch examples/ --session-type live-session --tags product,q4

# Ingest a single transcript with date, session type, tags, and local summary
python -m meeting_notepad ingest examples/sample_live_session.jsonl --date 2026-12-20 --session-type live-session --tags launch --summarize

# Multi-day cross-session SQLite FTS5 search with phrase/prefix + filters + pagination
python -m meeting_notepad search '"checkout latency" OR optim*' --date-from 2026-12-18 --date-to 2026-12-24 --speaker Maya --tag product --limit 20 --offset 0

# Automated Daily Performance & Action-Item Digest (Markdown or JSON)
python -m meeting_notepad digest --date 2026-12-20 --keywords "checkout,trial,latency" --format markdown -o digest-2026-12-20.md
python -m meeting_notepad digest --date-from 2026-12-18 --date-to 2026-12-24 --format json

# Export any session as Markdown, SRT, VTT, JSONL, JSON, or TXT
python -m meeting_notepad export 1 --format srt -o session1.srt
python -m meeting_notepad export-md 1 --output session1.md

# Rebuild SQLite FTS5 index across all stored sessions
python -m meeting_notepad reindex

# Re-summarize with BYOK OpenAI, Ollama, or Gemini
export GEMINI_API_KEY="AIza..."
python -m meeting_notepad summarize 1 --provider gemini --model gemini-2.5-flash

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
| `GET` | `/health` | Health check, version, and SQLite FTS5 status |
| `POST` | `/api/demo/seed` | Seed 3 sample meetings if database is empty |
| `GET` | `/api/meetings` | List stored meetings (`date_from`, `date_to`, `session_type`, `tag`, `limit`, `offset`) |
| `POST` | `/api/meetings` | Ingest a transcript (`title`, `content`, `format`, `session_date`, `session_type`, `tags`, `notes`) |
| `GET` | `/api/meetings/{id}` | Retrieve meeting, segments, `speaker_stats`, summary, decisions, action items |
| `PATCH` | `/api/meetings/{id}` | Update manual scratchpad notes and re-index FTS5 |
| `DELETE` | `/api/meetings/{id}` | Delete a meeting and its FTS5 rows |
| `POST` | `/api/meetings/{id}/summarize` | Re-run local or BYOK summarization |
| `GET` | `/api/meetings/{id}/export` | Export transcript (`?format=markdown\|srt\|vtt\|jsonl\|json\|txt&raw=1`) |
| `GET` | `/api/search` | Multi-day FTS5 BM25 search (`q`, `date_from`, `date_to`, `speaker`, `tag`, `session_type`, `chunk_type`, `limit`, `offset`) |
| `GET` | `/api/digest` | Daily / multi-day executive digest (`date`, `date_from`, `date_to`, `session_type`, `tag`, `keywords`, `format=json\|markdown`) |
| `POST` | `/api/reindex` | Rebuild FTS5 index across all stored sessions |
| `GET` | `/api/action-items` | List action items (`meeting_id`, `status`, `date_from`, `date_to`) |
| `PATCH` | `/api/action-items/{id}` | Toggle action item status (`open` / `done`) |

---

## Architecture

```text
local-meeting-ai-notepad/
├── assets/
│   └── preview.svg         # Studio UI preview graphic
├── meeting_notepad/
│   ├── transcriber.py      # VTT/SRT/JSONL/JSON/text parsers, exporters & WhisperCLIWrapper
│   ├── storage.py          # SQLite + FTS5 MeetingStore, multi-day search, batch ingest & migrations
│   ├── digest.py           # Automated daily/multi-day performance, CTA/objection & action-item digest
│   ├── summarizer.py       # LocalExtractiveSummarizer + BYOK OpenAI/Ollama/Gemini client
│   ├── demo.py             # 3-meeting bilingual demo seeder
│   ├── mcp_server.py       # JSON-RPC 2.0 stdio MCP server
│   ├── ui_html.py          # Zero-build built-in Web Studio (light/dark + accessible)
│   ├── server.py           # Stdlib ThreadingHTTPServer + optional FastAPI router
│   └── cli.py              # CLI (`demo`, `init`, `ingest`, `ingest-batch`, `list`, `search`, `digest`, `summarize`, `export`, `reindex`, `serve`, `mcp`)
├── web/                    # Optional Next.js App Router companion UI
├── examples/               # Synthetic VTT, SRT, JSONL & plain-text sample transcripts
├── tests/                  # Zero-dependency stdlib `unittest` unit, integration & scale suite
├── Dockerfile
├── docker-compose.yml
└── pyproject.toml
```

---

## Running Tests & Linter

```bash
ruff check meeting_notepad tests
python -m unittest discover -s tests -v
```

---

## License

MIT License — Copyright (c) 2026 Muhammad Naza Firmansyah. See [LICENSE](LICENSE).


---

## Production Case Study

Architecture & SQLite FTS5 indexing pattern battle-tested in production inside an Indonesian live-commerce & digital marketing agency's studio monitoring platform:
- Powers a private, role-restricted daily transcript archive (`.txt` segments stored in SQLite FTS5) with multi-day full-text search and automated daily performance digests (word count, session span, selling-script score, and CTA/promo/brand mention counts).
