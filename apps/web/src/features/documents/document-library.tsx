"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import {
  ApiError,
  deleteDocument,
  getDocument,
  getDocumentSource,
  getJob,
  retryDocument,
  uploadDocument,
} from "@/lib/api";
import type { Document, JobStatus } from "@/types/api";

const ACTIVE_DOCUMENT_STATUSES = new Set([
  "uploaded",
  "queued",
  "processing",
  "deleting",
]);

function isActiveJob(job: JobStatus | null | undefined): boolean {
  return job?.state === "pending" || job?.state === "running";
}

function pollDelay(updateCount: number): number {
  return Math.min(5000, 600 * 2 ** Math.min(updateCount, 4));
}

function statusLabel(status: Document["status"]): string {
  const labels: Record<Document["status"], string> = {
    uploaded: "Uploaded",
    queued: "Queued",
    processing: "Processing",
    ready: "Ready",
    failed: "Failed",
    deleting: "Deleting",
  };
  return labels[status];
}

function statusClass(status: Document["status"]): string {
  if (status === "ready") return "bg-emerald-100 text-emerald-900";
  if (status === "failed") return "bg-red-100 text-red-900";
  if (status === "deleting") return "bg-amber-100 text-amber-900";
  return "bg-slate-100 text-slate-800";
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return `${error.message} (${error.code})`;
  }
  return "Something went wrong. Try again.";
}

interface DocumentLibraryProps {
  workspaceId: string;
  token: string;
  documents: Document[];
  isLoading: boolean;
  isError: boolean;
  onReload: () => void;
}

