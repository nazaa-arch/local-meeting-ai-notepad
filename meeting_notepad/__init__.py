"""Local-First Private Meeting AI Notepad (`anarlog`-lite)."""

from .demo import DEMO_MEETINGS, seed_demo_meetings
from .digest import DailyDigest, generate_daily_digest, render_digest_markdown
from .mcp_server import MeetingMCPServer
from .storage import BatchIngestReport, MeetingStore
from .summarizer import (
    ActionItem,
    BYOKSummarizerClient,
    LocalExtractiveSummarizer,
    MeetingSummary,
    summarize_meeting,
)
from .transcriber import (
    TranscriptDocument,
    TranscriptSegment,
    WhisperCLIWrapper,
    export_transcript,
    load_transcript_file,
    parse_transcript,
)

__version__ = "0.3.0"

__all__ = [
    "__version__",
    "DEMO_MEETINGS",
    "ActionItem",
    "BYOKSummarizerClient",
    "BatchIngestReport",
    "DailyDigest",
    "LocalExtractiveSummarizer",
    "MeetingMCPServer",
    "MeetingStore",
    "MeetingSummary",
    "TranscriptDocument",
    "TranscriptSegment",
    "WhisperCLIWrapper",
    "export_transcript",
    "generate_daily_digest",
    "load_transcript_file",
    "parse_transcript",
    "render_digest_markdown",
    "seed_demo_meetings",
    "summarize_meeting",
]
