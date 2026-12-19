# Local-First Private Meeting AI Notepad (`anarlog`-lite)

[![CI](https://github.com/nazaa-arch/local-meeting-ai-notepad/actions/workflows/ci.yml/badge.svg)](https://github.com/nazaa-arch/local-meeting-ai-notepad/actions/workflows/ci.yml) ![Update](https://img.shields.io/badge/label-update%20%7C%202026--12--19-2ea44f) ![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)

A bot-free, privacy-first local meeting notepad with local transcript ingestion (WebVTT, SRT, JSON, plain text, or local Whisper CLI), instant offline **SQLite FTS5** full-text search, deterministic **local extractive summarization**, optional **BYOK (OpenAI / Gemini)** summarization, Markdown export, and a **Next.js App Router** companion UI.

> **Zero external Python runtime dependencies** for the core package (`meeting_notepad/`). Everything in the CLI, transcript parser, SQLite FTS5 store, local summarizer, BYOK HTTP client, and REST API server runs on the Python 3.10+ standard library.

---

## Why `anarlog`-lite?

Most AI meeting tools require inviting an intrusive calendar bot into your calls or uploading sensitive recordings to third-party servers. **Local-First Private Meeting AI Notepad** keeps your meetings on your machine:

- **Bot-Free Ingestion:** Capture audio locally with Whisper / `faster-whisper` or import exported `.vtt`, `.srt`, `.json`, or `.txt` transcripts directly.
- **Local SQLite + FTS5 Store:** Every meeting, speaker turn, manual note, decision, and action item is stored in a single portable `.db` file with `porter unicode61` full-text search.
- **Offline Summarization by Default:** Extracts executive summaries, key points, decisions, topics, and assigned action items locally with zero API calls.
- **Optional BYOK (Bring Your Own Key):** Upgrade any meeting summary via OpenAI-compatible APIs (OpenAI, Ollama, LM Studio) or Google Gemini REST API using your own key—never persisted to disk.
- **Clean REST API + Next.js UI:** Zero-dependency `ThreadingHTTPServer` backend (plus an optional FastAPI router) paired with a modern Next.js App Router web workspace in `web/`.

---

## Architecture

```text
local-meeting-ai-notepad/
├── meeting_notepad/
│   ├── __init__.py       # Public exports
│   ├── __main__.py       # `python -m meeting_notepad` entrypoint
│   ├── transcriber.py    # VTT/SRT/JSON/text parsers + WhisperCLIWrapper
│   ├── storage.py        # SQLite + FTS5 MeetingStore & Markdown exporter
│   ├── summarizer.py     # LocalExtractiveSummarizer + BYOK OpenAI/Gemini client
│   ├── server.py         # Stdlib ThreadingHTTPServer REST API + optional FastAPI router
│   └── cli.py            # CLI (`init`, `ingest`, `list`, `search`, `summarize`, `export-md`, `serve`)
├── web/                  # Next.js App Router UI (`src/app/*`, `src/lib/types.ts`)
├── examples/             # Sample VTT transcript & plain-text notes
├── tests/                # Stdlib `unittest` suite
├── pyproject.toml
├── LICENSE
└── README.md
```

---

## Quick Start

### 1. Python Core (Zero Dependencies)

Requires **Python 3.10+**.

Optional editable install (or run directly via `python -m meeting_notepad`):

```bash
pip install -e .
```

Initialize the database and ingest the sample WebVTT transcript:

```bash
python -m meeting_notepad init --db meeting_notepad.db
python -m meeting_notepad ingest examples/sample_meeting.vtt --title "Q3 Desktop Release" --summarize --db meeting_notepad.db
```

List meetings, search with FTS5, and export to Markdown:

```bash
python -m meeting_notepad list --db meeting_notepad.db
python -m meeting_notepad search "SQLite FTS5" --db meeting_notepad.db
python -m meeting_notepad export-md 1 --output q3-release.md --db meeting_notepad.db
```

### 2. BYOK Summarization (Optional)

Run OpenAI or Gemini summarization using environment variables or explicit flags:

```bash
# OpenAI (or any OpenAI-compatible local server like Ollama)
export OPENAI_API_KEY="sk-..."
python -m meeting_notepad summarize 1 --provider openai --model gpt-4o-mini --db meeting_notepad.db

# Gemini
export GEMINI_API_KEY="AIza..."
python -m meeting_notepad summarize 1 --provider gemini --model gemini-2.5-flash --db meeting_notepad.db
```

### 3. Local Whisper Transcription (Optional)

`WhisperCLIWrapper` wraps local `whisper` or `faster-whisper` CLI binaries without hard dependencies:

```python
from meeting_notepad.transcriber import WhisperCLIWrapper

whisper = WhisperCLIWrapper(binary="whisper", model="base", language="en")
if whisper.is_available():
    doc = whisper.transcribe_audio("call_recording.wav", output_format="vtt")
```

### 4. Local REST API Server

Start the zero-dependency stdlib HTTP server:

```bash
python -m meeting_notepad serve --host 127.0.0.1 --port 8765 --db meeting_notepad.db
```

Or install optional FastAPI + Uvicorn (`pip install -e ".[api]"`) and run:

```bash
python -m meeting_notepad serve --backend fastapi --host 127.0.0.1 --port 8765
```

#### REST Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Health check and FTS5 status |
| `GET` | `/api/meetings` | List stored meetings |
| `POST` | `/api/meetings` | Ingest a transcript (`title`, `content`, `format`, `notes`, `auto_summarize`) |
| `GET` | `/api/meetings/{id}` | Retrieve full meeting, segments, summary, decisions, and action items |
| `DELETE` | `/api/meetings/{id}` | Delete a meeting and its indexed FTS5 rows |
| `POST` | `/api/meetings/{id}/summarize` | Re-run local or BYOK summarization |
| `GET` | `/api/meetings/{id}/export` | Export meeting as Markdown (`?raw=1` for `text/markdown`) |
| `GET` | `/api/search?q=...` | Full-text FTS5 search with highlighted snippets |
| `GET` | `/api/action-items` | List action items (filter by `meeting_id`, `status`) |
| `PATCH` | `/api/action-items/{id}` | Toggle action item status (`open` or `done`) |

### 5. Next.js Starter UI (`web/`)

In a separate terminal, start the Next.js App Router frontend:

```bash
cd web
npm install
npm run dev
```

Open `http://localhost:3000`. By default it connects to `http://127.0.0.1:8765` (override with `NEXT_PUBLIC_API_URL` in `web/.env.local`).

---

## Running Tests

Run the full zero-dependency unit and integration test suite:

```bash
python -m unittest discover -s tests -v
```

---

## License

MIT License — Copyright (c) 2026 Muhammad Naza Firmansyah. See [LICENSE](LICENSE).
