import { parseSseBuffer } from "@/lib/sse";
import type {
  Conversation,
  Document,
  DocumentDetail,
  DocumentUploadResponse,
  FeedbackResult,
  FinalAnswerEvent,
  JobStatus,
  Message,
  ReadyHealth,
  SignedSourceResponse,
} from "@/types/api";
import type { Workspace } from "@/types/workspace";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

async function parseError(response: Response): Promise<ApiError> {
  try {
    const body = (await response.json()) as { code?: string; message?: string };
    return new ApiError(
      response.status,
      body.code ?? "request_failed",
      body.message ?? "Request failed",
    );
  } catch {
    return new ApiError(response.status, "request_failed", "Request failed");
  }
}

async function request<T>(
  path: string,
  token: string | null,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    headers,
    cache: "no-store",
  });
  if (!response.ok) {
    throw await parseError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export async function getReadyHealth(): Promise<ReadyHealth> {
  const response = await fetch(`${API_URL}/health/ready`, { cache: "no-store" });
  if (!response.ok) {
    throw await parseError(response);
  }
  return (await response.json()) as ReadyHealth;
}

export async function listWorkspaces(token: string): Promise<Workspace[]> {
  return request<Workspace[]>("/api/v1/workspaces", token);
}

export async function createWorkspace(
  name: string,
  token: string,
): Promise<Workspace> {
  return request<Workspace>("/api/v1/workspaces", token, {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export async function deleteWorkspace(
  workspaceId: string,
  token: string,
): Promise<void> {
  await request<void>(`/api/v1/workspaces/${workspaceId}`, token, {
    method: "DELETE",
  });
}

export async function listDocuments(
  workspaceId: string,
  token: string,
): Promise<Document[]> {
  return request<Document[]>(
    `/api/v1/workspaces/${workspaceId}/documents?limit=100`,
    token,
  );
}

export async function uploadDocument(
  workspaceId: string,
  file: File,
  token: string,
): Promise<DocumentUploadResponse> {
  const form = new FormData();
  form.append("file", file);
  return request<DocumentUploadResponse>(
    `/api/v1/workspaces/${workspaceId}/documents`,
    token,
    { method: "POST", body: form },
  );
}

export async function getDocument(
  workspaceId: string,
  documentId: string,
  token: string,
): Promise<DocumentDetail> {
  return request<DocumentDetail>(
    `/api/v1/workspaces/${workspaceId}/documents/${documentId}`,
    token,
  );
}

export async function deleteDocument(
  workspaceId: string,
  documentId: string,
  token: string,
): Promise<void> {
  await request<void>(
    `/api/v1/workspaces/${workspaceId}/documents/${documentId}`,
    token,
    { method: "DELETE" },
  );
}

export async function retryDocument(
  workspaceId: string,
  documentId: string,
  token: string,
): Promise<DocumentUploadResponse> {
  return request<DocumentUploadResponse>(
    `/api/v1/workspaces/${workspaceId}/documents/${documentId}/retry`,
    token,
    { method: "POST" },
  );
}

export async function getDocumentSource(
  workspaceId: string,
  documentId: string,
  token: string,
): Promise<SignedSourceResponse> {
  return request<SignedSourceResponse>(
    `/api/v1/workspaces/${workspaceId}/documents/${documentId}/source`,
    token,
  );
}

export async function getJob(
  workspaceId: string,
  jobId: string,
  token: string,
): Promise<JobStatus> {
  return request<JobStatus>(
    `/api/v1/workspaces/${workspaceId}/jobs/${jobId}`,
    token,
  );
}

export async function listConversations(
  workspaceId: string,
  token: string,
): Promise<Conversation[]> {
  return request<Conversation[]>(
    `/api/v1/workspaces/${workspaceId}/conversations?limit=100`,
    token,
  );
}

export async function createConversation(
  workspaceId: string,
  token: string,
  title?: string,
): Promise<Conversation> {
  return request<Conversation>(
    `/api/v1/workspaces/${workspaceId}/conversations`,
    token,
    { method: "POST", body: JSON.stringify({ title: title ?? null }) },
  );
}

export async function listMessages(
  workspaceId: string,
  conversationId: string,
  token: string,
): Promise<Message[]> {
  return request<Message[]>(
    `/api/v1/workspaces/${workspaceId}/conversations/${conversationId}/messages`,
    token,
  );
}

export async function sendFeedback(
  workspaceId: string,
  messageId: string,
  rating: 1 | -1,
  token: string,
  comment?: string,
): Promise<FeedbackResult> {
  return request<FeedbackResult>(
    `/api/v1/workspaces/${workspaceId}/messages/${messageId}/feedback`,
    token,
    {
      method: "POST",
      body: JSON.stringify({ rating, comment: comment ?? null }),
    },
  );
}

export interface StreamHandlers {
  onStatus: (stage: string, payload: Record<string, unknown>) => void;
  onDelta?: (text: string, reset: boolean) => void;
  onFinal: (final: FinalAnswerEvent) => void;
  onError: (error: { code: string; message: string; request_id?: string }) => void;
}

export async function streamQuestion(
  workspaceId: string,
  conversationId: string,
  payload: { question: string; document_ids?: string[] },
  token: string,
  handlers: StreamHandlers,
  signal: AbortSignal,
): Promise<void> {
  const response = await fetch(
    `${API_URL}/api/v1/workspaces/${workspaceId}/conversations/${conversationId}/messages`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify({
        question: payload.question,
        document_ids: payload.document_ids ?? null,
        client_request_id:
          typeof crypto !== "undefined" && "randomUUID" in crypto
            ? crypto.randomUUID()
            : null,
      }),
      signal,
      cache: "no-store",
    },
  );
  if (!response.ok) {
    throw await parseError(response);
  }
  if (!response.body) {
    throw new ApiError(502, "stream_unavailable", "Streaming is unavailable");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let receivedFinal = false;
  while (true) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    buffer += decoder.decode(value, { stream: true });
    const parsed = parseSseBuffer(buffer);
    buffer = parsed.rest;
    for (const event of parsed.events) {
      const data = JSON.parse(event.data) as Record<string, unknown>;
      if (event.event === "status") {
        handlers.onStatus(String(data.stage ?? "processing"), data);
      } else if (event.event === "delta") {
        handlers.onDelta?.(
          typeof data.text === "string" ? data.text : "",
          data.reset === true,
        );
      } else if (event.event === "final") {
        receivedFinal = true;
        handlers.onFinal(data as unknown as FinalAnswerEvent);
      } else if (event.event === "error") {
        handlers.onError({
          code: String(data.code ?? "generation_failed"),
          message: String(data.message ?? "Could not generate an answer"),
          request_id: typeof data.request_id === "string" ? data.request_id : undefined,
        });
      }
    }
  }
  if (!receivedFinal) {
    throw new ApiError(502, "stream_incomplete", "Answer stream ended unexpectedly");
  }
}
