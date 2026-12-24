"""Automated Daily Performance & Action-Item Digest Generator."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Sequence

from .storage import MeetingStore, _normalize_date
from .summarizer import _tokenize
from .transcriber import format_timestamp

DEFAULT_CTA_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("book a demo", re.compile(r"\bbook\s+(?:a\s+)?demo\b", re.I)),
    ("schedule a call", re.compile(r"\bschedule\s+(?:a\s+)?(?:call|meeting|session)\b", re.I)),
    ("sign up", re.compile(r"\bsign\s*up\b", re.I)),
    ("free trial", re.compile(r"\bfree\s+trial\b", re.I)),
    ("check the link", re.compile(r"\b(?:check|click|visit)\s+(?:the\s+)?link\b", re.I)),
    ("follow up", re.compile(r"\bfollow[\s\-]up\b", re.I)),
    ("send proposal", re.compile(r"\bsend\s+(?:the\s+|a\s+)?proposal\b", re.I)),
    ("upgrade", re.compile(r"\bupgrade\b", re.I)),
    ("subscribe", re.compile(r"\bsubscribe\b", re.I)),
    ("limited offer", re.compile(r"\blimited[\s\-](?:time\s+)?offer\b", re.I)),
    ("order now", re.compile(r"\b(?:order|buy)\s+now\b", re.I)),
    ("register", re.compile(r"\bregister(?:\s+now|\s+today)?\b", re.I)),
)

DEFAULT_OBJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("too expensive", re.compile(r"\b(?:too\s+expensive|over\s+budget|costly)\b", re.I)),
    ("budget", re.compile(r"\bbudget\b", re.I)),
    ("pricing", re.compile(r"\bpricing\b", re.I)),
    ("concern", re.compile(r"\bconcerns?\b", re.I)),
    ("blocker", re.compile(r"\bblockers?|blocked\b", re.I)),
    ("delay", re.compile(r"\bdelays?|delayed\b", re.I)),
    ("latency", re.compile(r"\blatency|slow(?:er|down)?\b", re.I)),
    ("risk", re.compile(r"\brisks?\b", re.I)),
    ("issue", re.compile(r"\bissues?|problems?\b", re.I)),
    ("competitor", re.compile(r"\bcompetitors?\b", re.I)),
    ("need approval", re.compile(r"\bneed(?:s)?\s+(?:legal|security|manager|exec|executive)?\s*approval\b", re.I)),
    ("not sure", re.compile(r"\bnot\s+sure|hesitant|uncertain\b", re.I)),
    ("maybe later", re.compile(r"\bmaybe\s+later|not\s+ready\b", re.I)),
)


@dataclass(slots=True)
class DailyDigest:
    """Structured multi-session executive performance & action-item digest."""

    date_from: str
    date_to: str
    session_type: str | None = None
    tag: str | None = None
    session_count: int = 0
    total_segments: int = 0
    total_words: int = 0
    total_duration_seconds: float = 0.0
    sessions: list[dict[str, Any]] = field(default_factory=list)
    key_topics: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    action_items: list[dict[str, Any]] = field(default_factory=list)
    action_items_by_owner: dict[str, dict[str, int]] = field(default_factory=dict)
    speaker_stats: list[dict[str, Any]] = field(default_factory=list)
    cta_signals: dict[str, Any] = field(default_factory=dict)
    objection_signals: dict[str, Any] = field(default_factory=dict)
    tracked_keywords: dict[str, Any] = field(default_factory=dict)
    daily_breakdown: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _scan_signal_patterns(
    records: Sequence[dict[str, Any]],
    patterns: Sequence[tuple[str, re.Pattern[str]]],
    max_samples: int = 5,
) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    samples: list[dict[str, Any]] = []
    total_hits = 0

    for meeting in records:
        mid = meeting["id"]
        title = meeting["title"]
        session_date = meeting["session_date"]
        for seg in meeting["segments"]:
            text = seg["text"]
            for label, regex in patterns:
                matches = regex.findall(text)
                if matches:
                    hit_count = len(matches)
                    counts[label] += hit_count
                    total_hits += hit_count
                    if len(samples) < max_samples:
                        samples.append(
                            {
                                "signal": label,
                                "meeting_id": mid,
                                "meeting_title": title,
                                "session_date": session_date,
                                "timestamp_label": seg["timestamp_label"],
                                "speaker": seg["speaker"],
                                "text": text,
                            }
                        )

    return {
        "total_hits": total_hits,
        "frequencies": [{"term": term, "count": count} for term, count in counts.most_common()],
        "samples": samples,
    }


def generate_daily_digest(
    store: MeetingStore,
    date: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    session_type: str | None = None,
    tag: str | None = None,
    track_keywords: Sequence[str] | None = None,
    top_topics: int = 10,
) -> DailyDigest:
    """Aggregate all sessions on a date (or date range) into a structured DailyDigest."""
    store.initialize()
    if date:
        start_date = _normalize_date(date)
        end_date = start_date
    else:
        start_date = _normalize_date(date_from) if date_from else "0000-01-01"
        end_date = _normalize_date(date_to) if date_to else "9999-12-31"

    summaries = store.list_meetings(
        limit=10_000,
        offset=0,
        date_from=None if start_date == "0000-01-01" else start_date,
        date_to=None if end_date == "9999-12-31" else end_date,
        session_type=session_type,
        tag=tag,
    )

    records: list[dict[str, Any]] = []
    for item in summaries:
        full = store.get_meeting(int(item["id"]))
        if full is not None:
            records.append(full)

    # Sort chronologically by session_date then id
    records.sort(key=lambda m: (m["session_date"], m["id"]))

    resolved_from = (
        start_date
        if start_date != "0000-01-01"
        else (records[0]["session_date"] if records else _normalize_date(None))
    )
    resolved_to = (
        end_date
        if end_date != "9999-12-31"
        else (records[-1]["session_date"] if records else resolved_from)
    )

    topic_counter: Counter[str] = Counter()
    decisions: list[dict[str, Any]] = []
    seen_decisions: set[str] = set()
    action_items: list[dict[str, Any]] = []
    owner_rollup: dict[str, dict[str, int]] = {}
    speaker_agg: dict[str, dict[str, Any]] = {}
    daily_map: dict[str, dict[str, Any]] = {}

    total_segments = 0
    total_words = 0
    total_duration = 0.0
    session_overview: list[dict[str, Any]] = []

    for rec in records:
        mid = rec["id"]
        s_date = rec["session_date"]
        segs = rec["segments"]
        seg_count = len(segs)
        words_in_meeting = sum(len(str(s["text"]).split()) for s in segs)
        dur = float(rec["duration_seconds"] or 0.0)
        if dur <= 0.0 and segs:
            dur = sum(float(sp["talk_seconds"]) for sp in rec["speaker_stats"])

        total_segments += seg_count
        total_words += words_in_meeting
        total_duration += dur

        session_overview.append(
            {
                "id": mid,
                "title": rec["title"],
                "session_date": s_date,
                "session_type": rec["session_type"],
                "tags": rec["tags"],
                "duration_seconds": round(dur, 1),
                "segment_count": seg_count,
                "word_count": words_in_meeting,
                "open_action_items": sum(1 for a in rec["action_items"] if a["status"] == "open"),
                "executive_summary": (rec.get("summary") or {}).get("executive_summary", ""),
            }
        )

        # Daily bucket
        day_entry = daily_map.setdefault(
            s_date,
            {
                "date": s_date,
                "session_count": 0,
                "segment_count": 0,
                "word_count": 0,
                "duration_seconds": 0.0,
                "action_items": 0,
                "decisions": 0,
            },
        )
        day_entry["session_count"] += 1
        day_entry["segment_count"] += seg_count
        day_entry["word_count"] += words_in_meeting
        day_entry["duration_seconds"] = round(day_entry["duration_seconds"] + dur, 1)
        day_entry["action_items"] += len(rec["action_items"])
        day_entry["decisions"] += len(rec["decisions"])

        # Tokenize for topic extraction
        for seg in segs:
            topic_counter.update(_tokenize(seg["text"]))
        if rec.get("notes"):
            topic_counter.update(_tokenize(rec["notes"]))

        # Aggregate decisions
        for dec in rec["decisions"]:
            key = dec["text"].strip().lower()
            if key and key not in seen_decisions:
                seen_decisions.add(key)
                decisions.append(
                    {
                        "meeting_id": mid,
                        "meeting_title": rec["title"],
                        "session_date": s_date,
                        "text": dec["text"],
                    }
                )

        # Aggregate action items
        for item in rec["action_items"]:
            owner = str(item.get("owner") or "Unassigned")
            status = str(item.get("status") or "open")
            action_items.append(
                {
                    "id": item["id"],
                    "meeting_id": mid,
                    "meeting_title": rec["title"],
                    "session_date": s_date,
                    "owner": owner,
                    "task": item["task"],
                    "due_date": item.get("due_date"),
                    "status": status,
                }
            )
            bucket = owner_rollup.setdefault(owner, {"open": 0, "done": 0, "total": 0})
            if status == "done":
                bucket["done"] += 1
            else:
                bucket["open"] += 1
            bucket["total"] += 1

        # Aggregate speaker talk-time & turns
        for sp in rec["speaker_stats"]:
            name = sp["speaker"]
            entry = speaker_agg.setdefault(
                name,
                {
                    "speaker": name,
                    "talk_seconds": 0.0,
                    "turns": 0,
                    "words": 0,
                    "sessions_attended": 0,
                },
            )
            entry["talk_seconds"] += float(sp["talk_seconds"])
            entry["turns"] += int(sp["turns"])
            entry["words"] += int(sp["words"])
            entry["sessions_attended"] += 1

    total_talk = sum(v["talk_seconds"] for v in speaker_agg.values()) or 1.0
    speaker_stats = [
        {
            "speaker": item["speaker"],
            "talk_seconds": round(item["talk_seconds"], 1),
            "share_pct": round((item["talk_seconds"] / total_talk) * 100.0, 1),
            "turns": item["turns"],
            "words": item["words"],
            "sessions_attended": item["sessions_attended"],
        }
        for item in sorted(speaker_agg.values(), key=lambda x: (-x["talk_seconds"], x["speaker"]))
    ]

    cta_signals = _scan_signal_patterns(records, DEFAULT_CTA_PATTERNS)
    objection_signals = _scan_signal_patterns(records, DEFAULT_OBJECTION_PATTERNS)

    custom_patterns: list[tuple[str, re.Pattern[str]]] = []
    for kw in track_keywords or ():
        cleaned = kw.strip()
        if cleaned:
            custom_patterns.append((cleaned, re.compile(rf"\b{re.escape(cleaned)}\b", re.I)))
    tracked_keywords = (
        _scan_signal_patterns(records, custom_patterns, max_samples=10)
        if custom_patterns
        else {"total_hits": 0, "frequencies": [], "samples": []}
    )

    key_topics = [
        {"topic": word, "mentions": count}
        for word, count in topic_counter.most_common(max(1, top_topics))
    ]

    return DailyDigest(
        date_from=resolved_from,
        date_to=resolved_to,
        session_type=session_type,
        tag=tag,
        session_count=len(records),
        total_segments=total_segments,
        total_words=total_words,
        total_duration_seconds=round(total_duration, 1),
        sessions=session_overview,
        key_topics=key_topics,
        decisions=decisions,
        action_items=action_items,
        action_items_by_owner=dict(sorted(owner_rollup.items())),
        speaker_stats=speaker_stats,
        cta_signals=cta_signals,
        objection_signals=objection_signals,
        tracked_keywords=tracked_keywords,
        daily_breakdown=list(daily_map.values()),
    )


def render_digest_markdown(digest: DailyDigest) -> str:
    """Render a DailyDigest into an executive-ready Markdown report."""
    date_label = (
        digest.date_from
        if digest.date_from == digest.date_to
        else f"{digest.date_from} to {digest.date_to}"
    )
    open_actions = sum(1 for a in digest.action_items if a["status"] == "open")
    done_actions = sum(1 for a in digest.action_items if a["status"] == "done")

    lines: list[str] = [
        f"# Daily Performance & Action-Item Digest ({date_label})",
        "",
        "## Executive Overview",
        "",
        f"- **Sessions Analyzed:** {digest.session_count}",
        f"- **Total Duration:** {format_timestamp(digest.total_duration_seconds)}",
        f"- **Transcript Volume:** {digest.total_segments} segments ({digest.total_words} words)",
        f"- **Action Items:** {open_actions} open / {done_actions} completed",
        f"- **CTA Signals Detected:** {digest.cta_signals.get('total_hits', 0)}",
        f"- **Objection / Friction Signals:** {digest.objection_signals.get('total_hits', 0)}",
        "",
    ]

    if digest.sessions:
        lines.extend(["## Sessions Included", ""])
        for sess in digest.sessions:
            tags = f" `[{', '.join(sess['tags'])}]`" if sess["tags"] else ""
            lines.append(
                f"- **#{sess['id']} {sess['title']}** ({sess['session_date']}, {sess['session_type']}{tags}) — "
                f"{format_timestamp(sess['duration_seconds'])}, {sess['segment_count']} segments"
            )
        lines.append("")

    if digest.key_topics:
        lines.extend(["## Top Recurring Topics", ""])
        topic_badges = ", ".join(f"**{t['topic']}** ({t['mentions']})" for t in digest.key_topics)
        lines.extend([topic_badges, ""])

    if digest.decisions:
        lines.extend(["## Decisions", ""])
        for dec in digest.decisions:
            lines.append(f"- {dec['text']} *(Meeting #{dec['meeting_id']} — {dec['meeting_title']})*")
        lines.append("")

    if digest.action_items:
        lines.extend(["## Action Items", ""])
        for item in digest.action_items:
            mark = "x" if item["status"] == "done" else " "
            due = f" *(due: {item['due_date']})*" if item.get("due_date") else ""
            lines.append(
                f"- [{mark}] **{item['owner']}**: {item['task']}{due} "
                f"*(#{item['meeting_id']} {item['meeting_title']})*"
            )
        lines.append("")

    if digest.speaker_stats:
        lines.extend(["## Speaker Talk-Time & Turn Stats", ""])
        lines.extend(
            [
                "| Speaker | Share | Talk Time | Turns | Words | Sessions |",
                "| :--- | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for sp in digest.speaker_stats:
            lines.append(
                f"| {sp['speaker']} | {sp['share_pct']}% | {format_timestamp(sp['talk_seconds'])} "
                f"| {sp['turns']} | {sp['words']} | {sp['sessions_attended']} |"
            )
        lines.append("")

    cta_freqs = digest.cta_signals.get("frequencies") or []
    obj_freqs = digest.objection_signals.get("frequencies") or []
    kw_freqs = digest.tracked_keywords.get("frequencies") or []
    if cta_freqs or obj_freqs or kw_freqs:
        lines.extend(["## Recurring Keywords, CTA & Objection Signals", ""])
        if cta_freqs:
            lines.append(
                "- **CTAs:** " + ", ".join(f"`{f['term']}` ({f['count']})" for f in cta_freqs)
            )
        if obj_freqs:
            lines.append(
                "- **Objections / Friction:** "
                + ", ".join(f"`{f['term']}` ({f['count']})" for f in obj_freqs)
            )
        if kw_freqs:
            lines.append(
                "- **Tracked Keywords:** "
                + ", ".join(f"`{f['term']}` ({f['count']})" for f in kw_freqs)
            )
        lines.append("")

    if len(digest.daily_breakdown) > 1:
        lines.extend(["## Multi-Day Breakdown", ""])
        lines.extend(
            [
                "| Date | Sessions | Duration | Segments | Words | Action Items | Decisions |",
                "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for day in digest.daily_breakdown:
            lines.append(
                f"| {day['date']} | {day['session_count']} | {format_timestamp(day['duration_seconds'])} "
                f"| {day['segment_count']} | {day['word_count']} | {day['action_items']} | {day['decisions']} |"
            )
        lines.append("")

    return "\n".join(lines)
