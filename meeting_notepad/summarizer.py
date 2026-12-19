"""Local extractive meeting summarizer and BYOK OpenAI/Gemini HTTP client."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Sequence

from .transcriber import TranscriptDocument, TranscriptSegment

_STOPWORDS = frozenset(
    {
        "a",
        "about",
        "after",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "done",
        "for",
        "from",
        "get",
        "go",
        "going",
        "got",
        "had",
        "has",
        "have",
        "he",
        "her",
        "here",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "just",
        "let",
        "like",
        "make",
        "me",
        "more",
        "most",
        "my",
        "need",
        "next",
        "no",
        "not",
        "now",
        "of",
        "ok",
        "okay",
        "on",
        "one",
        "only",
        "or",
        "our",
        "out",
        "over",
        "right",
        "said",
        "say",
        "see",
        "she",
        "should",
        "so",
        "some",
        "sure",
        "take",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "thing",
        "think",
        "this",
        "those",
        "to",
        "too",
        "up",
        "us",
        "use",
        "very",
        "want",
        "was",
        "we",
        "well",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "will",
        "with",
        "would",
        "yeah",
        "yes",
        "you",
        "your",
    }
)

_DECISION_PATTERNS = (
    re.compile(r"\b(?:decision|decided|agreed|approve|approved|resolved|confirmed|finalized)\b", re.I),
    re.compile(r"\bwe(?:'ll| will) go with\b", re.I),
    re.compile(r"\blet(?:'s| us) stick with\b", re.I),
    re.compile(r"\b(?:keputusan|disepakati|diputuskan)\b", re.I),
)

_ACTION_PREFIX_RE = re.compile(
    r"^(?:[-*]\s*)?(?:\[\s*\]\s*)?(?:ACTION(?:\s+ITEM)?|TODO|FOLLOW[- ]UP|TASK)\s*:\s*(.+)$",
    re.I,
)
_ACTION_INLINE_RE = re.compile(
    r"\b(?:action item|todo|follow up|follow-up|needs? to|will send|will prepare|will share|will update|will schedule|will review|will deploy|will draft|will create|assigned to)\b",
    re.I,
)
_DUE_DATE_RE = re.compile(
    r"\b(?:by|before|due(?:\s+on)?)\s+((?:\d{4}-\d{2}-\d{2})|(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|tomorrow|today|EOD|EOW|next week))\b",
    re.I,
)
_OWNER_ASSIGN_RE = re.compile(
    r"(?:@([A-Za-z0-9_.\-]+))|(?:^([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+(?:will|to|needs to|should)\b)"
)
_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-]{2,}")


@dataclass(slots=True)
class ActionItem:
    """An extracted or manually tracked meeting action item."""

    task: str
    owner: str = "Unassigned"
    due_date: str | None = None
    status: str = "open"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class MeetingSummary:
    """Structured meeting summary produced locally or via a BYOK LLM provider."""

    title: str
    executive_summary: str
    key_points: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    action_items: list[ActionItem] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
    provider: str = "local"
    model: str = "extractive-v1"

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "executive_summary": self.executive_summary,
            "key_points": list(self.key_points),
            "decisions": list(self.decisions),
            "action_items": [item.to_dict() for item in self.action_items],
            "topics": list(self.topics),
            "provider": self.provider,
            "model": self.model,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MeetingSummary:
        raw_items = data.get("action_items") or []
        items: list[ActionItem] = []
        for entry in raw_items:
            if isinstance(entry, ActionItem):
                items.append(entry)
            elif isinstance(entry, dict):
                task = str(entry.get("task") or "").strip()
                if task:
                    items.append(
                        ActionItem(
                            task=task,
                            owner=str(entry.get("owner") or "Unassigned").strip() or "Unassigned",
                            due_date=entry.get("due_date") or None,
                            status=str(entry.get("status") or "open").strip() or "open",
                        )
                    )
            elif isinstance(entry, str) and entry.strip():
                items.append(ActionItem(task=entry.strip()))
        return cls(
            title=str(data.get("title") or "Meeting Summary"),
            executive_summary=str(data.get("executive_summary") or "").strip(),
            key_points=[str(x).strip() for x in (data.get("key_points") or []) if str(x).strip()],
            decisions=[str(x).strip() for x in (data.get("decisions") or []) if str(x).strip()],
            action_items=items,
            topics=[str(x).strip() for x in (data.get("topics") or []) if str(x).strip()],
            provider=str(data.get("provider") or "local"),
            model=str(data.get("model") or "extractive-v1"),
        )


def _tokenize(text: str) -> list[str]:
    return [
        token.lower()
        for token in _WORD_RE.findall(text)
        if token.lower() not in _STOPWORDS and not token.isdigit()
    ]


def _split_sentences(segments: Sequence[TranscriptSegment], notes: str = "") -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = []
    for seg in segments:
        parts = re.split(r"(?<=[.!?])\s+", seg.text.strip())
        for part in parts:
            cleaned = part.strip()
            if len(cleaned) >= 12:
                candidates.append((seg.speaker or "Unknown", cleaned))
    if notes.strip():
        for raw_line in notes.splitlines():
            line = raw_line.strip()
            if len(line) >= 10:
                candidates.append(("Notes", line))
    return candidates


def _clean_action_task(text: str) -> str:
    cleaned = re.sub(r"^(?:[-*]\s*)?(?:\[\s*\]\s*)?", "", text.strip())
    cleaned = re.sub(r"^(?:ACTION(?:\s+ITEM)?|TODO|FOLLOW[- ]UP|TASK)\s*:\s*", "", cleaned, flags=re.I)
    return cleaned.strip()


def _extract_owner(text: str, speaker: str) -> str:
    match = _OWNER_ASSIGN_RE.search(text)
    if match:
        owner = (match.group(1) or match.group(2) or "").strip()
        if owner and owner.lower() not in {"we", "they", "someone", "team", "everyone"}:
            return owner
    if speaker and speaker not in {"Unknown", "Notes"}:
        return speaker
    return "Unassigned"


class LocalExtractiveSummarizer:
    """Zero-dependency deterministic extractive summarizer + rule-based extractor."""

    def __init__(self, max_summary_sentences: int = 3, max_key_points: int = 5) -> None:
        self.max_summary_sentences = max_summary_sentences
        self.max_key_points = max_key_points

    def summarize(
        self,
        document: TranscriptDocument,
        title: str = "Meeting Summary",
        notes: str = "",
    ) -> MeetingSummary:
        sentence_pairs = _split_sentences(document.segments, notes=notes)
        if not sentence_pairs:
            return MeetingSummary(
                title=title,
                executive_summary="No transcript content was available to summarize.",
                provider="local",
                model="extractive-v1",
            )

        word_freq: Counter[str] = Counter()
        for _, sentence in sentence_pairs:
            word_freq.update(_tokenize(sentence))

        topics = [word for word, _ in word_freq.most_common(6)]

        scored: list[tuple[float, int, str, str]] = []
        total = len(sentence_pairs)
        for idx, (speaker, sentence) in enumerate(sentence_pairs):
            tokens = _tokenize(sentence)
            if not tokens:
                continue
            tf_score = sum(word_freq[t] for t in tokens) / (len(tokens) ** 0.7)
            position_bonus = 1.2 if idx < 2 or idx >= total - 2 else 1.0
            cue_bonus = 1.25 if any(p.search(sentence) for p in _DECISION_PATTERNS) else 1.0
            scored.append((tf_score * position_bonus * cue_bonus, idx, speaker, sentence))

        scored.sort(key=lambda item: item[0], reverse=True)
        top_summary = sorted(scored[: self.max_summary_sentences], key=lambda item: item[1])
        executive_summary = " ".join(item[3] for item in top_summary)

        key_points: list[str] = []
        seen_points: set[str] = set()
        for _, _, speaker, sentence in scored:
            norm = sentence.lower()
            if norm in seen_points:
                continue
            seen_points.add(norm)
            label = f"{speaker}: {sentence}" if speaker != "Unknown" else sentence
            key_points.append(label)
            if len(key_points) >= self.max_key_points:
                break

        decisions = self._extract_decisions(sentence_pairs)
        action_items = self._extract_action_items(sentence_pairs)

        return MeetingSummary(
            title=title,
            executive_summary=executive_summary or sentence_pairs[0][1],
            key_points=key_points,
            decisions=decisions,
            action_items=action_items,
            topics=topics,
            provider="local",
            model="extractive-v1",
        )

    def _extract_decisions(self, sentence_pairs: Sequence[tuple[str, str]]) -> list[str]:
        decisions: list[str] = []
        seen: set[str] = set()
        for _, sentence in sentence_pairs:
            if any(pattern.search(sentence) for pattern in _DECISION_PATTERNS):
                cleaned = re.sub(r"^DECISION\s*:\s*", "", sentence, flags=re.I).strip()
                key = cleaned.lower()
                if key not in seen:
                    seen.add(key)
                    decisions.append(cleaned)
        return decisions

    def _extract_action_items(self, sentence_pairs: Sequence[tuple[str, str]]) -> list[ActionItem]:
        items: list[ActionItem] = []
        seen: set[str] = set()
        for speaker, sentence in sentence_pairs:
            prefix_match = _ACTION_PREFIX_RE.match(sentence)
            is_action = prefix_match is not None or _ACTION_INLINE_RE.search(sentence) is not None
            if not is_action:
                continue
            task = _clean_action_task(prefix_match.group(1) if prefix_match else sentence)
            if not task:
                continue
            key = task.lower()
            if key in seen:
                continue
            seen.add(key)
            due_match = _DUE_DATE_RE.search(task)
            due_date = due_match.group(1) if due_match else None
            owner = _extract_owner(task, speaker)
            items.append(ActionItem(task=task, owner=owner, due_date=due_date, status="open"))
        return items


def _strip_code_fences(raw_text: str) -> str:
    stripped = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", stripped, flags=re.S)
    if fence_match:
        return fence_match.group(1)
    return stripped


class BYOKSummarizerClient:
    """Bring-Your-Own-Key HTTP client for OpenAI-compatible and Gemini REST APIs."""

    DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
    DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
    DEFAULT_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
    DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"

    def __init__(
        self,
        provider: str = "openai",
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout_seconds: int = 45,
        urlopen_fn: Callable[..., Any] | None = None,
    ) -> None:
        self.provider = provider.lower().strip()
        if self.provider not in {"openai", "gemini"}:
            raise ValueError(f"Unsupported BYOK provider '{provider}'. Expected 'openai' or 'gemini'.")
        self.api_key = api_key or self._resolve_env_key(self.provider)
        if model:
            self.model = model
        elif self.provider == "openai":
            self.model = self.DEFAULT_OPENAI_MODEL
        else:
            self.model = self.DEFAULT_GEMINI_MODEL

        if base_url:
            self.base_url = base_url.rstrip("/")
        elif self.provider == "openai":
            self.base_url = self.DEFAULT_OPENAI_BASE
        else:
            self.base_url = self.DEFAULT_GEMINI_BASE

        self.timeout_seconds = timeout_seconds
        self._urlopen = urlopen_fn or urllib.request.urlopen

    @staticmethod
    def _resolve_env_key(provider: str) -> str | None:
        if provider == "openai":
            return os.environ.get("OPENAI_API_KEY")
        if provider == "gemini":
            return os.environ.get("GEMINI_API_KEY")
        return None

    def _build_prompt(self, document: TranscriptDocument, title: str, notes: str) -> str:
        sections = [
            f"Meeting Title: {title}",
            "Return valid JSON ONLY matching this schema:",
            (
                '{"executive_summary": "string", "key_points": ["string"], '
                '"decisions": ["string"], "action_items": [{"task": "string", '
                '"owner": "string", "due_date": "string or null"}], "topics": ["string"]}'
            ),
        ]
        if notes.strip():
            sections.append(f"User Notes:\n{notes.strip()}")
        sections.append(f"Transcript:\n{document.plain_text}")
        return "\n\n".join(sections)

    def summarize(
        self,
        document: TranscriptDocument,
        title: str = "Meeting Summary",
        notes: str = "",
    ) -> MeetingSummary:
        if not self.api_key:
            env_var = "OPENAI_API_KEY" if self.provider == "openai" else "GEMINI_API_KEY"
            raise ValueError(f"Missing API key for provider '{self.provider}'. Set {env_var} or pass api_key.")

        prompt = self._build_prompt(document, title=title, notes=notes)
        if self.provider == "openai":
            raw_content = self._call_openai(prompt)
        else:
            raw_content = self._call_gemini(prompt)

        parsed = json.loads(_strip_code_fences(raw_content))
        parsed["title"] = title
        parsed["provider"] = self.provider
        parsed["model"] = self.model
        return MeetingSummary.from_dict(parsed)

    def _call_openai(self, prompt: str) -> str:
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": "You are a precise private meeting assistant. Output strictly JSON.",
                },
                {"role": "user", "content": prompt},
            ],
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        data = self._post_json(url, payload, headers)
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("OpenAI response did not include any choices.")
        return str(choices[0]["message"]["content"])

    def _call_gemini(self, prompt: str) -> str:
        url = f"{self.base_url}/models/{self.model}:generateContent?key={self.api_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }
        headers = {"Content-Type": "application/json"}
        data = self._post_json(url, payload, headers)
        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini response did not include any candidates.")
        parts = candidates[0].get("content", {}).get("parts") or []
        if not parts:
            raise RuntimeError("Gemini response did not include content parts.")
        return str(parts[0].get("text") or "")

    def _post_json(self, url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with self._urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else str(exc)
            raise RuntimeError(f"BYOK API request failed with HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"BYOK API network error: {exc.reason}") from exc
        return json.loads(raw)


def summarize_meeting(
    document: TranscriptDocument,
    title: str = "Meeting Summary",
    notes: str = "",
    provider: str = "local",
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    urlopen_fn: Callable[..., Any] | None = None,
) -> MeetingSummary:
    """Summarize a parsed TranscriptDocument using local extractive NLP or a BYOK provider."""
    normalized_provider = provider.lower().strip()
    if normalized_provider == "local":
        return LocalExtractiveSummarizer().summarize(document, title=title, notes=notes)

    client = BYOKSummarizerClient(
        provider=normalized_provider,
        api_key=api_key,
        model=model,
        base_url=base_url,
        urlopen_fn=urlopen_fn,
    )
    return client.summarize(document, title=title, notes=notes)
