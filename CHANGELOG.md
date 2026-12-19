# Changelog

All notable changes to **local-meeting-ai-notepad** are documented in this file.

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
