"""Local-First Private Meeting AI Notepad (`anarlog`-lite)."""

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

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "ActionItem",
    "BYOKSummarizerClient",
    "LocalExtractiveSummarizer",
    "MeetingStore",
    "MeetingSummary",
    "TranscriptDocument",
    "TranscriptSegment",
    "WhisperCLIWrapper",
    "load_transcript_file",
    "parse_transcript",
    "summarize_meeting",
]
