"""Zero-dependency JSON-RPC 2.0 stdio MCP server for Local Meeting AI Notepad."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from .digest import generate_daily_digest, render_digest_markdown
from .storage import MeetingStore

PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_meetings",
        "description": "List stored local meetings ordered newest first, with optional date/type/tag filters.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                "date_from": {"type": "string", "description": "Optional start date (YYYY-MM-DD)"},
                "date_to": {"type": "string", "description": "Optional end date (YYYY-MM-DD)"},
                "session_type": {"type": "string", "description": "Optional session type filter"},
                "tag": {"type": "string", "description": "Optional tag filter"},
            },
        },
    },
    {
        "name": "search_meetings",
        "description": (
            "Multi-day cross-session SQLite FTS5 BM25 search across local transcripts, notes, and summaries "
            "with phrase/prefix matching and date/speaker/tag/session_type filters."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keywords, prefix (optim*), or exact phrase"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                "offset": {"type": "integer", "minimum": 0, "default": 0},
                "date_from": {"type": "string", "description": "Filter sessions on or after YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "Filter sessions on or before YYYY-MM-DD"},
                "speaker": {"type": "string", "description": "Filter by speaker name"},
                "tag": {"type": "string", "description": "Filter by session tag"},
                "session_type": {"type": "string", "description": "Filter by session type"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_meeting_summary",
        "description": "Retrieve full meeting details, executive summary, speaker talk-time stats, decisions, and action items.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "meeting_id": {"type": "integer", "description": "Numeric meeting ID"},
            },
            "required": ["meeting_id"],
        },
    },
    {
        "name": "list_open_action_items",
        "description": "List open action items across all local meetings or for a specific meeting.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "meeting_id": {"type": "integer", "description": "Optional meeting ID filter"},
            },
        },
    },
    {
        "name": "generate_daily_digest",
        "description": (
            "Aggregate all sessions on a date or date range into an executive performance & action-item digest "
            "(topics, decisions, action items, CTA/objection frequencies, and speaker stats)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "Single date (YYYY-MM-DD)"},
                "date_from": {"type": "string", "description": "Range start date (YYYY-MM-DD)"},
                "date_to": {"type": "string", "description": "Range end date (YYYY-MM-DD)"},
                "session_type": {"type": "string", "description": "Optional session type filter"},
                "tag": {"type": "string", "description": "Optional tag filter"},
                "keywords": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional custom keywords to track",
                },
                "format": {"type": "string", "enum": ["json", "markdown"], "default": "json"},
            },
        },
    },
]


class MeetingMCPServer:
    """Expose local SQLite FTS5 meeting records to MCP clients over stdio."""

    def __init__(self, store: MeetingStore) -> None:
        self.store = store
        self.store.initialize()

    def handle_request(self, request: dict[str, Any]) -> dict[str, Any] | None:
        req_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params") or {}

        if method == "notifications/initialized":
            return None

        if method == "initialize":
            return self._ok(
                req_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "serverInfo": {"name": "local-meeting-ai-notepad", "version": "0.3.0"},
                    "capabilities": {"tools": {}, "resources": {}},
                },
            )

        if method == "tools/list":
            return self._ok(req_id, {"tools": TOOLS})

        if method == "tools/call":
            return self._handle_tool_call(req_id, params)

        if method == "resources/list":
            meetings = self.store.list_meetings(limit=50)
            resources = [
                {
                    "uri": f"meeting://{m['id']}/markdown",
                    "name": m["title"],
                    "mimeType": "text/markdown",
                    "description": f"Markdown export for meeting #{m['id']} ({m['segment_count']} segments)",
                }
                for m in meetings
            ]
            return self._ok(req_id, {"resources": resources})

        if method == "resources/read":
            uri = str(params.get("uri") or "")
            if uri.startswith("meeting://") and uri.endswith("/markdown"):
                raw_id = uri.removeprefix("meeting://").removesuffix("/markdown")
                if raw_id.isdigit():
                    try:
                        md = self.store.export_markdown(int(raw_id))
                        return self._ok(
                            req_id,
                            {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": md}]},
                        )
                    except KeyError:
                        return self._err(req_id, -32004, f"Meeting not found for URI: {uri}")
            return self._err(req_id, -32602, f"Unsupported resource URI: {uri}")

        return self._err(req_id, -32601, f"Method not found: {method}")

    def _handle_tool_call(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        args = params.get("arguments") or {}

        if name == "list_meetings":
            limit = int(args.get("limit", 20))
            payload: Any = {
                "meetings": self.store.list_meetings(
                    limit=limit,
                    date_from=args.get("date_from"),
                    date_to=args.get("date_to"),
                    session_type=args.get("session_type"),
                    tag=args.get("tag"),
                )
            }
        elif name == "search_meetings":
            query = str(args.get("query") or "").strip()
            if not query:
                return self._err(req_id, -32602, "Argument 'query' is required.")
            payload = self.store.search_paginated(
                query=query,
                limit=int(args.get("limit", 10)),
                offset=int(args.get("offset", 0)),
                date_from=args.get("date_from"),
                date_to=args.get("date_to"),
                speaker=args.get("speaker"),
                tag=args.get("tag"),
                session_type=args.get("session_type"),
            )
        elif name == "get_meeting_summary":
            if "meeting_id" not in args:
                return self._err(req_id, -32602, "Argument 'meeting_id' is required.")
            meeting = self.store.get_meeting(int(args["meeting_id"]))
            if meeting is None:
                return self._err(req_id, -32004, f"Meeting {args['meeting_id']} not found.")
            payload = meeting
        elif name == "list_open_action_items":
            mid = int(args["meeting_id"]) if args.get("meeting_id") is not None else None
            payload = {"action_items": self.store.list_action_items(meeting_id=mid, status="open")}
        elif name == "generate_daily_digest":
            digest = generate_daily_digest(
                self.store,
                date=args.get("date"),
                date_from=args.get("date_from"),
                date_to=args.get("date_to"),
                session_type=args.get("session_type"),
                tag=args.get("tag"),
                track_keywords=args.get("keywords"),
            )
            if str(args.get("format") or "json").lower() == "markdown":
                return self._ok(
                    req_id,
                    {
                        "content": [{"type": "text", "text": render_digest_markdown(digest)}],
                        "isError": False,
                    },
                )
            payload = digest.to_dict()
        else:
            return self._err(req_id, -32601, f"Unknown tool: {name}")

        return self._ok(
            req_id,
            {
                "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
                "isError": False,
            },
        )

    @staticmethod
    def _ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _err(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    def serve_stdio(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout
        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                resp = self._err(None, -32700, f"Parse error: {exc}")
                out_stream.write(json.dumps(resp) + "\n")
                out_stream.flush()
                continue
            resp = self.handle_request(req)
            if resp is not None:
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()
