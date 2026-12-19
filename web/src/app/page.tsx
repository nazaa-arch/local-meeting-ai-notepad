"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import type {
  MeetingDetail,
  MeetingListItem,
  SearchHit,
  SummaryProvider,
} from "@/lib/types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://127.0.0.1:8765";

function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  return [hrs, mins, secs].map((n) => String(n).padStart(2, "0")).join(":");
}

export default function NotepadPage() {
  const [meetings, setMeetings] = useState<MeetingListItem[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [activeMeeting, setActiveMeeting] = useState<MeetingDetail | null>(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [searchHits, setSearchHits] = useState<SearchHit[] | null>(null);

  const [showIngest, setShowIngest] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newContent, setNewContent] = useState("");
  const [newNotes, setNewNotes] = useState("");

  const [provider, setProvider] = useState<SummaryProvider>("local");
  const [apiKey, setApiKey] = useState("");
  const [modelName, setModelName] = useState("");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadMeetings = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/meetings`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const items: MeetingListItem[] = data.meetings || [];
      setMeetings(items);
      if (items.length > 0 && selectedId === null) {
        setSelectedId(items[0].id);
      }
      setError(null);
    } catch (err) {
      setError(
        `Unable to reach local API at ${API_BASE}. Run "meeting-notepad serve" first. (${
          err instanceof Error ? err.message : String(err)
        })`
      );
    }
  }, [selectedId]);

  const loadMeetingDetail = useCallback(async (id: number) => {
    try {
      const res = await fetch(`${API_BASE}/api/meetings/${id}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const detail: MeetingDetail = await res.json();
      setActiveMeeting(detail);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    loadMeetings();
  }, [loadMeetings]);

  useEffect(() => {
    if (selectedId !== null) {
      loadMeetingDetail(selectedId);
    }
  }, [selectedId, loadMeetingDetail]);

  async function handleSearch(e: FormEvent) {
    e.preventDefault();
    const trimmed = searchQuery.trim();
    if (!trimmed) {
      setSearchHits(null);
      return;
    }
    try {
      const res = await fetch(
        `${API_BASE}/api/search?q=${encodeURIComponent(trimmed)}`
      );
      const data = await res.json();
      setSearchHits(data.results || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleIngest(e: FormEvent) {
    e.preventDefault();
    if (!newContent.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/meetings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: newTitle.trim() || "Untitled Meeting",
          content: newContent,
          notes: newNotes,
          auto_summarize: true,
          provider: "local",
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      setNewTitle("");
      setNewContent("");
      setNewNotes("");
      setShowIngest(false);
      await loadMeetings();
      setSelectedId(data.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  async function handleSummarize() {
    if (!activeMeeting) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(
        `${API_BASE}/api/meetings/${activeMeeting.id}/summarize`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            provider,
            model: modelName.trim() || null,
            api_key: provider === "local" ? null : apiKey.trim() || null,
          }),
        }
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      await loadMeetingDetail(activeMeeting.id);
      await loadMeetings();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  async function toggleActionItem(itemId: number, currentStatus: "open" | "done") {
    const nextStatus = currentStatus === "done" ? "open" : "done";
    try {
      const res = await fetch(`${API_BASE}/api/action-items/${itemId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: nextStatus }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      if (activeMeeting) {
        await loadMeetingDetail(activeMeeting.id);
        await loadMeetings();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleExportMarkdown() {
    if (!activeMeeting) return;
    const res = await fetch(
      `${API_BASE}/api/meetings/${activeMeeting.id}/export`
    );
    const data = await res.json();
    const blob = new Blob([data.markdown || ""], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${activeMeeting.title.toLowerCase().replace(/\s+/g, "-")}.md`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-row">
          <h1 className="brand-title">Meeting AI Notepad</h1>
          <span className="privacy-pill">Local • Bot-Free</span>
        </div>

        <button
          className="btn btn-primary"
          type="button"
          onClick={() => setShowIngest((v) => !v)}
        >
          {showIngest ? "Close Ingest" : "+ Ingest Transcript"}
        </button>

        <form onSubmit={handleSearch} style={{ display: "flex", gap: 8 }}>
          <input
            className="input"
            placeholder="FTS5 search transcripts..."
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              if (!e.target.value.trim()) setSearchHits(null);
            }}
          />
          <button className="btn" type="submit">
            Go
          </button>
        </form>

        {searchHits !== null && (
          <div className="panel" style={{ padding: 12 }}>
            <div className="muted" style={{ marginBottom: 8 }}>
              {searchHits.length} FTS5 match(es)
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {searchHits.map((hit, idx) => (
                <button
                  key={`${hit.meeting_id}-${idx}`}
                  type="button"
                  className="meeting-card"
                  onClick={() => setSelectedId(hit.meeting_id)}
                >
                  <div className="meeting-card-title">{hit.title}</div>
                  <div className="muted" style={{ fontSize: "0.78rem" }}>
                    {hit.speaker ? `${hit.speaker}: ` : ""}
                    {hit.snippet}
                  </div>
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="meeting-list">
          {meetings.map((m) => (
            <button
              key={m.id}
              type="button"
              className={`meeting-card ${m.id === selectedId ? "active" : ""}`}
              onClick={() => setSelectedId(m.id)}
            >
              <div className="meeting-card-title">{m.title}</div>
              <div className="meeting-card-meta">
                <span>{formatDuration(m.duration_seconds)}</span>
                <span>{m.segment_count} segs</span>
                <span>{m.open_action_items} open</span>
              </div>
            </button>
          ))}
        </div>
      </aside>

      <main className="main-pane">
        {error && <div className="error-banner">{error}</div>}

        {showIngest && (
          <form className="panel" onSubmit={handleIngest}>
            <h2>Ingest Local Transcript (VTT / SRT / JSON / Text)</h2>
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <input
                className="input"
                placeholder="Meeting title (e.g., Q3 Architecture Review)"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
              />
              <textarea
                className="textarea"
                rows={7}
                placeholder="Paste WebVTT, SRT, JSON segments, or timestamped notes..."
                value={newContent}
                onChange={(e) => setNewContent(e.target.value)}
                required
              />
              <textarea
                className="textarea"
                rows={2}
                placeholder="Optional manual scratchpad notes..."
                value={newNotes}
                onChange={(e) => setNewNotes(e.target.value)}
              />
              <div>
                <button className="btn btn-primary" type="submit" disabled={loading}>
                  {loading ? "Saving..." : "Save & Summarize Locally"}
                </button>
              </div>
            </div>
          </form>
        )}

        {!activeMeeting ? (
          <div className="panel">
            <h2>Welcome to Local Meeting AI Notepad</h2>
            <p className="muted">
              Select a meeting from the sidebar or ingest a VTT/SRT/text transcript.
              All records live inside your local SQLite FTS5 database—no cloud bots
              required.
            </p>
          </div>
        ) : (
          <>
            <header className="header-bar">
              <div>
                <h2 className="header-title">{activeMeeting.title}</h2>
                <div className="muted">
                  Duration {formatDuration(activeMeeting.duration_seconds)} •{" "}
                  Format: {activeMeeting.transcript_format.toUpperCase()} •{" "}
                  Participants:{" "}
                  {activeMeeting.participants.length > 0
                    ? activeMeeting.participants.join(", ")
                    : "Unlabeled"}
                </div>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button className="btn" type="button" onClick={handleExportMarkdown}>
                  Export .md
                </button>
              </div>
            </header>

            <section className="panel">
              <div
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 12,
                  marginBottom: 12,
                }}
              >
                <h2 style={{ margin: 0 }}>
                  Summary{" "}
                  {activeMeeting.summary && (
                    <span className="muted">
                      ({activeMeeting.summary.provider}/{activeMeeting.summary.model})
                    </span>
                  )}
                </h2>
                <div className="byok-bar">
                  <select
                    className="select"
                    style={{ width: 130 }}
                    value={provider}
                    onChange={(e) => setProvider(e.target.value as SummaryProvider)}
                  >
                    <option value="local">Local NLP</option>
                    <option value="openai">BYOK OpenAI</option>
                    <option value="gemini">BYOK Gemini</option>
                  </select>
                  {provider !== "local" && (
                    <>
                      <input
                        className="input"
                        style={{ width: 170 }}
                        type="password"
                        placeholder="BYOK API Key (in-memory)"
                        value={apiKey}
                        onChange={(e) => setApiKey(e.target.value)}
                      />
                      <input
                        className="input"
                        style={{ width: 150 }}
                        placeholder="Model (optional)"
                        value={modelName}
                        onChange={(e) => setModelName(e.target.value)}
                      />
                    </>
                  )}
                  <button
                    className="btn btn-primary"
                    type="button"
                    disabled={loading}
                    onClick={handleSummarize}
                  >
                    {loading ? "Running..." : "Summarize"}
                  </button>
                </div>
              </div>

              {activeMeeting.summary ? (
                <>
                  <p style={{ margin: "0 0 12px" }}>
                    {activeMeeting.summary.executive_summary}
                  </p>
                  {activeMeeting.summary.key_points.length > 0 && (
                    <ul style={{ margin: "0 0 10px", paddingLeft: 20 }}>
                      {activeMeeting.summary.key_points.map((pt, i) => (
                        <li key={i}>{pt}</li>
                      ))}
                    </ul>
                  )}
                  {activeMeeting.summary.topics.length > 0 && (
                    <div className="tag-row">
                      {activeMeeting.summary.topics.map((topic) => (
                        <span key={topic} className="tag">
                          #{topic}
                        </span>
                      ))}
                    </div>
                  )}
                </>
              ) : (
                <p className="muted">No summary generated yet.</p>
              )}
            </section>

            <div className="grid-two">
              <section className="panel">
                <h2>Action Items ({activeMeeting.action_items.length})</h2>
                {activeMeeting.action_items.length === 0 ? (
                  <p className="muted">No action items detected.</p>
                ) : (
                  activeMeeting.action_items.map((item) => (
                    <label key={item.id} className="action-row">
                      <input
                        type="checkbox"
                        checked={item.status === "done"}
                        onChange={() => toggleActionItem(item.id, item.status)}
                      />
                      <div>
                        <div
                          style={{
                            textDecoration:
                              item.status === "done" ? "line-through" : "none",
                            opacity: item.status === "done" ? 0.65 : 1,
                          }}
                        >
                          <strong>{item.owner}:</strong> {item.task}
                        </div>
                        {item.due_date && (
                          <div className="muted">Due: {item.due_date}</div>
                        )}
                      </div>
                    </label>
                  ))
                )}
              </section>

              <section className="panel">
                <h2>Decisions ({activeMeeting.decisions.length})</h2>
                {activeMeeting.decisions.length === 0 ? (
                  <p className="muted">No decisions recorded.</p>
                ) : (
                  <ul style={{ margin: 0, paddingLeft: 18 }}>
                    {activeMeeting.decisions.map((dec) => (
                      <li key={dec.id} style={{ marginBottom: 6 }}>
                        {dec.text}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>

            {activeMeeting.notes.trim() && (
              <section className="panel">
                <h2>Manual Notes</h2>
                <pre
                  style={{
                    margin: 0,
                    whiteSpace: "pre-wrap",
                    fontFamily: "var(--font-sans)",
                  }}
                >
                  {activeMeeting.notes}
                </pre>
              </section>
            )}

            <section className="panel">
              <h2>Transcript ({activeMeeting.segments.length} segments)</h2>
              {activeMeeting.segments.map((seg) => (
                <div key={seg.id} className="segment-row">
                  <span className="segment-ts">{seg.timestamp_label}</span>
                  <span className="segment-speaker">{seg.speaker}</span>
                  <span>{seg.text}</span>
                </div>
              ))}
            </section>
          </>
        )}
      </main>
    </div>
  );
}
