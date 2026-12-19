"""Local-First Private Meeting AI Notepad (`anarlog`-lite)."""

from .demo import DEMO_MEETINGS, seed_demo_meetings
from .mcp_server import MeetingMCPServer
from .storage import MeetingStore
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
    load_transcript_file,
    parse_transcript,
)

__version__ = "0.2.0"

__all__ = [
    "__version__",
    "DEMO_MEETINGS",
    "ActionItem",
    "BYOKSummarizerClient",
    "LocalExtractiveSummarizer",
    "MeetingMCPServer",
    "MeetingStore",
    "MeetingSummary",
    "TranscriptDocument",
    "TranscriptSegment",
    "WhisperCLIWrapper",
    "load_transcript_file",
    "parse_transcript",
    "seed_demo_meetings",
    "summarize_meeting",
]
