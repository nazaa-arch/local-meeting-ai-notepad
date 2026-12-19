"""Command-line interface for Local Meeting AI Notepad."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .demo import seed_demo_meetings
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="meeting-notepad",
        description="Local-first, bot-free private meeting AI notepad.",
    )
    _add_db_argument(parser, is_root=True)
    subparsers = parser.add_subparsers(dest="command", required=True)

    # init
    init_p = subparsers.add_parser("init", help="Initialize the local SQLite + FTS5 database.")
    _add_db_argument(init_p)

    # ingest
    ingest_p = subparsers.add_parser(
        "ingest", help="Ingest a VTT, SRT, JSON, or plain-text transcript file."
    )
    ingest_p.add_argument("file", help="Path to transcript file (.vtt, .srt, .json, .txt)")
    ingest_p.add_argument("--title", help="Meeting title (defaults to filename stem)")
    ingest_p.add_argument(
        "--format",
        choices=["vtt", "srt", "json", "text"],
        help="Explicit transcript format override",
    )
    ingest_p.add_argument("--notes", default="", help="Optional manual meeting notes")
    ingest_p.add_argument("--notes-file", help="Path to a text/markdown file with manual notes")
    ingest_p.add_argument(
        "--summarize",
        action="store_true",
        help="Run local extractive summarization immediately after ingestion",
    )
    ingest_p.add_argument("--json", action="store_true", help="Output result as JSON")
    _add_db_argument(ingest_p)

    # list
    list_p = subparsers.add_parser("list", help="List stored meetings.")
    list_p.add_argument("--limit", type=int, default=50, help="Maximum meetings to display")
    list_p.add_argument("--json", action="store_true", help="Output list as JSON")
    _add_db_argument(list_p)

    # search
    search_p = subparsers.add_parser("search", help="Full-text search across transcripts and notes.")
    search_p.add_argument("query", help="Search query string")
    search_p.add_argument("--limit", type=int, default=20, help="Maximum search hits")
    search_p.add_argument("--json", action="store_true", help="Output hits as JSON")
    _add_db_argument(search_p)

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

    # export-md
    export_p = subparsers.add_parser("export-md", help="Export a meeting and its summary to Markdown.")
    export_p.add_argument("meeting_id", type=int, help="Meeting ID to export")
    export_p.add_argument("-o", "--output", help="Write Markdown to file instead of stdout")
    _add_db_argument(export_p)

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
            meeting_id = store.create_meeting(title=title, document=doc, notes=notes, summary=summary)
            record = store.get_meeting(meeting_id)

        if args.json:
            print(json.dumps(record, indent=2, ensure_ascii=False))
        else:
            print(
                f"Ingested meeting #{meeting_id}: '{title}' "
                f"({len(doc.segments)} segments, format={doc.format})"
            )
        return 0

    if args.command == "list":
        with MeetingStore(db_path) as store:
            meetings = store.list_meetings(limit=args.limit)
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
                f"[{m['id']}] {m['title']} | {dur} | {m['segment_count']} segments | "
                f"{m['open_action_items']} open actions | {summary_tag}"
            )
        return 0

    if args.command == "search":
        with MeetingStore(db_path) as store:
            hits = store.search(args.query, limit=args.limit)
        if args.json:
            print(json.dumps(hits, indent=2, ensure_ascii=False))
            return 0
        if not hits:
            print(f"No matches found for '{args.query}'.")
            return 0
        for hit in hits:
            speaker = f" ({hit['speaker']})" if hit["speaker"] else ""
            print(f"[Meeting #{hit['meeting_id']} - {hit['title']}{speaker}] {hit['snippet']}")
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

    if args.command == "export-md":
        with MeetingStore(db_path) as store:
            try:
                md = store.export_markdown(args.meeting_id)
            except KeyError:
                print(f"Error: Meeting #{args.meeting_id} not found.", file=sys.stderr)
                return 1
        if args.output:
            Path(args.output).write_text(md, encoding="utf-8")
            print(f"Exported Meeting #{args.meeting_id} to {args.output}")
        else:
            print(md)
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
