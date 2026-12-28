import type {
  Collection,
  CollectionDetail,
  Conversation,
  DashboardSummary,
  Document,
  DocumentDetail,
  DocumentList,
  EvaluationDataset,
  EvaluationExport,
  EvaluationRun,
  Job,
  JobList,
  PublicUsageLimits,
  UsageSummary,
} from "./types";
import { getAccessToken } from "../auth/supabase";
import { runtimeConfig } from "../runtime-config";

export const API_BASE_URL = runtimeConfig.apiBaseUrl;

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function apiUrl(path: string): string {
  if (!API_BASE_URL) {
    throw new ApiError(runtimeConfig.error ?? "The backend API URL is not configured.", 0);
  }
  return `${API_BASE_URL}${path}`;
}

async function authenticatedFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (runtimeConfig.hosted) headers.set("Authorization", `Bearer ${await getAccessToken()}`);
  return fetch(input, { ...init, headers });
}

async function request<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData) && init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  headers.set("Accept", "application/json");
  const response = await authenticatedFetch(apiUrl(path), { ...init, headers });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const detail =
      typeof body === "object" && body !== null && "detail" in body
        ? (body as { detail: unknown }).detail
        : null;
    throw new ApiError(
      typeof detail === "string"
        ? detail
        : `Request failed (${response.status})`,
      response.status,
    );
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  body: JSON.stringify(body),
});

export const api = {
  health: () => request<{ status: string }>("/health/ready"),
  dashboard: () => request<DashboardSummary>("/api/v1/dashboard/summary"),
  usage: () => request<UsageSummary>("/api/v1/usage/summary"),
  usageLimits: () => request<PublicUsageLimits>("/api/v1/usage/limits"),
  documents: (options: {
    search?: string;
    collection_id?: string;
    limit?: number;
    offset?: number;
  } = {}) => {
    const query = new URLSearchParams({ limit: String(options.limit ?? 100) });
    if (options.offset) query.set("offset", String(options.offset));
    if (options.search) query.set("search", options.search);
    if (options.collection_id) query.set("collection_id", options.collection_id);
    return request<DocumentList>(`/api/v1/documents?${query}`);
  },
  document: (id: string) => request<DocumentDetail>(`/api/v1/documents/${id}`),
  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Document>("/api/v1/documents", { method: "POST", body: form });
  },
  deleteDocument: (id: string) =>
    request<void>(`/api/v1/documents/${id}`, { method: "DELETE" }),
  indexDocument: (id: string) =>
    request<Job>(`/api/v1/documents/${id}/index`, { method: "POST" }),
  collections: () =>
    request<{ items: Collection[] }>("/api/v1/collections"),
  collection: (id: string) =>
    request<CollectionDetail>(`/api/v1/collections/${id}`),
  createCollection: (name: string, description: string) =>
    request<Collection>(
      "/api/v1/collections",
      json({ name, description: description || null }),
    ),
  updateCollection: (
    id: string,
    body: { name?: string; description?: string | null },
  ) =>
    request<Collection>(`/api/v1/collections/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteCollection: (id: string) =>
    request<void>(`/api/v1/collections/${id}`, { method: "DELETE" }),
  addDocumentToCollection: (collectionId: string, documentId: string) =>
    request<{ collection_id: string; document_id: string; created_at: string }>(
      `/api/v1/collections/${collectionId}/documents/${documentId}`,
      { method: "PUT" },
    ),
  removeDocumentFromCollection: (collectionId: string, documentId: string) =>
    request<void>(
      `/api/v1/collections/${collectionId}/documents/${documentId}`,
      { method: "DELETE" },
    ),
  conversations: () =>
    request<{ items: Conversation[] }>("/api/v1/conversations"),
  createConversation: (collectionId?: string | null) =>
    request<Conversation>(
      "/api/v1/conversations",
      json({ title: "New conversation", collection_id: collectionId ?? null }),
    ),
  conversation: (id: string) =>
    request<Conversation & { messages: import("./types").Message[] }>(
      `/api/v1/conversations/${id}`,
    ),
  renameConversation: (id: string, title: string) =>
    request<Conversation>(`/api/v1/conversations/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  deleteConversation: (id: string) =>
    request<void>(`/api/v1/conversations/${id}`, { method: "DELETE" }),
  messages: (id: string) =>
    request<{ items: import("./types").Message[] }>(
      `/api/v1/conversations/${id}/messages`,
    ),
  streamMessage: (id: string, question: string, signal: AbortSignal) =>
    authenticatedFetch(apiUrl(`/api/v1/conversations/${id}/messages/stream`), {
      method: "POST",
      headers: { Accept: "text/event-stream", "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
      signal,
    }),
  jobs: () => request<JobList>("/api/v1/jobs?limit=100"),
  cancelJob: (id: string) =>
    request<Job>(`/api/v1/jobs/${id}/cancel`, { method: "POST" }),
  retryJob: (id: string) =>
    request<Job>(`/api/v1/jobs/${id}/retry`, { method: "POST" }),
  evaluations: () =>
    request<{ items: EvaluationRun[] }>("/api/v1/evaluations"),
  evaluationDataset: () =>
    request<EvaluationDataset>("/api/v1/evaluations/dataset"),
  createEvaluation: (name: string) =>
    request<EvaluationRun>("/api/v1/evaluations", json({ name })),
  evaluation: (id: string) =>
    request<EvaluationRun>(`/api/v1/evaluations/${id}`),
  evaluationExport: (id: string) =>
    request<EvaluationExport>(
      `/api/v1/evaluations/${id}/export?format=json`,
    ),
  downloadEvaluationCsv: async (id: string) => {
    const response = await authenticatedFetch(
      apiUrl(`/api/v1/evaluations/${id}/export?format=csv`),
    );
    if (!response.ok) throw new ApiError("Could not export evaluation CSV", response.status);
    return response.blob();
  },
};

export async function assertResponse(response: Response): Promise<void> {
  if (response.ok) return;
  const body: unknown = await response.json().catch(() => null);
  const detail =
    typeof body === "object" && body !== null && "detail" in body
      ? (body as { detail: unknown }).detail
      : null;
  throw new ApiError(
    typeof detail === "string" ? detail : `Request failed (${response.status})`,
    response.status,
  );
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Your browser session expired or could not be verified. Reconnect and try again.";
    if (error.status === 413) return "This document is larger than the 5 MB upload limit.";
    if (error.status === 429) return "You reached a daily demo limit. Please try again tomorrow.";
    if (error.status === 404) return "This item was not found. Its document may have expired or been deleted.";
    if (error.status === 503) return "The backend or hosted AI is waking up or temporarily unavailable. Try again shortly.";
  }
  return error instanceof Error ? error.message : "Something went wrong.";
}
