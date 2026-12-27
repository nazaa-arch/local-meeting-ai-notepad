# Changelog

All notable changes to **local-meeting-ai-notepad** are documented in this file.

## [1.0.0] - 2026-12-27 (`update`)

### Stable Release
- Promoted to stable `v1.0.0` release.

## [0.3.0] - 2026-12-24 (`update`)

### Added
- **Multi-Day Cross-Session SQLite FTS5 Search (`BM25` + Phrase/Prefix + Filters + Pagination):**
  - Exact quoted phrase search (`"checkout latency"`), prefix matching (`optim*`), and boolean `OR` support in `_sanitize_fts_query`.
  - Indexed filtering by `date_from`, `date_to`, `speaker`, `tag`, `session_type`, and `chunk_type` with weighted `bm25()` ranking, highlighted snippets, segment timestamps, and fast paginated `search_paginated()` responses (`total`, `has_more`, `query_ms`).
  - Automatic zero-downtime schema migration for pre-0.3.0 SQLite databases (`session_date`, `session_type`, `tags_json`, `source_hash`, normalized `meeting_tags` table, and upgraded FTS5 virtual table).
- **Automated Daily Performance & Action-Item Digest Generator (`meeting_notepad/digest.py`):**
  - Aggregates all sessions on a date or multi-day range into structured **JSON** and **Markdown** executive digests.
  - Includes recurring topics, deduplicated decisions, action items grouped by owner/status, aggregated speaker talk-time/turn stats, CTA & objection/friction signal frequencies, custom keyword tracking, and multi-day rollups.
- **Batch Transcript Ingestion (JSONL / SRT / VTT / JSON / TXT) & Multi-Format Export:**
  - Added newline-delimited JSON (`.jsonl` / `.ndjson`) parser for streaming Whisper/ASR outputs.
  - Added `ingest_files()` and `ingest_directory()` with SHA-256 content hashing, filename date inference (`YYYY-MM-DD`), incremental skip/update/re-index, and `rebuild_fts_index()`.
  - Added multi-format transcript export (`markdown`, `srt`, `vtt`, `jsonl`, `json`, `text`).
- **CLI, REST API, and MCP Upgrades:**
  - New CLI commands: `ingest-batch`, `digest`, `export`, and `reindex`, plus enhanced `ingest`, `list`, and `search` filters.
  - New HTTP endpoints: `GET /api/digest`, `POST /api/reindex`, filtered `GET /api/search` & `GET /api/meetings`, and multi-format `GET /api/meetings/{id}/export?format=...`.
  - New MCP tool `generate_daily_digest` and enhanced `search_meetings` / `list_meetings` with multi-day filters.
- **Scale Tests & Ruff CI:** Added `tests/test_expert_features.py` (including 1,200-line multi-day FTS5 latency benchmark) and enabled `ruff check` in GitHub Actions CI.

## [0.2.0] - 2026-12-19 (`update`)

### Added
- **1-Command Built-In Web Studio (`GET /`):** Zero-build, responsive, accessible HTML studio (`light dark` color scheme, drag-and-drop transcript upload, native `<dialog>` modal, keyboard shortcuts `/` & `n`, live scratchpad editing, and one-click Markdown copy/download).
- **`demo` CLI command & `POST /api/demo/seed`:** Instant 3-meeting bilingual demo seeder (`python -m meeting_notepad demo`).
- **JSON-RPC 2.0 stdio MCP Server (`python -m meeting_notepad mcp`):** Exposes `list_meetings`, `search_meetings`, `get_meeting_summary`, `list_open_action_items`, and `meeting://<id>/markdown` resources for Claude Desktop, Cursor, and Antigravity.
- **Speaker Talk-Time Analytics:** Automatic per-speaker duration, share percentage, turn count, and word count in `get_meeting()`, Studio UI, and Markdown exports.
- **`PATCH /api/meetings/{id}`:** Live manual notes editing with automatic FTS5 re-indexing.
- **Docker Support & Visual Showcase:** Added `Dockerfile`, `docker-compose.yml`, and `assets/preview.svg`.

## [0.1.1] - 2026-12-19 (`update`)

### Added
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) running `unittest` on Python 3.11 and 3.13.
- CI status, update, and MIT license badges in `README.md`.

## [0.1.0] - Sabtu, 19 Desember 2026 (19.14 WIB)

### Added
- Initial MVP implementation for **Local-First Private Meeting AI Notepad (`anarlog`-lite)**.
