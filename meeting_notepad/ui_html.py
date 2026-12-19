"""Self-contained zero-build Meeting Studio HTML served at GET / by server.py."""

from __future__ import annotations

STUDIO_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="color-scheme" content="light dark" />
  <title>Local Meeting AI Notepad — Bot-Free Private Studio</title>
  <style>
    :root {
      --bg-light: #f7f8fa;
      --bg-dark: #0d1016;
      --surface-light: #ffffff;
      --surface-dark: #151922;
      --elev-light: #eef1f6;
      --elev-dark: #1d2330;
      --border-light: #d9e0ea;
      --border-dark: #283040;
      --text-light: #131823;
      --text-dark: #edf1f7;
      --muted-light: #556072;
      --muted-dark: #94a0b4;
      --accent-light: #b45309;
      --accent-dark: #f59e0b;
      --accent-text-light: #ffffff;
      --accent-text-dark: #111318;
      --accent-soft-light: rgba(180, 83, 9, 0.10);
      --accent-soft-dark: rgba(245, 158, 11, 0.14);
      --ok-light: #15803d;
      --ok-dark: #22c55e;

      --bg: var(--bg-light);
      --surface: var(--surface-light);
      --elev: var(--elev-light);
      --border: var(--border-light);
      --text: var(--text-light);
      --muted: var(--muted-light);
      --accent: var(--accent-light);
      --accent-text: var(--accent-text-light);
      --accent-soft: var(--accent-soft-light);
      --ok: var(--ok-light);

      color-scheme: light dark;
      accent-color: var(--accent);
      --font-sans: "Inter", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      --radius: 12px;
    }

    @media (prefers-color-scheme: dark) {
      :root {
        --bg: var(--bg-dark);
        --surface: var(--surface-dark);
        --elev: var(--elev-dark);
        --border: var(--border-dark);
        --text: var(--text-dark);
        --muted: var(--muted-dark);
        --accent: var(--accent-dark);
        --accent-text: var(--accent-text-dark);
        --accent-soft: var(--accent-soft-dark);
        --ok: var(--ok-dark);
      }
    }

    @supports (color: light-dark(white, black)) {
      :root {
        --bg: light-dark(var(--bg-light), var(--bg-dark));
        --surface: light-dark(var(--surface-light), var(--surface-dark));
        --elev: light-dark(var(--elev-light), var(--elev-dark));
        --border: light-dark(var(--border-light), var(--border-dark));
        --text: light-dark(var(--text-light), var(--text-dark));
        --muted: light-dark(var(--muted-light), var(--muted-dark));
        --accent: light-dark(var(--accent-light), var(--accent-dark));
        --accent-text: light-dark(var(--accent-text-light), var(--accent-text-dark));
        --accent-soft: light-dark(var(--accent-soft-light), var(--accent-soft-dark));
        --ok: light-dark(var(--ok-light), var(--ok-dark));
      }
    }

    * { box-sizing: border-box; }
    html, body {
      margin: 0; padding: 0; background: var(--bg); color: var(--text);
      font-family: var(--font-sans); line-height: 1.5; -webkit-font-smoothing: antialiased;
    }
    button, input, select, textarea { font: inherit; color: inherit; }
    :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

    .skip-link {
      position: absolute; left: -9999px; top: 8px; padding: 8px 14px;
      background: var(--accent); color: var(--accent-text); border-radius: 8px;
      text-decoration: none; font-weight: 600; z-index: 100;
    }
    .skip-link:focus { left: 8px; }
    .sr-only {
      position: absolute; width: 1px; height: 1px; overflow: hidden;
      clip: rect(0 0 0 0); white-space: nowrap;
    }

    .shell { display: grid; grid-template-columns: 330px minmax(0, 1fr); min-height: 100vh; }
    .sidebar {
      background: var(--surface); border-right: 1px solid var(--border);
      padding: 20px; display: flex; flex-direction: column; gap: 14px;
    }
    .brand { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .brand h1 { margin: 0; font-size: 1.05rem; font-weight: 700; letter-spacing: -0.02em; }
    .pill {
      font-size: 0.72rem; font-weight: 700; color: var(--accent);
      background: var(--accent-soft); padding: 4px 10px; border-radius: 999px;
      white-space: nowrap;
    }
    .row { display: flex; gap: 8px; align-items: center; }
    .col { display: flex; flex-direction: column; gap: 10px; }

    .input, .textarea, .select {
      width: 100%; background: var(--bg); border: 1px solid var(--border);
      border-radius: 8px; padding: 8px 11px; font-size: 0.875rem;
    }
    .btn {
      display: inline-flex; align-items: center; justify-content: center; gap: 6px;
      border: 1px solid var(--border); background: var(--elev); border-radius: 8px;
      padding: 8px 12px; font-size: 0.85rem; font-weight: 600; cursor: pointer;
    }
    .btn:hover:not(:disabled) { border-color: var(--muted); }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-primary { background: var(--accent); border-color: var(--accent); color: var(--accent-text); }

    .meeting-list { display: flex; flex-direction: column; gap: 8px; overflow-y: auto; }
    .card-btn {
      text-align: left; width: 100%; border: 1px solid var(--border);
      background: var(--bg); border-radius: 10px; padding: 11px 12px; cursor: pointer;
    }
    .card-btn[aria-current="true"] { border-color: var(--accent); background: var(--elev); }
    .card-title { font-weight: 600; font-size: 0.9rem; margin-bottom: 4px; }
    .meta { display: flex; flex-wrap: wrap; gap: 8px; font-size: 0.76rem; color: var(--muted); }

    .main {
      padding: 26px 34px; max-width: 1080px; width: 100%;
      display: flex; flex-direction: column; gap: 18px;
    }
    .header {
      display: flex; flex-wrap: wrap; justify-content: space-between;
      align-items: flex-start; gap: 14px; border-bottom: 1px solid var(--border);
      padding-bottom: 16px;
    }
    .header h2 { margin: 0 0 6px; font-size: 1.5rem; letter-spacing: -0.02em; }
    .panel {
      background: var(--surface); border: 1px solid var(--border);
      border-radius: var(--radius); padding: 18px 20px;
    }
    .panel h3 { margin: 0 0 12px; font-size: 0.98rem; font-weight: 700; }
    .grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }

    .speaker-row { display: grid; grid-template-columns: 110px 1fr 90px; gap: 10px; align-items: center; margin-bottom: 8px; font-size: 0.84rem; }
    .bar-track { height: 8px; border-radius: 999px; background: var(--elev); overflow: hidden; }
    .bar-fill { height: 100%; border-radius: 999px; background: var(--accent); }

    .action-item { display: flex; gap: 10px; align-items: flex-start; padding: 8px 0; border-bottom: 1px solid var(--border); }
    .action-item:last-child { border-bottom: none; }
    .done-text { text-decoration: line-through; opacity: 0.6; }

    .seg-row {
      display: grid; grid-template-columns: 74px 110px minmax(0, 1fr); gap: 12px;
      padding: 9px 0; border-bottom: 1px solid var(--border); font-size: 0.9rem;
    }
    .seg-row:last-child { border-bottom: none; }
    .mono { font-family: var(--font-mono); font-size: 0.78rem; color: var(--muted); }
    .speaker { font-weight: 600; color: var(--accent); }
    .tags { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
    .tag {
      font-size: 0.74rem; padding: 3px 9px; border-radius: 999px;
      background: var(--elev); border: 1px solid var(--border); color: var(--muted);
    }

    dialog {
      width: min(620px, 92vw); border: 1px solid var(--border);
      border-radius: var(--radius); background: var(--surface); color: var(--text);
      padding: 22px; box-shadow: 0 24px 64px rgba(0, 0, 0, 0.35);
    }
    dialog::backdrop { background: rgba(0, 0, 0, 0.55); backdrop-filter: blur(2px); }
    .dropzone {
      border: 1.5px dashed var(--border); border-radius: 10px; padding: 14px;
      text-align: center; font-size: 0.85rem; color: var(--muted); background: var(--bg);
    }
    .dropzone.dragover { border-color: var(--accent); color: var(--text); }

    .toast {
      position: fixed; bottom: 18px; right: 18px; background: var(--surface);
      border: 1px solid var(--accent); color: var(--text); padding: 10px 14px;
      border-radius: 10px; font-size: 0.85rem; font-weight: 600;
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.25); opacity: 0; pointer-events: none;
      transition: opacity 0.2s ease;
    }
    .toast.show { opacity: 1; }
    .kbd {
      font-family: var(--font-mono); font-size: 0.72rem; padding: 1px 5px;
      border: 1px solid var(--border); border-radius: 4px; background: var(--elev);
    }

    @media (max-width: 900px) {
      .shell { grid-template-columns: 1fr; }
      .sidebar { border-right: none; border-bottom: 1px solid var(--border); }
      .grid-2 { grid-template-columns: 1fr; }
      .seg-row { grid-template-columns: 1fr; gap: 4px; }
    }
  </style>
