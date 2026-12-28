export type ProcessingStatus = "pending" | "processing" | "ready" | "failed";
export type ProcessingStage =
  | "uploaded"
  | "queued"
  | "extracting_text"
  | "chunking"
  | "generating_embeddings"
  | "indexing"
  | "ready"
  | "failed";
export type RetrievalMode = "vector" | "bm25" | "hybrid";
export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";
export type JobType = "document_index" | "evaluation";

export interface Document {
  id: string;
  filename: string;
  original_filename: string;
  file_type: string;
  file_size: number;
  processing_status: ProcessingStatus;
  processing_stage: ProcessingStage;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentDetail extends Document {
  extracted_text: string | null;
}

export interface DocumentList {
  items: Document[];
  total: number;
  limit: number;
  offset: number;
}

export interface Collection {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
  updated_at: string;
}

export interface CollectionDetail extends Collection {
  documents: Document[];
}

export interface Conversation {
  id: string;
  collection_id: string | null;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface PersistedCitation {
  id: string;
  chunk_id: string;
  document_id: string;
  quoted_evidence: string;
  created_at: string;
}

export interface Message {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  input_tokens: number | null;
  output_tokens: number | null;
  created_at: string;
  citations: PersistedCitation[];
}

export interface Citation {
  source_id: string;
  chunk_id: string;
  document_id: string;
  filename: string;
  page_number: number | null;
  section_heading: string | null;
  quoted_evidence: string;
}

export interface ProviderUsage {
  provider: string;
  model: string;
  input_tokens: number | null;
  output_tokens: number | null;
}

export interface ChatResponse {
  assistant_message: Message;
  answer: string;
  citations: Citation[];
  retrieved_sources: Citation[];
  retrieval_mode: RetrievalMode;
  insufficient_evidence: boolean;
  timings_ms: Record<string, number | null>;
  provider_usage: ProviderUsage | null;
  reranker_fallback: boolean;
  cache_hit: boolean;
}

export interface Job {
  id: string;
  job_type: JobType;
  status: JobStatus;
  document_id: string | null;
  evaluation_run_id: string | null;
  payload: Record<string, unknown>;
  result: Record<string, unknown> | null;
  attempt_count: number;
  max_attempts: number;
  lease_expires_at: string | null;
  next_run_at: string;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface JobList {
  items: Job[];
  limit: number;
  offset: number;
}

export interface EvaluationRun {
  id: string;
  name: string;
  configuration: Record<string, unknown>;
  started_at: string;
  completed_at: string | null;
  status: "pending" | "running" | "completed" | "failed";
  job_id: string | null;
}

export interface EvaluationRow {
  question: string;
  expected_answer: string | null;
  actual_answer: string | null;
  expected_source: string | null;
  retrieved_sources: unknown[];
  hit_rate: number | null;
  precision_at_k: number | null;
  recall_at_k: number | null;
  mrr: number | null;
  ndcg_at_k: number | null;
  answer_token_f1: number | null;
  citation_validity: boolean | null;
  faithfulness_score: number | null;
  correctness_score: number | null;
}

export interface EvaluationExport {
  run: EvaluationRun;
  results: EvaluationRow[];
}

export interface EvaluationDataset {
  version: string;
  cases: Array<{
    question: string;
    expected_answer: string | null;
    expected_source: string | null;
    [key: string]: unknown;
  }>;
}

export interface UsageSummary {
  window_hours: number;
  total_requests: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost: string | number | null;
  average_latency_ms: number | null;
  cache_hits: number;
}

export interface PublicUsageLimits {
  active_documents: number;
  max_active_documents: number;
  max_upload_size_mb: number;
  max_pdf_pages: number | null;
  questions_used_today: number;
  max_questions_per_day: number;
  document_lifetime_hours: number;
}

export interface DashboardSummary {
  usage: UsageSummary;
  document_status_counts: Record<string, number>;
  job_status_counts: Record<string, number>;
}
