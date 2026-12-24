"""Command-line interface for Local Meeting AI Notepad."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .demo import seed_demo_meetings
from .digest import generate_daily_digest, render_digest_markdown
from .mcp_server import MeetingMCPServer
from .server import create_fastapi_app, run_server
from .storage import MeetingStore
from .summarizer import summarize_meeting
from .transcriber import format_timestamp, load_transcript_file

DEFAULT_DB_PATH = "meeting_notepad.db"


def _add_db_argument(parser: argparse.ArgumentParser, is_root: bool = False) -> None:
    kwargs: dict[str, object] = {
        "help": f"Path to SQLite database file (default: {DEFAULT_DB_PATH})",
    }
    if is_root:
        kwargs["default"] = DEFAULT_DB_PATH
    else:
        kwargs["default"] = argparse.SUPPRESS
    parser.add_argument("--db", **kwargs)  # type: ignore[arg-type]


def _parse_csv_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="meeting-notepad",
        description="Local-first, bot-free private meeting & live-session AI notepad.",
    )
    _add_db_argument(parser, is_root=True)
    subparsers = parser.add_subparsers(dest="command", required=True)

    # init
    init_p = subparsers.add_parser("init", help="Initialize the local SQLite + FTS5 database.")
    _add_db_argument(init_p)

    # ingest
    ingest_p = subparsers.add_parser(
        "ingest", help="Ingest a VTT, SRT, JSONL, JSON, or plain-text transcript file."
    )
    ingest_p.add_argument("file", help="Path to transcript file (.vtt, .srt, .jsonl, .json, .txt)")
    ingest_p.add_argument("--title", help="Meeting title (defaults to filename stem)")
    ingest_p.add_argument(
        "--format",
        choices=["vtt", "srt", "jsonl", "json", "text"],
        help="Explicit transcript format override",
    )
    ingest_p.add_argument("--date", help="Session date (YYYY-MM-DD)")
    ingest_p.add_argument(
        "--session-type",
        default="meeting",
        help="Session category (e.g., meeting, live-session, standup, sales-call)",
    )
    ingest_p.add_argument("--tags", help="Comma-separated session tags (e.g., product,q4)")
    ingest_p.add_argument("--notes", default="", help="Optional manual meeting notes")
    ingest_p.add_argument("--notes-file", help="Path to a text/markdown file with manual notes")
    ingest_p.add_argument(
        "--summarize",
        action="store_true",
        help="Run local extractive summarization immediately after ingestion",
    )
    ingest_p.add_argument("--json", action="store_true", help="Output result as JSON")
    _add_db_argument(ingest_p)

    # ingest-batch
    batch_p = subparsers.add_parser(
        "ingest-batch",
        help="Batch-ingest a directory or list of transcript files with incremental re-indexing.",
    )
    batch_p.add_argument("paths", nargs="+", help="Directory or file path(s) to ingest")
    batch_p.add_argument("--recursive", action="store_true", help="Recurse into subdirectories")
    batch_p.add_argument("--session-type", default="meeting", help="Session type for ingested items")
    batch_p.add_argument("--tags", help="Comma-separated tags to attach to ingested sessions")
    batch_p.add_argument("--date", help="Fallback session date (YYYY-MM-DD) when filename lacks a date")
    batch_p.add_argument("--no-summarize", action="store_true", help="Skip local auto-summarization")
    batch_p.add_argument("--force", action="store_true", help="Re-ingest files even if hash is unchanged")
    batch_p.add_argument("--json", action="store_true", help="Output batch report as JSON")
    _add_db_argument(batch_p)

    # list
    list_p = subparsers.add_parser("list", help="List stored meetings.")
    list_p.add_argument("--limit", type=int, default=50, help="Maximum meetings to display")
    list_p.add_argument("--date-from", help="Filter sessions on or after YYYY-MM-DD")
    list_p.add_argument("--date-to", help="Filter sessions on or before YYYY-MM-DD")
    list_p.add_argument("--session-type", help="Filter by session type")
    list_p.add_argument("--tag", help="Filter by tag")
    list_p.add_argument("--json", action="store_true", help="Output list as JSON")
    _add_db_argument(list_p)

    # search
    search_p = subparsers.add_parser(
        "search",
        help="Multi-day cross-session SQLite FTS5 BM25 search with filters & pagination.",
    )
    search_p.add_argument("query", help="Search query (supports quoted phrases, prefix*, and OR)")
    search_p.add_argument("--limit", type=int, default=20, help="Maximum search hits per page")
    search_p.add_argument("--offset", type=int, default=0, help="Pagination offset")
    search_p.add_argument("--date-from", help="Filter sessions on or after YYYY-MM-DD")
    search_p.add_argument("--date-to", help="Filter sessions on or before YYYY-MM-DD")
    search_p.add_argument("--speaker", help="Filter hits by speaker name")
    search_p.add_argument("--tag", help="Filter hits by session tag")
    search_p.add_argument("--session-type", help="Filter hits by session type")
    search_p.add_argument(
        "--chunk-type",
        choices=["segment", "meeting", "summary"],
        help="Restrict search to a specific chunk type",
    )
    search_p.add_argument("--json", action="store_true", help="Output paginated search response as JSON")
    _add_db_argument(search_p)

    # digest
    digest_p = subparsers.add_parser(
        "digest",
        help="Generate an automated daily or multi-day executive performance & action-item digest.",
    )
    digest_p.add_argument("--date", help="Single target date (YYYY-MM-DD)")
    digest_p.add_argument("--date-from", help="Start date for multi-day digest (YYYY-MM-DD)")
    digest_p.add_argument("--date-to", help="End date for multi-day digest (YYYY-MM-DD)")
    digest_p.add_argument("--session-type", help="Optional session type filter")
    digest_p.add_argument("--tag", help="Optional tag filter")
    digest_p.add_argument("--keywords", help="Comma-separated custom keywords to track")
    digest_p.add_argument(
        "--format",
        choices=["markdown", "json"],
        default="markdown",
        help="Output format (default: markdown)",
    )
    digest_p.add_argument("-o", "--output", help="Write digest to file instead of stdout")
    _add_db_argument(digest_p)

    # summarize
    sum_p = subparsers.add_parser(
        "summarize", help="Generate and store a summary using local NLP or a BYOK provider."
    )
    sum_p.add_argument("meeting_id", type=int, help="Meeting ID to summarize")
    sum_p.add_argument(
        "--provider",
        choices=["local", "openai", "gemini"],
        default="local",
        help="Summarization backend (default: local)",
    )
    sum_p.add_argument("--model", help="Optional model override for BYOK provider")
    sum_p.add_argument("--api-key", help="BYOK API key (or use OPENAI_API_KEY / GEMINI_API_KEY)")
    sum_p.add_argument("--base-url", help="Custom OpenAI-compatible base URL (e.g., Ollama)")
    sum_p.add_argument("--json", action="store_true", help="Output summary as JSON")
    _add_db_argument(sum_p)

    # export-md (kept for backwards compatibility)
    export_p = subparsers.add_parser("export-md", help="Export a meeting and its summary to Markdown.")
    export_p.add_argument("meeting_id", type=int, help="Meeting ID to export")
    export_p.add_argument("-o", "--output", help="Write Markdown to file instead of stdout")
    _add_db_argument(export_p)

    # export (multi-format)
    export_any_p = subparsers.add_parser(
        "export",
        help="Export a meeting transcript to markdown, srt, vtt, jsonl, json, or text.",
    )
    export_any_p.add_argument("meeting_id", type=int, help="Meeting ID to export")
    export_any_p.add_argument(
        "--format",
        choices=["markdown", "srt", "vtt", "jsonl", "json", "text"],
        default="markdown",
        help="Target export format (default: markdown)",
    )
    export_any_p.add_argument("-o", "--output", help="Write output to file instead of stdout")
    _add_db_argument(export_any_p)

    # reindex
    reindex_p = subparsers.add_parser("reindex", help="Rebuild the SQLite FTS5 search index.")
    reindex_p.add_argument("--json", action="store_true", help="Output reindex stats as JSON")
    _add_db_argument(reindex_p)

    # serve
    serve_p = subparsers.add_parser("serve", help="Start the local REST API + built-in Web Studio server.")
    serve_p.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    serve_p.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    serve_p.add_argument(
        "--backend",
        choices=["stdlib", "fastapi"],
        default="stdlib",
        help="HTTP server backend (default: stdlib)",
    )
    serve_p.add_argument(
        "--seed-demo",
        action="store_true",
        help="Seed sample meetings if the database is empty before serving",
    )
    _add_db_argument(serve_p)

    # demo
    demo_p = subparsers.add_parser(
        "demo",
        help="Seed sample meetings and launch the built-in local Web Studio in 1 command.",
    )
    demo_p.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    demo_p.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    demo_p.add_argument("--seed-only", action="store_true", help="Seed demo meetings and exit without starting server")
    _add_db_argument(demo_p)

    # mcp
    mcp_p = subparsers.add_parser(
        "mcp",
        help="Run the JSON-RPC 2.0 stdio MCP server for Claude Desktop, Cursor, or Antigravity.",
    )
    _add_db_argument(mcp_p)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    db_path = getattr(args, "db", DEFAULT_DB_PATH)

    if args.command == "init":
        with MeetingStore(db_path) as store:
            fts = store.fts5_enabled()
        print(f"Initialized database at {Path(db_path).resolve()} (FTS5 enabled: {fts})")
        return 0

    if args.command == "ingest":
        file_path = Path(args.file)
        doc = load_transcript_file(file_path, fmt=args.format)
        title = args.title or file_path.stem.replace("_", " ").replace("-", " ").title()
        notes = args.notes
        if args.notes_file:
            notes = Path(args.notes_file).read_text(encoding="utf-8")

        summary = (
            summarize_meeting(doc, title=title, notes=notes, provider="local")
            if args.summarize
            else None
        )
        with MeetingStore(db_path) as store:
            meeting_id = store.create_meeting(
                title=title,
                document=doc,
                notes=notes,
                summary=summary,
                session_date=args.date,
                session_type=args.session_type,
                tags=_parse_csv_list(args.tags),
            )
            record = store.get_meeting(meeting_id)

        if args.json:
            print(json.dumps(record, indent=2, ensure_ascii=False))
        else:
            print(
                f"Ingested meeting #{meeting_id}: '{title}' "
                f"({len(doc.segments)} segments, format={doc.format})"
            )
        return 0

    if args.command == "ingest-batch":
        tags = _parse_csv_list(args.tags)
        with MeetingStore(db_path) as store:
            if len(args.paths) == 1 and Path(args.paths[0]).is_dir():
                report = store.ingest_directory(
                    args.paths[0],
                    recursive=args.recursive,
                    session_type=args.session_type,
                    tags=tags,
                    auto_summarize=not args.no_summarize,
                    force=args.force,
                    default_date=args.date,
                )
            else:
                file_list: list[Path] = []
                for raw in args.paths:
                    p = Path(raw)
                    if p.is_dir():
                        iterator = p.rglob("*") if args.recursive else p.glob("*")
                        file_list.extend(sorted(x for x in iterator if x.is_file()))
                    else:
                        file_list.append(p)
                report = store.ingest_files(
                    file_list,
                    session_type=args.session_type,
                    tags=tags,
                    auto_summarize=not args.no_summarize,
                    force=args.force,
                    default_date=args.date,
                )

        if args.json:
            print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(
                f"Batch ingest complete in {report.duration_ms}ms: "
                f"{report.ingested} ingested, {report.updated} updated, "
                f"{report.skipped} skipped, {report.failed} failed"
            )
        return 0 if report.failed == 0 else 1

    if args.command == "list":
        with MeetingStore(db_path) as store:
            meetings = store.list_meetings(
                limit=args.limit,
                date_from=args.date_from,
                date_to=args.date_to,
                session_type=args.session_type,
                tag=args.tag,
            )
        if args.json:
            print(json.dumps(meetings, indent=2, ensure_ascii=False))
            return 0
        if not meetings:
            print("No meetings stored yet.")
            return 0
        for m in meetings:
            summary_tag = "summarized" if m["has_summary"] else "raw"
            dur = format_timestamp(m["duration_seconds"])
            print(
                f"[{m['id']}] {m['session_date']} | {m['title']} ({m['session_type']}) | "
                f"{dur} | {m['segment_count']} segments | {m['open_action_items']} open actions | {summary_tag}"
            )
        return 0

    if args.command == "search":
        with MeetingStore(db_path) as store:
            page = store.search_paginated(
                args.query,
                limit=args.limit,
                offset=args.offset,
                date_from=args.date_from,
                date_to=args.date_to,
                speaker=args.speaker,
                tag=args.tag,
                session_type=args.session_type,
                chunk_type=args.chunk_type,
            )
        if args.json:
            print(json.dumps(page, indent=2, ensure_ascii=False))
            return 0
        hits = page["results"]
        if not hits:
            print(f"No matches found for '{args.query}'.")
            return 0
        print(
            f"Found {page['total']} matches in {page['query_ms']}ms "
            f"(showing {len(hits)} from offset {page['offset']}):"
        )
        for hit in hits:
            speaker = f" ({hit['speaker']})" if hit["speaker"] else ""
            ts = f" @{hit['timestamp_label']}" if hit["chunk_type"] == "segment" else ""
            print(
                f"[Meeting #{hit['meeting_id']} | {hit['session_date']} | {hit['title']}{speaker}{ts}] "
                f"{hit['snippet']}"
            )
        return 0

    if args.command == "digest":
        with MeetingStore(db_path) as store:
            digest = generate_daily_digest(
                store,
                date=args.date,
                date_from=args.date_from,
                date_to=args.date_to,
                session_type=args.session_type,
                tag=args.tag,
                track_keywords=_parse_csv_list(args.keywords),
            )
        rendered = (
            json.dumps(digest.to_dict(), indent=2, ensure_ascii=False)
            if args.format == "json"
            else render_digest_markdown(digest)
        )
        if args.output:
            Path(args.output).write_text(rendered, encoding="utf-8")
            print(f"Wrote digest ({args.format}) to {args.output}")
        else:
            print(rendered)
        return 0

    if args.command == "summarize":
        with MeetingStore(db_path) as store:
            meeting = store.get_meeting(args.meeting_id)
            doc = store.get_transcript_document(args.meeting_id)
            if meeting is None or doc is None:
                print(f"Error: Meeting #{args.meeting_id} not found.", file=sys.stderr)
                return 1
            summary = summarize_meeting(
                doc,
                title=meeting["title"],
                notes=meeting["notes"],
                provider=args.provider,
                model=args.model,
                api_key=args.api_key,
                base_url=args.base_url,
            )
            saved = store.save_summary(args.meeting_id, summary)

        if args.json:
            print(json.dumps(saved, indent=2, ensure_ascii=False))
        else:
            print(f"Summary for Meeting #{args.meeting_id} ({saved['provider']}/{saved['model']}):")
            print(f"\n{saved['executive_summary']}\n")
            if saved["decisions"]:
                print("Decisions:")
                for dec in saved["decisions"]:
                    print(f"  - {dec}")
            if saved["action_items"]:
                print("Action Items:")
                for item in saved["action_items"]:
                    due = f" (due {item['due_date']})" if item.get("due_date") else ""
                    print(f"  - [{item['owner']}] {item['task']}{due}")
        return 0

    if args.command in {"export-md", "export"}:
        fmt = "markdown" if args.command == "export-md" else args.format
        with MeetingStore(db_path) as store:
            try:
                content = store.export_transcript(args.meeting_id, fmt=fmt)
            except KeyError:
                print(f"Error: Meeting #{args.meeting_id} not found.", file=sys.stderr)
                return 1
        if args.output:
            Path(args.output).write_text(content, encoding="utf-8")
            print(f"Exported Meeting #{args.meeting_id} ({fmt}) to {args.output}")
        else:
            print(content)
        return 0

    if args.command == "reindex":
        with MeetingStore(db_path) as store:
            stats = store.rebuild_fts_index()
        if args.json:
            print(json.dumps(stats, indent=2, ensure_ascii=False))
        else:
            print(
                f"Rebuilt FTS5 index: {stats['meetings_indexed']} meetings, "
                f"{stats['segments_indexed']} segments"
            )
        return 0

    if args.command == "serve":
        if getattr(args, "seed_demo", False):
            with MeetingStore(db_path) as store:
                seed_demo_meetings(store)
        if args.backend == "fastapi":
            try:
                import uvicorn
            except ImportError:
                print(
                    "FastAPI/uvicorn not installed. Run `pip install .[api]` or use `--backend stdlib`.",
                    file=sys.stderr,
                )
                return 1
            app = create_fastapi_app(db_path=db_path)
            uvicorn.run(app, host=args.host, port=args.port)
            return 0
        run_server(db_path=db_path, host=args.host, port=args.port)
        return 0

    if args.command == "demo":
        with MeetingStore(db_path) as store:
            created = seed_demo_meetings(store)
        if created:
            print(f"Seeded {len(created)} demo meetings into {Path(db_path).resolve()}")
        else:
            print(f"Database already has meetings at {Path(db_path).resolve()}")
        if args.seed_only:
            return 0
        print(f"Open Local Meeting Studio at http://{args.host}:{args.port}/")
        run_server(db_path=db_path, host=args.host, port=args.port)
        return 0

    if args.command == "mcp":
        with MeetingStore(db_path) as store:
            MeetingMCPServer(store).serve_stdio()
        return 0

    return 1
