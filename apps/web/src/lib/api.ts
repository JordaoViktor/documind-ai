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

export async function listWorkspaces(accessToken: string): Promise<Workspace[]> {
  const response = await fetch(`${API_URL}/api/v1/workspaces`, {
    headers: { Authorization: `Bearer ${accessToken}` },
    cache: "no-store",
  });
  if (!response.ok) {
    throw await parseError(response);
  }
  return (await response.json()) as Workspace[];
}

export async function createWorkspace(name: string, accessToken: string): Promise<Workspace> {
  const response = await fetch(`${API_URL}/api/v1/workspaces`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ name }),
  });
  if (!response.ok) {
    throw await parseError(response);
  }
  return (await response.json()) as Workspace;
}
