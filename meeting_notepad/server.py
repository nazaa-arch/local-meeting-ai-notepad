"""Stdlib REST API server (ThreadingHTTPServer) and optional FastAPI router."""

from __future__ import annotations

import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .demo import seed_demo_meetings
from .storage import MeetingStore
from .summarizer import summarize_meeting
from .transcriber import parse_transcript
from .ui_html import STUDIO_HTML

_MEETING_ID_RE = re.compile(r"^/api/meetings/(\d+)$")
_MEETING_SUMMARIZE_RE = re.compile(r"^/api/meetings/(\d+)/summarize$")
_MEETING_EXPORT_RE = re.compile(r"^/api/meetings/(\d+)/export$")
_ACTION_ITEM_RE = re.compile(r"^/api/action-items/(\d+)$")


class MeetingAPIHandler(BaseHTTPRequestHandler):
    """Zero-dependency HTTP request handler backed by MeetingStore."""

    server_version = "MeetingNotepadHTTP/0.1"

    @property
    def store(self) -> MeetingStore:
        return self.server.store  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:
        if getattr(self.server, "quiet", False):
            return
        super().log_message(format, *args)

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, status: int, text: str, content_type: str = "text/markdown; charset=utf-8") -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length_header = self.headers.get("Content-Length")
        if not length_header:
            return {}
        try:
            length = int(length_header)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header.") from exc
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("JSON request body must be an object.")
        return data

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)

        if path == "/":
            self._send_text(HTTPStatus.OK, STUDIO_HTML, content_type="text/html; charset=utf-8")
            return

        if path == "/health":
            self._send_json(
                HTTPStatus.OK,
                {"status": "ok", "fts5": self.store.fts5_enabled()},
            )
            return

        if path == "/api/demo/seed":
            force = bool(payload.get("force", False))
            created_ids = seed_demo_meetings(self.store, force=force)
            self._send_json(HTTPStatus.OK, {"created_ids": created_ids, "count": len(created_ids)})
            return

        if path == "/api/meetings":
            limit = int(query.get("limit", ["50"])[0])
            offset = int(query.get("offset", ["0"])[0])
            self._send_json(HTTPStatus.OK, {"meetings": self.store.list_meetings(limit=limit, offset=offset)})
            return

        if path == "/api/search":
            q = query.get("q", [""])[0]
            limit = int(query.get("limit", ["20"])[0])
            self._send_json(HTTPStatus.OK, {"query": q, "results": self.store.search(q, limit=limit)})
            return

        if path == "/api/action-items":
            meeting_id_raw = query.get("meeting_id", [None])[0]
            meeting_id = int(meeting_id_raw) if meeting_id_raw is not None else None
            status = query.get("status", [None])[0]
            self._send_json(
                HTTPStatus.OK,
                {"action_items": self.store.list_action_items(meeting_id=meeting_id, status=status)},
            )
            return

        match = _MEETING_ID_RE.match(path)
        if match:
            meeting_id = int(match.group(1))
            meeting = self.store.get_meeting(meeting_id)
            if meeting is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Meeting {meeting_id} not found."})
                return
            self._send_json(HTTPStatus.OK, meeting)
            return

        export_match = _MEETING_EXPORT_RE.match(path)
        if export_match:
            meeting_id = int(export_match.group(1))
            try:
                md = self.store.export_markdown(meeting_id)
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Meeting {meeting_id} not found."})
                return
            if query.get("raw", ["0"])[0] in {"1", "true"}:
                self._send_text(HTTPStatus.OK, md)
            else:
                self._send_json(HTTPStatus.OK, {"meeting_id": meeting_id, "markdown": md})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Route not found: {path}"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"

        try:
            payload = self._read_json_body()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON body: {exc}"})
            return

        if path == "/api/demo/seed":
            force = bool(payload.get("force", False))
            created_ids = seed_demo_meetings(self.store, force=force)
            self._send_json(HTTPStatus.OK, {"created_ids": created_ids, "count": len(created_ids)})
            return

        if path == "/api/meetings":
            content = str(payload.get("content") or "").strip()
            if not content:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Field 'content' is required."})
                return
            title = str(payload.get("title") or "Untitled Meeting").strip()
            fmt = payload.get("format")
            notes = str(payload.get("notes") or "")
            source_file = payload.get("source_file")

            try:
                doc = parse_transcript(content, fmt=fmt, source_path=source_file)
                summary = None
                if payload.get("auto_summarize", True):
                    summary = summarize_meeting(
                        doc,
                        title=title,
                        notes=notes,
                        provider=str(payload.get("provider") or "local"),
                        model=payload.get("model"),
                        api_key=payload.get("api_key"),
                        base_url=payload.get("base_url"),
                    )
                meeting_id = self.store.create_meeting(title=title, document=doc, notes=notes, summary=summary)
                record = self.store.get_meeting(meeting_id)
                self._send_json(HTTPStatus.CREATED, record)
            except (ValueError, RuntimeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        sum_match = _MEETING_SUMMARIZE_RE.match(path)
        if sum_match:
            meeting_id = int(sum_match.group(1))
            meeting = self.store.get_meeting(meeting_id)
            doc = self.store.get_transcript_document(meeting_id)
            if meeting is None or doc is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Meeting {meeting_id} not found."})
                return
            try:
                summary = summarize_meeting(
                    doc,
                    title=meeting["title"],
                    notes=meeting["notes"],
                    provider=str(payload.get("provider") or "local"),
                    model=payload.get("model"),
                    api_key=payload.get("api_key"),
                    base_url=payload.get("base_url"),
                )
                saved = self.store.save_summary(meeting_id, summary)
                self._send_json(HTTPStatus.OK, {"meeting_id": meeting_id, "summary": saved})
            except (ValueError, RuntimeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Route not found: {path}"})

    def do_PATCH(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"

        try:
            payload = self._read_json_body()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON body: {exc}"})
            return

        meeting_match = _MEETING_ID_RE.match(path)
        if meeting_match:
            meeting_id = int(meeting_match.group(1))
            notes = str(payload.get("notes") or "")
            updated = self.store.update_notes(meeting_id, notes)
            if updated is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Meeting {meeting_id} not found."})
                return
            self._send_json(HTTPStatus.OK, updated)
            return

        match = _ACTION_ITEM_RE.match(path)
        if not match:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Route not found: {path}"})
            return

        item_id = int(match.group(1))
        status = str(payload.get("status") or "").strip()
        try:
            updated = self.store.update_action_item_status(item_id, status)
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        if updated is None:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Action item {item_id} not found."})
            return
        self._send_json(HTTPStatus.OK, updated)

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        match = _MEETING_ID_RE.match(path)
        if not match:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Route not found: {path}"})
            return
        meeting_id = int(match.group(1))
        if not self.store.delete_meeting(meeting_id):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Meeting {meeting_id} not found."})
            return
        self._send_json(HTTPStatus.OK, {"deleted": True, "meeting_id": meeting_id})


class MeetingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer carrying a MeetingStore reference."""

    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        store: MeetingStore,
        quiet: bool = False,
    ) -> None:
        self.store = store
        self.quiet = quiet
        super().__init__(server_address, MeetingAPIHandler)


def create_http_server(
    store: MeetingStore,
    host: str = "127.0.0.1",
    port: int = 8765,
    quiet: bool = False,
) -> MeetingHTTPServer:
    """Create a configured stdlib HTTP API server."""
    store.initialize()
    return MeetingHTTPServer((host, port), store=store, quiet=quiet)


def run_server(
    db_path: str = "meeting_notepad.db",
    host: str = "127.0.0.1",
    port: int = 8765,
) -> None:
    """Run the blocking stdlib HTTP API server until Ctrl+C."""
    with MeetingStore(db_path) as store:
        server = create_http_server(store, host=host, port=port)
        print(f"Meeting AI Notepad API listening on http://{host}:{port} (db: {db_path})")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


def get_fastapi_router(store: MeetingStore) -> Any:
    """Build an optional FastAPI APIRouter when `fastapi` is installed."""
    try:
        from fastapi import APIRouter, HTTPException
        from pydantic import BaseModel
    except ImportError as exc:
        raise ImportError(
            "FastAPI is not installed. Install optional dependencies with `pip install .[api]` "
            "or use the built-in zero-dependency stdlib server."
        ) from exc

    router = APIRouter()

    class CreateMeetingRequest(BaseModel):
        title: str = "Untitled Meeting"
        content: str
        format: str | None = None
        notes: str = ""
        auto_summarize: bool = True
        provider: str = "local"
        model: str | None = None
        api_key: str | None = None
        base_url: str | None = None

    class SummarizeRequest(BaseModel):
        provider: str = "local"
        model: str | None = None
        api_key: str | None = None
        base_url: str | None = None

    class ActionItemPatch(BaseModel):
        status: str

    @router.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "fts5": store.fts5_enabled()}

    @router.get("/api/meetings")
    def list_meetings(limit: int = 50, offset: int = 0) -> dict[str, Any]:
        return {"meetings": store.list_meetings(limit=limit, offset=offset)}

    @router.post("/api/meetings", status_code=201)
    def create_meeting(body: CreateMeetingRequest) -> dict[str, Any]:
        doc = parse_transcript(body.content, fmt=body.format)
        summary = (
            summarize_meeting(
                doc,
                title=body.title,
                notes=body.notes,
                provider=body.provider,
                model=body.model,
                api_key=body.api_key,
                base_url=body.base_url,
            )
            if body.auto_summarize
            else None
        )
        meeting_id = store.create_meeting(title=body.title, document=doc, notes=body.notes, summary=summary)
        record = store.get_meeting(meeting_id)
        assert record is not None
        return record

    @router.get("/api/meetings/{meeting_id}")
    def get_meeting(meeting_id: int) -> dict[str, Any]:
        record = store.get_meeting(meeting_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        return record

    @router.post("/api/meetings/{meeting_id}/summarize")
    def summarize_existing(meeting_id: int, body: SummarizeRequest) -> dict[str, Any]:
        meeting = store.get_meeting(meeting_id)
        doc = store.get_transcript_document(meeting_id)
        if meeting is None or doc is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        summary = summarize_meeting(
            doc,
            title=meeting["title"],
            notes=meeting["notes"],
            provider=body.provider,
            model=body.model,
            api_key=body.api_key,
            base_url=body.base_url,
        )
        return {"meeting_id": meeting_id, "summary": store.save_summary(meeting_id, summary)}

    @router.get("/api/meetings/{meeting_id}/export")
    def export_meeting(meeting_id: int) -> dict[str, Any]:
        try:
            return {"meeting_id": meeting_id, "markdown": store.export_markdown(meeting_id)}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Meeting not found") from exc

    @router.delete("/api/meetings/{meeting_id}")
    def delete_meeting(meeting_id: int) -> dict[str, Any]:
        if not store.delete_meeting(meeting_id):
            raise HTTPException(status_code=404, detail="Meeting not found")
        return {"deleted": True, "meeting_id": meeting_id}

    @router.get("/api/search")
    def search(q: str = "", limit: int = 20) -> dict[str, Any]:
        return {"query": q, "results": store.search(q, limit=limit)}

    @router.get("/api/action-items")
    def list_actions(meeting_id: int | None = None, status: str | None = None) -> dict[str, Any]:
        return {"action_items": store.list_action_items(meeting_id=meeting_id, status=status)}

    @router.patch("/api/action-items/{item_id}")
    def patch_action(item_id: int, body: ActionItemPatch) -> dict[str, Any]:
        try:
            updated = store.update_action_item_status(item_id, body.status)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if updated is None:
            raise HTTPException(status_code=404, detail="Action item not found")
        return updated

    return router


def create_fastapi_app(db_path: str = "meeting_notepad.db") -> Any:
    """Create a FastAPI app configured with CORS and the MeetingStore router."""
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware

    app = FastAPI(title="Local Meeting AI Notepad API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    store = MeetingStore(db_path)
    store.initialize()
    app.include_router(get_fastapi_router(store))
    return app
