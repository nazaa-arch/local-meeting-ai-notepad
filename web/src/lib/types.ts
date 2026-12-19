export type SummaryProvider = "local" | "openai" | "gemini";

export interface ActionItem {
  id: number;
  meeting_id: number;
  owner: string;
  task: string;
  due_date: string | null;
  status: "open" | "done";
  created_at: string;
}

export interface DecisionItem {
  id: number;
  text: string;
  created_at: string;
}

export interface TranscriptSegment {
  id: number;
  seq: number;
  start_seconds: number;
  end_seconds: number;
  timestamp_label: string;
  speaker: string;
  text: string;
}

export interface MeetingSummary {
  title: string;
  executive_summary: string;
  key_points: string[];
  decisions: string[];
  action_items: Array<{
    task: string;
    owner: string;
    due_date: string | null;
    status: "open" | "done";
  }>;
  topics: string[];
  provider: string;
  model: string;
}

export interface MeetingListItem {
  id: number;
  title: string;
  created_at: string;
  source_file: string | null;
  transcript_format: string;
  duration_seconds: number;
  participants: string[];
  has_summary: boolean;
  segment_count: number;
  open_action_items: number;
}

export interface MeetingDetail {
  id: number;
  title: string;
  created_at: string;
  source_file: string | null;
  transcript_format: string;
  duration_seconds: number;
  participants: string[];
  notes: string;
  summary: MeetingSummary | null;
  segments: TranscriptSegment[];
  action_items: ActionItem[];
  decisions: DecisionItem[];
}

export interface SearchHit {
  meeting_id: number;
  chunk_type: string;
  title: string;
  speaker: string;
  snippet: string;
  rank: number;
}