export function DocumentLibrary({
  workspaceId,
  token,
  documents,
  isLoading,
  isError,
  onReload,
}: DocumentLibraryProps) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);

  const upload = useMutation({
    mutationFn: (file: File) => uploadDocument(workspaceId, file, token),
    onSuccess: async (response) => {
      setActionError(null);
      setUploadNotice("Upload accepted and queued for processing.");
      setSelectedId(response.document.id);
      if (inputRef.current) {
        inputRef.current.value = "";
      }
      await queryClient.invalidateQueries({
        queryKey: ["documents", workspaceId],
      });
    },
    onError: (error) => {
      setUploadNotice(null);
      setActionError(errorMessage(error));
    },
  });

  const remove = useMutation({
    mutationFn: (documentId: string) =>
      deleteDocument(workspaceId, documentId, token),
    onSuccess: async (_data, documentId) => {
      setActionError(null);
      if (selectedId === documentId) setSelectedId(null);
      await queryClient.invalidateQueries({
        queryKey: ["documents", workspaceId],
      });
    },
    onError: (error) => setActionError(errorMessage(error)),
  });

  const retry = useMutation({
    mutationFn: (documentId: string) =>
      retryDocument(workspaceId, documentId, token),
    onSuccess: async (_data, documentId) => {
      setActionError(null);
      setSelectedId(documentId);
      await queryClient.invalidateQueries({
        queryKey: ["documents", workspaceId],
      });
      await queryClient.invalidateQueries({
        queryKey: ["document", workspaceId, documentId],
      });
    },
    onError: (error) => setActionError(errorMessage(error)),
  });

  function startUpload(file: File | undefined) {
    if (!file) return;
    setUploadNotice(null);
    upload.mutate(file);
  }

  return (
    <section
      aria-labelledby="documents-heading"
      className="flex min-w-0 flex-col gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
    >
      <div className="flex items-center justify-between gap-3">
        <h2 id="documents-heading" className="text-lg font-semibold">
          Documents
        </h2>
        <button
          type="button"
          onClick={onReload}
          className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium"
        >
          Refresh
        </button>
      </div>

      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          startUpload(event.dataTransfer.files[0]);
        }}
        className={`rounded-lg border-2 border-dashed p-4 text-sm ${
          dragging ? "border-slate-900 bg-slate-50" : "border-slate-300"
        }`}
      >
        <label htmlFor="document-upload" className="block font-medium">
          Upload PDF, TXT or Markdown
        </label>
        <p className="mt-1 text-xs text-slate-600">
          Drop a file here or choose one. Max 20 MiB, 200 PDF pages.
        </p>
        <input
          ref={inputRef}
          id="document-upload"
          type="file"
          accept=".pdf,.txt,.md,application/pdf,text/plain,text/markdown"
          disabled={upload.isPending}
          onChange={(event) => startUpload(event.target.files?.[0])}
          className="mt-3 block w-full text-sm"
          aria-describedby="upload-status"
        />
        {upload.isPending ? (
          <p id="upload-status" role="status" className="mt-2 text-xs text-slate-600">
            Uploading...
          </p>
        ) : null}
      </div>
      {uploadNotice ? (
        <p id="upload-status" role="status" className="text-sm text-emerald-800">
          {uploadNotice}
        </p>
      ) : null}
      {actionError ? (
        <p role="alert" className="text-sm text-red-700">
          {actionError}
        </p>
      ) : null}

      {isLoading ? (
        <p role="status" className="text-sm text-slate-600">
          Loading documents...
        </p>
      ) : null}
      {isError ? (
        <div role="alert" className="text-sm text-red-700">
          <p>Could not load documents.</p>
          <button
            type="button"
            onClick={onReload}
            className="mt-1 rounded-md border border-red-300 px-2 py-1 text-xs"
          >
            Retry
          </button>
        </div>
      ) : null}
      {!isLoading && !isError && documents.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-300 p-4 text-sm text-slate-600">
          No documents yet. Upload a file to get started.
        </p>
      ) : null}

      {documents.length > 0 ? (
        <ul className="flex max-h-72 flex-col gap-2 overflow-y-auto">
          {documents.map((document) => (
            <li key={document.id}>
              <button
                type="button"
                onClick={() => setSelectedId(document.id)}
                aria-pressed={selectedId === document.id}
                className={`w-full rounded-lg border p-3 text-left ${
                  selectedId === document.id
                    ? "border-slate-900 bg-slate-50"
                    : "border-slate-200"
                }`}
              >
                <span className="block truncate text-sm font-medium">
                  {document.title}
                </span>
                <span className="mt-1 flex items-center gap-2 text-xs text-slate-600">
                  <span
                    className={`rounded-full px-2 py-0.5 ${statusClass(document.status)}`}
                  >
                    {statusLabel(document.status)}
                  </span>
                  <span>{formatSize(document.size_bytes)}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      {selectedId ? (
        <DocumentDetailPanel
          key={selectedId}
          workspaceId={workspaceId}
          token={token}
          documentId={selectedId}
          onRetry={() => retry.mutate(selectedId)}
          retrying={retry.isPending}
          onDelete={() => {
            if (
              typeof window === "undefined" ||
              window.confirm("Delete this document and its indexed content?")
            ) {
              remove.mutate(selectedId);
            }
          }}
          deleting={remove.isPending}
        />
      ) : null}
    </section>
  );
}

interface DocumentDetailPanelProps {
  workspaceId: string;
  token: string;
  documentId: string;
  onRetry: () => void;
  retrying: boolean;
  onDelete: () => void;
  deleting: boolean;
}

function DocumentDetailPanel({
  workspaceId,
  token,
  documentId,
  onRetry,
  retrying,
  onDelete,
  deleting,
}: DocumentDetailPanelProps) {
  const [sourceError, setSourceError] = useState<string | null>(null);
  const [sourcePending, setSourcePending] = useState(false);

  const detailQuery = useQuery({
    queryKey: ["document", workspaceId, documentId],
    queryFn: () => getDocument(workspaceId, documentId, token),
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return 1500;
      return ACTIVE_DOCUMENT_STATUSES.has(data.document.status)
        ? pollDelay(query.state.dataUpdateCount)
        : false;
    },
  });

  const jobId = detailQuery.data?.latest_job?.id ?? null;
  const jobQuery = useQuery({
    queryKey: ["job", workspaceId, jobId],
    queryFn: () => getJob(workspaceId, jobId as string, token),
    enabled: jobId !== null,
    refetchInterval: (query) =>
      isActiveJob(query.state.data) ? pollDelay(query.state.dataUpdateCount) : false,
  });

  const detail = detailQuery.data;
  const job = jobQuery.data ?? detail?.latest_job ?? null;
  const isActive =
    detail !== undefined &&
    (ACTIVE_DOCUMENT_STATUSES.has(detail.document.status) || isActiveJob(job));

  async function openSource() {
    setSourceError(null);
    setSourcePending(true);
    try {
      const source = await getDocumentSource(workspaceId, documentId, token);
      window.open(source.url, "_blank", "noopener,noreferrer");
    } catch {
      setSourceError("Could not open the source file.");
    } finally {
      setSourcePending(false);
    }
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm">
      <h3 className="font-semibold">Selected document</h3>
      {detailQuery.isPending ? (
        <p role="status" className="mt-2 text-xs text-slate-600">
          Loading details...
        </p>
      ) : null}
      {detailQuery.isError ? (
        <p role="alert" className="mt-2 text-xs text-red-700">
          Could not load document details.
        </p>
      ) : null}
      {detail ? (
        <>
          <p className="mt-1 break-words font-medium">{detail.document.title}</p>
          <p className="mt-1 text-xs text-slate-600">
            Status: {statusLabel(detail.document.status)}
            {detail.document.safe_error_code
              ? ` (${detail.document.safe_error_code})`
              : ""}
          </p>
          {job ? (
            <div className="mt-2 text-xs text-slate-700" aria-live="polite">
              <p>
                Job: {job.state} · stage {job.stage} · attempts {job.attempts}/
                {job.max_attempts}
              </p>
              {job.safe_error_code ? <p>Error: {job.safe_error_code}</p> : null}
            </div>
          ) : null}
          {isActive ? (
            <p role="status" className="mt-2 text-xs text-slate-600">
              Processing... progress refreshes automatically.
            </p>
          ) : null}
          <div className="mt-3 flex flex-wrap gap-2">
            {detail.document.status === "failed" ? (
              <button
                type="button"
                onClick={onRetry}
                disabled={retrying}
                className="rounded-md bg-slate-900 px-2.5 py-1 text-xs font-medium text-white disabled:opacity-60"
              >
                {retrying ? "Retrying..." : "Retry processing"}
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => void openSource()}
              disabled={sourcePending}
              className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium disabled:opacity-60"
            >
              {sourcePending ? "Opening..." : "Open original"}
            </button>
            <button
              type="button"
              onClick={onDelete}
              disabled={deleting}
              className="rounded-md border border-red-300 px-2.5 py-1 text-xs font-medium text-red-800 disabled:opacity-60"
            >
              {deleting ? "Deleting..." : "Delete"}
            </button>
          </div>
          {sourceError ? (
            <p role="alert" className="mt-2 text-xs text-red-700">
              {sourceError}
            </p>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