</head>
<body>
  <a href="#main-content" class="skip-link">Skip to meeting workspace</a>
  <div class="shell">
    <aside class="sidebar" aria-label="Meetings navigation">
      <div class="brand">
        <h1>Meeting AI Notepad</h1>
        <span class="pill">Local · Bot-Free</span>
      </div>

      <div class="row">
        <button id="open-ingest-btn" class="btn btn-primary" style="flex:1" type="button">+ Ingest Transcript</button>
        <button id="seed-demo-btn" class="btn" type="button" title="Seed sample meetings">Demo</button>
      </div>

      <form id="search-form" class="row" role="search">
        <label for="search-input" class="sr-only">Search transcripts with SQLite FTS5</label>
        <input id="search-input" class="input" type="search" placeholder="FTS5 search (press /)..." />
        <button class="btn" type="submit">Go</button>
      </form>

      <div id="search-results" class="panel" style="padding:12px; display:none;"></div>
      <div id="meeting-list" class="meeting-list" role="list"></div>
      <div class="meta" style="margin-top:auto; padding-top:8px; border-top:1px solid var(--border);">
        <span>Shortcuts: <span class="kbd">/</span> search · <span class="kbd">n</span> ingest</span>
      </div>
    </aside>

    <main id="main-content" class="main" tabindex="-1">
      <div id="workspace"></div>
    </main>
  </div>

  <dialog id="ingest-dialog" aria-labelledby="ingest-title">
    <form id="ingest-form" class="col">
      <div class="brand">
        <h2 id="ingest-title" style="margin:0; font-size:1.15rem;">Ingest Local Transcript</h2>
        <button id="close-ingest-btn" class="btn" type="button">Close</button>
      </div>
      <div id="dropzone" class="dropzone">
        Drop a <strong>.vtt</strong>, <strong>.srt</strong>, <strong>.json</strong>, or <strong>.txt</strong> file here, or
        <label for="file-picker" style="color:var(--accent); cursor:pointer; font-weight:600; text-decoration:underline;">browse file</label>
        <input id="file-picker" type="file" accept=".vtt,.srt,.txt,.json,.md" class="sr-only" />
      </div>
      <div>
        <label for="new-title" style="display:block; font-size:0.82rem; font-weight:600; margin-bottom:4px;">Meeting Title</label>
        <input id="new-title" class="input" placeholder="e.g., Q4 Architecture Review" />
      </div>
      <div>
        <label for="new-content" style="display:block; font-size:0.82rem; font-weight:600; margin-bottom:4px;">Transcript Content</label>
        <textarea id="new-content" class="textarea" rows="7" placeholder="Paste WebVTT, SRT, JSON, or timestamped notes..." required></textarea>
      </div>
      <div>
        <label for="new-notes" style="display:block; font-size:0.82rem; font-weight:600; margin-bottom:4px;">Scratchpad Notes (optional)</label>
        <textarea id="new-notes" class="textarea" rows="2" placeholder="Private notes stored in local SQLite..."></textarea>
      </div>
      <div class="row" style="justify-content:flex-end;">
        <button class="btn btn-primary" type="submit">Save &amp; Summarize Locally</button>
      </div>
    </form>
  </dialog>

  <div id="toast" class="toast" role="status" aria-live="polite"></div>

  <script>
    const state = { meetings: [], selectedId: null, active: null };
    const $ = (id) => document.getElementById(id);

    function esc(str) {
      return String(str ?? "").replace(/[&<>"']/g, (m) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
      }[m]));
    }

    function fmtDur(sec) {
      const s = Math.max(0, Math.round(Number(sec) || 0));
      const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
      return [h, m, r].map((n) => String(n).padStart(2, "0")).join(":");
    }

    let toastTimer;
    function notify(msg) {
      const el = $("toast");
      el.textContent = msg;
      el.classList.add("show");
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
    }

    async function api(path, opts = {}) {
      const res = await fetch(path, {
        headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
        ...opts,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      return data;
    }

    async function loadMeetings() {
      const data = await api("/api/meetings");
      state.meetings = data.meetings || [];
      if (state.selectedId === null && state.meetings.length > 0) {
        state.selectedId = state.meetings[0].id;
      }
      renderSidebar();
      if (state.selectedId !== null) await loadDetail(state.selectedId);
      else renderWorkspace();
    }

    async function loadDetail(id) {
      state.selectedId = id;
      state.active = await api(`/api/meetings/${id}`);
      renderSidebar();
      renderWorkspace();
    }

    function renderSidebar() {
      const list = $("meeting-list");
      if (!state.meetings.length) {
        list.innerHTML = `<div class="meta">No meetings yet. Click <strong>Demo</strong> or <strong>+ Ingest Transcript</strong>.</div>`;
        return;
      }
      list.innerHTML = state.meetings.map((m) => `
        <button class="card-btn" type="button" aria-current="${m.id === state.selectedId ? "true" : "false"}" data-id="${m.id}">
          <div class="card-title">${esc(m.title)}</div>
          <div class="meta">
            <span>${fmtDur(m.duration_seconds)}</span>
            <span>${m.segment_count} segs</span>
            <span>${m.open_action_items} open</span>
          </div>
        </button>
      `).join("");
      list.querySelectorAll("button[data-id]").forEach((btn) => {
        btn.addEventListener("click", () => loadDetail(Number(btn.dataset.id)));
      });
    }

    function renderWorkspace() {
      const ws = $("workspace");
      const m = state.active;
      if (!m) {
        ws.innerHTML = `
          <section class="panel">
            <h2 style="margin-top:0;">Welcome to Local Meeting AI Notepad</h2>
            <p style="color:var(--muted);">Zero cloud bots. Zero external Python dependencies. All transcripts, notes, and FTS5 indexes stay inside your local SQLite file.</p>
            <button id="empty-demo-btn" class="btn btn-primary" type="button">Load 3 Sample Meetings</button>
          </section>`;
        $("empty-demo-btn")?.addEventListener("click", seedDemo);
        return;
      }

      const speakers = (m.speaker_stats || []).map((sp) => `
        <div class="speaker-row">
          <span class="speaker">${esc(sp.speaker)}</span>
          <div class="bar-track" aria-hidden="true"><div class="bar-fill" style="width:${Math.min(100, sp.share_pct)}%"></div></div>
          <span class="mono" style="text-align:right;">${sp.share_pct}% · ${sp.turns}t</span>
        </div>
      `).join("");

      const actions = (m.action_items || []).length
        ? m.action_items.map((a) => `
            <label class="action-item">
              <input type="checkbox" data-action-id="${a.id}" data-status="${a.status}" ${a.status === "done" ? "checked" : ""} />
              <div class="${a.status === "done" ? "done-text" : ""}">
                <strong>${esc(a.owner)}:</strong> ${esc(a.task)}
                ${a.due_date ? `<div class="meta">Due: ${esc(a.due_date)}</div>` : ""}
              </div>
            </label>
          `).join("")
        : `<p class="meta">No action items detected.</p>`;

      const decisions = (m.decisions || []).length
        ? `<ul style="margin:0; padding-left:18px;">${m.decisions.map((d) => `<li style="margin-bottom:6px;">${esc(d.text)}</li>`).join("")}</ul>`
        : `<p class="meta">No decisions recorded.</p>`;

      const summaryBlock = m.summary
        ? `
          <p style="margin:0 0 10px;">${esc(m.summary.executive_summary)}</p>
          ${(m.summary.key_points || []).length ? `<ul style="margin:0 0 10px; padding-left:18px;">${m.summary.key_points.map((k) => `<li>${esc(k)}</li>`).join("")}</ul>` : ""}
          ${(m.summary.topics || []).length ? `<div class="tags">${m.summary.topics.map((t) => `<span class="tag">#${esc(t)}</span>`).join("")}</div>` : ""}
        `
        : `<p class="meta">No summary generated yet.</p>`;

      ws.innerHTML = `
        <header class="header">
          <div>
            <h2>${esc(m.title)}</h2>
            <div class="meta">
              <span>Duration ${fmtDur(m.duration_seconds)}</span>
              <span>Format: ${esc(m.transcript_format).toUpperCase()}</span>
              <span>Participants: ${esc((m.participants || []).join(", ") || "Unlabeled")}</span>
            </div>
          </div>
          <div class="row">
            <button id="copy-md-btn" class="btn" type="button">Copy Markdown</button>
            <button id="dl-md-btn" class="btn btn-primary" type="button">Download .md</button>
          </div>
        </header>

        <section class="panel">
          <div class="brand" style="flex-wrap:wrap; margin-bottom:12px;">
            <h3 style="margin:0;">Summary ${m.summary ? `<span class="meta">(${esc(m.summary.provider)}/${esc(m.summary.model)})</span>` : ""}</h3>
            <div class="row" style="flex-wrap:wrap;">
              <label for="provider-sel" class="sr-only">Summarization provider</label>
              <select id="provider-sel" class="select" style="width:140px;">
                <option value="local">Local NLP</option>
                <option value="openai">BYOK OpenAI</option>
                <option value="gemini">BYOK Gemini</option>
              </select>
              <input id="byok-key" class="input" type="password" placeholder="BYOK API Key (in-memory)" style="width:185px; display:none;" aria-label="BYOK API key" />
              <button id="run-sum-btn" class="btn btn-primary" type="button">Re-Summarize</button>
            </div>
          </div>
          ${summaryBlock}
        </section>

        ${speakers ? `<section class="panel"><h3>Speaker Talk-Time Breakdown</h3>${speakers}</section>` : ""}

        <div class="grid-2">
          <section class="panel"><h3>Action Items (${(m.action_items || []).length})</h3>${actions}</section>
          <section class="panel"><h3>Decisions (${(m.decisions || []).length})</h3>${decisions}</section>
        </div>

        <section class="panel">
          <div class="brand" style="margin-bottom:8px;">
            <label for="notes-editor" style="font-weight:700; font-size:0.98rem;">Manual Scratchpad Notes</label>
            <button id="save-notes-btn" class="btn" type="button">Save Notes</button>
          </div>
          <textarea id="notes-editor" class="textarea" rows="3" placeholder="Add private notes (indexed by FTS5)...">${esc(m.notes || "")}</textarea>
        </section>

        <section class="panel">
          <h3>Transcript (${(m.segments || []).length} segments)</h3>
          ${(m.segments || []).map((s) => `
            <div class="seg-row">
              <span class="mono">${esc(s.timestamp_label)}</span>
              <span class="speaker">${esc(s.speaker)}</span>
              <span>${esc(s.text)}</span>
            </div>
          `).join("")}
        </section>
      `;

      $("provider-sel").addEventListener("change", (e) => {
        $("byok-key").style.display = e.target.value === "local" ? "none" : "inline-block";
      });
      $("run-sum-btn").addEventListener("click", async () => {
        const provider = $("provider-sel").value;
        const api_key = provider === "local" ? null : ($("byok-key").value.trim() || null);
        try {
          await api(`/api/meetings/${m.id}/summarize`, { method: "POST", body: JSON.stringify({ provider, api_key }) });
          await loadDetail(m.id);
          notify("Summary updated.");
        } catch (err) { notify(`Error: ${err.message}`); }
      });
      $("save-notes-btn").addEventListener("click", async () => {
        try {
          await api(`/api/meetings/${m.id}`, { method: "PATCH", body: JSON.stringify({ notes: $("notes-editor").value }) });
          notify("Notes saved & indexed in FTS5.");
        } catch (err) { notify(`Error: ${err.message}`); }
      });
      $("copy-md-btn").addEventListener("click", async () => {
        const data = await api(`/api/meetings/${m.id}/export`);
        await navigator.clipboard.writeText(data.markdown || "");
        notify("Markdown copied to clipboard.");
      });
      $("dl-md-btn").addEventListener("click", async () => {
        const data = await api(`/api/meetings/${m.id}/export`);
        const blob = new Blob([data.markdown || ""], { type: "text/markdown" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${m.title.toLowerCase().replace(/[^a-z0-9]+/g, "-")}.md`;
        a.click();
        URL.revokeObjectURL(url);
      });
      ws.querySelectorAll("input[data-action-id]").forEach((cb) => {
        cb.addEventListener("change", async () => {
          const next = cb.dataset.status === "done" ? "open" : "done";
          await api(`/api/action-items/${cb.dataset.actionId}`, { method: "PATCH", body: JSON.stringify({ status: next }) });
          await loadDetail(m.id);
          await loadMeetings();
          notify(`Action item marked ${next}.`);
        });
      });
    }

    async function seedDemo() {
      const res = await api("/api/demo/seed", { method: "POST", body: JSON.stringify({ force: false }) });
      await loadMeetings();
      notify(res.created_ids.length ? `Loaded ${res.created_ids.length} demo meetings.` : "Demo meetings already present.");
    }

    $("seed-demo-btn").addEventListener("click", seedDemo);
    $("open-ingest-btn").addEventListener("click", () => $("ingest-dialog").showModal());
    $("close-ingest-btn").addEventListener("click", () => $("ingest-dialog").close());

    $("file-picker").addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      $("new-title").value = $("new-title").value || f.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ");
      $("new-content").value = await f.text();
    });

    const dz = $("dropzone");
    dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("dragover"); });
    dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
    dz.addEventListener("drop", async (e) => {
      e.preventDefault(); dz.classList.remove("dragover");
      const f = e.dataTransfer?.files?.[0];
      if (!f) return;
      $("new-title").value = $("new-title").value || f.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ");
      $("new-content").value = await f.text();
      notify(`Loaded ${f.name}`);
    });

    $("ingest-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const rec = await api("/api/meetings", {
          method: "POST",
          body: JSON.stringify({
            title: $("new-title").value.trim() || "Untitled Meeting",
            content: $("new-content").value,
            notes: $("new-notes").value,
            auto_summarize: true,
          }),
        });
        $("ingest-form").reset();
        $("ingest-dialog").close();
        state.selectedId = rec.id;
        await loadMeetings();
        notify(`Saved "${rec.title}" locally.`);
      } catch (err) { notify(`Error: ${err.message}`); }
    });

    $("search-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = $("search-input").value.trim();
      const box = $("search-results");
      if (!q) { box.style.display = "none"; return; }
      const data = await api(`/api/search?q=${encodeURIComponent(q)}`);
      const hits = data.results || [];
      box.style.display = "block";
      box.innerHTML = `
        <div class="meta" style="margin-bottom:8px;">${hits.length} FTS5 match(es)</div>
        ${hits.map((h) => `
          <button class="card-btn" type="button" style="margin-bottom:6px;" data-hit-id="${h.meeting_id}">
            <div class="card-title">${esc(h.title)}</div>
            <div class="meta">${h.speaker ? esc(h.speaker) + ": " : ""}${esc(h.snippet)}</div>
          </button>
        `).join("")}
      `;
      box.querySelectorAll("button[data-hit-id]").forEach((b) => {
        b.addEventListener("click", () => loadDetail(Number(b.dataset.hitId)));
      });
    });

    document.addEventListener("keydown", (e) => {
      const tag = (e.target && e.target.tagName) || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.key === "/") { e.preventDefault(); $("search-input").focus(); }
      if (e.key === "n") { e.preventDefault(); $("ingest-dialog").showModal(); }
    });

    loadMeetings().catch((err) => notify(`Error: ${err.message}`));
  </script>
</body>
</html>
"""
