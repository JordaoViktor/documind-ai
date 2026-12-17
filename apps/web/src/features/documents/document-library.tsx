"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileText,
  RefreshCw,
  Trash2,
  UploadCloud,
} from "lucide-react";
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
import { Skeleton, Spinner } from "@/components/ui/spinner";

const ACTIVE_DOCUMENT_STATUSES = new Set([
  "uploaded",
  "queued",
  "processing",
  "deleting",
]);
const JOB_STAGES = ["validating", "extracting", "embedding", "indexing"] as const;
const STAGE_LABELS: Record<string, string> = {
  validating: "Validating",
  extracting: "Extracting text",
  embedding: "Embedding chunks",
  indexing: "Indexing",
};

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

function statusTone(status: Document["status"]): string {
  if (status === "ready") return "bg-emerald-50 text-emerald-800 ring-emerald-200";
  if (status === "failed") return "bg-red-50 text-red-800 ring-red-200";
  if (status === "deleting") return "bg-amber-50 text-amber-800 ring-amber-200";
  return "bg-slate-100 text-slate-700 ring-slate-200";
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return `${error.message} (${error.code})`;
  }
  return "Something went wrong. Try again.";
}

function jobProgressPercent(job: JobStatus | null | undefined): number {
  if (!job) return 0;
  if (job.state === "succeeded") return 100;
  if (job.state === "failed" || job.state === "cancelled") return 100;
  const stageIndex = Math.max(0, JOB_STAGES.indexOf(job.stage as (typeof JOB_STAGES)[number]));
  const chunksTotal = Number(job.progress.chunks_total ?? 0);
  const chunksEmbedded = Number(job.progress.chunks_embedded ?? 0);
  if (job.stage === "embedding" && chunksTotal > 0) {
    return Math.round(((stageIndex + chunksEmbedded / chunksTotal) / JOB_STAGES.length) * 100);
  }
  return Math.round(((stageIndex + 1) / JOB_STAGES.length) * 100);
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
    if (!file || upload.isPending) return;
    setUploadNotice(null);
    setActionError(null);
    upload.mutate(file);
  }

  return (
    <section
      aria-labelledby="documents-heading"
      className="flex min-w-0 flex-col gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5"
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <span className="rounded-lg bg-slate-100 p-2 text-slate-700">
            <FileText className="h-5 w-5" aria-hidden="true" />
          </span>
          <div>
            <h2 id="documents-heading" className="text-lg font-semibold">
              Documents
            </h2>
            <p className="text-xs text-slate-500">
              {documents.length > 0
                ? `${documents.length} file${documents.length === 1 ? "" : "s"} in this workspace`
                : "Your workspace library"}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onReload}
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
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
        className={`relative rounded-xl border-2 border-dashed p-4 text-sm transition ${
          dragging
            ? "border-slate-900 bg-slate-50 ring-4 ring-slate-900/10"
            : "border-slate-300 bg-slate-50/40 hover:border-slate-400"
        }`}
      >
        <div className="flex flex-col items-center gap-2 text-center">
          <span
            className={`rounded-full p-2 ${
              dragging ? "bg-slate-900 text-white" : "bg-white text-slate-600 shadow-sm"
            }`}
          >
            {upload.isPending ? (
              <Spinner className="h-5 w-5 text-slate-600" />
            ) : (
              <UploadCloud className="h-5 w-5" aria-hidden="true" />
            )}
          </span>
          <label
            htmlFor="document-upload"
            className="cursor-pointer font-medium text-slate-900"
          >
            Upload PDF, TXT or Markdown
          </label>
          <p id="upload-help" className="text-xs text-slate-500">
            Drag and drop a file here or click to choose. Max 20 MiB, 200 PDF pages.
          </p>
          <input
            ref={inputRef}
            id="document-upload"
            type="file"
            accept=".pdf,.txt,.md,application/pdf,text/plain,text/markdown"
            disabled={upload.isPending}
            onChange={(event) => startUpload(event.target.files?.[0])}
            className="sr-only"
            aria-describedby="upload-help upload-status"
          />
        </div>
        {upload.isPending ? (
          <div
            id="upload-status"
            role="status"
            className="mt-3 flex items-center justify-center gap-2 text-xs font-medium text-slate-700"
          >
            <Spinner className="h-3.5 w-3.5" />
            Uploading and validating file...
          </div>
        ) : null}
      </div>

      {uploadNotice ? (
        <p
          id="upload-status"
          role="status"
          className="flex items-start gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-900 ring-1 ring-emerald-200"
        >
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          {uploadNotice}
        </p>
      ) : null}
      {actionError ? (
        <p
          role="alert"
          className="flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 ring-1 ring-red-200"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          {actionError}
        </p>
      ) : null}

      {isLoading ? (
        <div role="status" aria-label="Loading documents" className="flex flex-col gap-2">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      ) : null}
      {isError ? (
        <div
          role="alert"
          className="flex items-start justify-between gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 ring-1 ring-red-200"
        >
          <span className="inline-flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            Could not load documents.
          </span>
          <button
            type="button"
            onClick={onReload}
            className="rounded-md border border-red-300 px-2 py-1 text-xs font-medium"
          >
            Retry
          </button>
        </div>
      ) : null}
      {!isLoading && !isError && documents.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-slate-300 p-6 text-center">
          <FileText className="h-8 w-8 text-slate-400" aria-hidden="true" />
          <p className="text-sm font-medium text-slate-700">No documents yet</p>
          <p className="text-xs text-slate-500">
            Upload a PDF, TXT or Markdown file to start asking questions.
          </p>
        </div>
      ) : null}

      {documents.length > 0 ? (
        <ul className="flex max-h-72 flex-col gap-2 overflow-y-auto pr-1">
          {documents.map((document) => {
            const active = ACTIVE_DOCUMENT_STATUSES.has(document.status);
            const selected = selectedId === document.id;
            return (
              <li key={document.id}>
                <button
                  type="button"
                  onClick={() => setSelectedId(document.id)}
                  aria-pressed={selected}
                  className={`group flex w-full items-start gap-3 rounded-xl border p-3 text-left transition ${
                    selected
                      ? "border-slate-900 bg-slate-50 shadow-sm"
                      : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/70"
                  }`}
                >
                  <span
                    className={`mt-0.5 rounded-lg p-2 ${
                      selected
                        ? "bg-slate-900 text-white"
                        : "bg-slate-100 text-slate-600 group-hover:bg-white"
                    }`}
                  >
                    <FileText className="h-4 w-4" aria-hidden="true" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium text-slate-900">
                      {document.title}
                    </span>
                    <span className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium ring-1 ${statusTone(document.status)}`}
                      >
                        {active ? (
                          <Spinner className="h-3 w-3" />
                        ) : (
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${
                              document.status === "ready"
                                ? "bg-emerald-600"
                                : "bg-red-600"
                            }`}
                            aria-hidden="true"
                          />
                        )}
                        {statusLabel(document.status)}
                      </span>
                      <span>{formatSize(document.size_bytes)}</span>
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3 w-3" aria-hidden="true" />
                        {formatDate(document.updated_at)}
                      </span>
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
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
          onDelete={() => remove.mutate(selectedId)}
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
  const [confirmDelete, setConfirmDelete] = useState(false);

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
  const percent = jobProgressPercent(job);
  const stageIndex = job
    ? Math.max(0, JOB_STAGES.indexOf(job.stage as (typeof JOB_STAGES)[number]))
    : 0;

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
    <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-4 text-sm">
      <div className="flex items-center gap-2">
        <FileText className="h-4 w-4 text-slate-500" aria-hidden="true" />
        <h3 className="font-semibold">Selected document</h3>
      </div>
      {detailQuery.isPending ? (
        <div role="status" aria-label="Loading document details" className="mt-3 space-y-2">
          <Skeleton className="h-4 w-2/3" />
          <Skeleton className="h-3 w-1/3" />
        </div>
      ) : null}
      {detailQuery.isError ? (
        <p role="alert" className="mt-2 text-xs text-red-700">
          Could not load document details.
        </p>
      ) : null}
      {detail ? (
        <>
          <p className="mt-2 break-words font-medium">{detail.document.title}</p>
          <p className="mt-1 text-xs text-slate-600">
            Status:{" "}
            <span className="font-medium text-slate-800">
              {statusLabel(detail.document.status)}
            </span>
            {detail.document.safe_error_code
              ? ` (${detail.document.safe_error_code})`
              : ""}
          </p>

          {job && (isActive || detail.document.status === "failed") ? (
            <div className="mt-3 rounded-lg border border-slate-200 bg-white p-3">
              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="inline-flex items-center gap-1.5 font-medium text-slate-800">
                  {isActive ? (
                    <Spinner className="h-3.5 w-3.5" />
                  ) : (
                    <AlertCircle className="h-3.5 w-3.5 text-red-600" aria-hidden="true" />
                  )}
                  {job.state === "failed"
                    ? "Processing failed"
                    : STAGE_LABELS[job.stage] ?? job.stage}
                </span>
                <span className="text-slate-500">
                  attempt {job.attempts}/{job.max_attempts}
                </span>
              </div>
              <div
                className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100"
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={percent}
                aria-label="Document processing progress"
              >
                <div
                  className={`h-full rounded-full transition-all duration-500 ${
                    job.state === "failed" ? "bg-red-500" : "bg-slate-900"
                  }`}
                  style={{ width: `${percent}%` }}
                />
              </div>
              {isActive ? (
                <div className="mt-3 grid grid-cols-4 gap-1">
                  {JOB_STAGES.map((stage, index) => (
                    <div
                      key={stage}
                      className={`flex flex-col items-center gap-1 text-[10px] ${
                        index <= stageIndex ? "text-slate-800" : "text-slate-400"
                      }`}
                    >
                      <span
                        className={`h-1.5 w-full rounded-full ${
                          index < stageIndex
                            ? "bg-slate-900"
                            : index === stageIndex
                              ? "animate-pulse bg-slate-600"
                              : "bg-slate-200"
                        }`}
                        aria-hidden="true"
                      />
                      {STAGE_LABELS[stage]}
                    </div>
                  ))}
                </div>
              ) : null}
              {job.safe_error_code ? (
                <p className="mt-2 flex items-center gap-1.5 text-xs text-red-700">
                  <AlertCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  Error: {job.safe_error_code}
                </p>
              ) : null}
            </div>
          ) : null}

          {isActive ? (
            <p role="status" className="mt-2 flex items-center gap-1.5 text-xs text-slate-600">
              <Spinner className="h-3 w-3" />
              Processing... progress refreshes automatically.
            </p>
          ) : null}

          <div className="mt-3 flex flex-wrap gap-2">
            {detail.document.status === "failed" ? (
              <button
                type="button"
                onClick={onRetry}
                disabled={retrying}
                className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-60"
              >
                {retrying ? (
                  <Spinner className="h-3.5 w-3.5" />
                ) : (
                  <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                {retrying ? "Retrying..." : "Retry processing"}
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => void openSource()}
              disabled={sourcePending}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium hover:bg-slate-50 disabled:opacity-60"
            >
              {sourcePending ? (
                <Spinner className="h-3.5 w-3.5" />
              ) : (
                <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              {sourcePending ? "Opening..." : "Open original"}
            </button>
            {!confirmDelete ? (
              <button
                type="button"
                onClick={() => setConfirmDelete(true)}
                disabled={deleting}
                className="inline-flex items-center gap-1.5 rounded-md border border-red-300 bg-white px-2.5 py-1.5 text-xs font-medium text-red-800 hover:bg-red-50 disabled:opacity-60"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                Delete
              </button>
            ) : null}
          </div>

          {confirmDelete ? (
            <div
              role="alertdialog"
              aria-label="Confirm document deletion"
              className="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-900"
            >
              <p className="font-medium">Delete this document and its indexed content?</p>
              <div className="mt-2 flex gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setConfirmDelete(false);
                    onDelete();
                  }}
                  disabled={deleting}
                  className="inline-flex items-center gap-1.5 rounded-md bg-red-700 px-2.5 py-1.5 font-medium text-white hover:bg-red-800 disabled:opacity-60"
                >
                  {deleting ? <Spinner className="h-3 w-3" /> : null}
                  {deleting ? "Deleting..." : "Confirm delete"}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDelete(false)}
                  className="rounded-md border border-red-300 bg-white px-2.5 py-1.5 font-medium"
                >
                  Cancel
                </button>
              </div>
            </div>
          ) : null}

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
