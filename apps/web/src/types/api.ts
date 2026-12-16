export interface Document {
  id: string;
  workspace_id: string;
  uploaded_by: string;
  title: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  status: "uploaded" | "queued" | "processing" | "ready" | "failed" | "deleting";
  active_version: number | null;
  safe_error_code: string | null;
  created_at: string;
  updated_at: string;
}

export interface JobStatus {
  id: string;
  workspace_id: string;
  document_id: string;
  version_id: string;
  state: "pending" | "running" | "succeeded" | "failed" | "cancelled";
  attempts: number;
  max_attempts: number;
  stage: string;
  progress: Record<string, unknown>;
  safe_error_code: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentDetail {
  document: Document;
  latest_job: JobStatus | null;
}

export interface DocumentUploadResponse {
  document: Document;
  job_id: string;
}

export interface SignedSourceResponse {
  url: string;
  expires_in: number;
}

export interface Conversation {
  id: string;
  workspace_id: string;
  user_id: string;
  title: string;
  created_at: string;
}

export interface MessageSource {
  citation_label: string;
  document_id: string | null;
  version_id: string | null;
  chunk_id: string | null;
  page_start: number | null;
  page_end: number | null;
  excerpt: string;
}

export interface Message {
  id: string;
  conversation_id: string;
  workspace_id: string;
  role: "user" | "assistant";
  content: string;
  model: string | null;
  request_id: string | null;
  state: string;
  latency_ms: number | null;
  created_at: string;
  sources: MessageSource[];
}

export interface Citation {
  label: string;
  document_id: string;
  document_title: string;
  version: number;
  version_id: string;
  chunk_id: string;
  page_start: number | null;
  page_end: number | null;
  excerpt: string;
}

export interface FinalAnswerEvent {
  answer: string;
  grounded: boolean;
  citations: Citation[];
  request_id: string;
  timings: Record<string, number>;
  message_id: string | null;
  conversation_id: string;
  model: string;
}

export interface FeedbackResult {
  id: string;
  message_id: string;
  rating: number;
  comment: string | null;
  updated_at: string;
}

export interface ReadyHealth {
  status: string;
  checks: Record<string, string>;
}
