"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  ChevronLeft,
  FolderOpen,
  LogOut,
  Settings,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import {
  ApiError,
  deleteWorkspace,
  getReadyHealth,
  listDocuments,
  listWorkspaces,
} from "@/lib/api";
import { getAccessToken, getSupabaseBrowserClient } from "@/lib/supabase/client";
import { DocumentLibrary } from "@/features/documents/document-library";
import { ChatPanel } from "@/features/chat/chat-panel";
import { Skeleton, Spinner } from "@/components/ui/spinner";

const ACTIVE_STATUSES = new Set(["uploaded", "queued", "processing", "deleting"]);

function documentsPollInterval(data: Array<{ status: string }> | undefined, count: number) {
  if (data?.some((document) => ACTIVE_STATUSES.has(document.status))) {
    return Math.min(5000, 800 * 2 ** Math.min(count, 4));
  }
  return false;
}

export function WorkspaceApp({ workspaceId }: { workspaceId: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [token, setToken] = useState<string | null>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    getAccessToken()
      .then((value) => {
        if (active) setToken(value);
      })
      .catch(() => {
        if (active) {
          setSessionError("Session expired. Redirecting to sign in...");
          router.push("/login");
        }
      });
    return () => {
      active = false;
    };
  }, [router]);

  const workspacesQuery = useQuery({
    queryKey: ["workspaces", token],
    queryFn: () => listWorkspaces(token as string),
    enabled: token !== null,
  });

  const documentsQuery = useQuery({
    queryKey: ["documents", workspaceId],
    queryFn: () => listDocuments(workspaceId, token as string),
    enabled: token !== null,
    refetchInterval: (query) =>
      documentsPollInterval(query.state.data, query.state.dataUpdateCount),
  });

  const healthQuery = useQuery({
    queryKey: ["health-ready"],
    queryFn: getReadyHealth,
    enabled: showSettings,
  });

  const workspaceName =
    workspacesQuery.data?.find((workspace) => workspace.id === workspaceId)?.name ??
    "Workspace";

  const deleteMutation = useMutation({
    mutationFn: () => deleteWorkspace(workspaceId, token as string),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["workspaces"] });
      router.push("/workspaces");
      router.refresh();
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === "forbidden") {
        setDeleteError("Only workspace owners can delete this workspace.");
      } else if (error instanceof ApiError) {
        setDeleteError(`${error.message} (${error.code})`);
      } else {
        setDeleteError("Could not delete workspace. Try again.");
      }
    },
  });

  async function signOut() {
    await getSupabaseBrowserClient().auth.signOut();
    router.push("/login");
    router.refresh();
  }

  if (sessionError) {
    return (
      <main className="mx-auto max-w-3xl px-6 py-16">
        <p
          role="alert"
          className="flex items-center gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          <AlertCircle className="h-4 w-4" aria-hidden="true" />
          {sessionError}
        </p>
      </main>
    );
  }

  if (!token) {
    return (
      <main className="mx-auto flex min-h-screen max-w-7xl flex-col gap-5 px-4 py-6 sm:px-6">
        <div className="flex items-center gap-3">
          <Skeleton className="h-9 w-9 rounded-lg" />
          <div className="space-y-1.5">
            <Skeleton className="h-3 w-24" />
            <Skeleton className="h-6 w-48" />
          </div>
        </div>
        <div className="grid gap-4 lg:grid-cols-[minmax(0,380px)_minmax(0,1fr)]">
          <Skeleton className="h-96 w-full rounded-2xl" />
          <Skeleton className="h-96 w-full rounded-2xl" />
        </div>
        <p role="status" className="flex items-center gap-2 text-sm text-slate-600">
          <Spinner className="h-4 w-4" />
          Loading workspace...
        </p>
      </main>
    );
  }

  const documents = documentsQuery.data ?? [];

  return (
    <main className="mx-auto flex min-h-screen max-w-7xl flex-col gap-5 px-4 py-6 sm:px-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <span className="rounded-xl bg-slate-900 p-2.5 text-white shadow-sm">
            <FolderOpen className="h-5 w-5" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <Link
              href="/workspaces"
              className="inline-flex items-center gap-1 text-xs text-slate-500 underline-offset-2 hover:text-slate-900 hover:underline"
            >
              <ChevronLeft className="h-3 w-3" aria-hidden="true" />
              All workspaces
            </Link>
            <h1 className="truncate text-2xl font-semibold tracking-tight">
              {workspaceName}
            </h1>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowSettings((value) => !value)}
            aria-expanded={showSettings}
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium hover:bg-slate-50"
          >
            <Settings className="h-4 w-4" aria-hidden="true" />
            Settings
          </button>
          <button
            type="button"
            onClick={() => {
              setDeleteError(null);
              setConfirmDelete(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-md border border-red-300 bg-white px-3 py-1.5 text-sm font-medium text-red-800 hover:bg-red-50"
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
            Delete workspace
          </button>
          <button
            type="button"
            onClick={() => void signOut()}
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium hover:bg-slate-50"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
            Sign out
          </button>
        </div>
      </header>

      {showSettings ? (
        <section
          aria-labelledby="settings-heading"
          className="rounded-2xl border border-slate-200 bg-white p-4 text-sm shadow-sm sm:p-5"
        >
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 id="settings-heading" className="font-semibold">
                Local model status
              </h2>
              <p className="text-xs text-slate-500">
                Read-only service readiness and configured local models.
              </p>
            </div>
            {healthQuery.isPending ? <Spinner className="h-4 w-4" /> : null}
          </div>
          {healthQuery.isPending ? (
            <div
              role="status"
              aria-label="Checking services"
              className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3"
            >
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-16 w-full" />
            </div>
          ) : null}
          {healthQuery.isError ? (
            <p
              role="alert"
              className="mt-3 flex items-center gap-2 rounded-lg bg-red-50 px-3 py-2 text-red-800"
            >
              <AlertCircle className="h-4 w-4" aria-hidden="true" />
              Could not read API readiness.
            </p>
          ) : null}
          {healthQuery.data ? (
            <dl className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              <div className="rounded-lg border border-slate-200 bg-slate-50/60 p-3">
                <dt className="text-xs text-slate-500">Status</dt>
                <dd className="mt-1 inline-flex items-center gap-1.5 font-medium text-emerald-800">
                  <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                  {healthQuery.data.status}
                </dd>
              </div>
              {Object.entries(healthQuery.data.checks).map(([key, value]) => (
                <div key={key} className="rounded-lg border border-slate-200 bg-slate-50/60 p-3">
                  <dt className="text-xs text-slate-500">{key}</dt>
                  <dd className="mt-1 break-words font-medium text-slate-800">
                    {value}
                  </dd>
                </div>
              ))}
            </dl>
          ) : null}
        </section>
      ) : null}

      {confirmDelete ? (
        <div className="fixed inset-0 z-30 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[2px]">
          <div
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="delete-workspace-title"
            className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl"
          >
            <div className="flex items-start gap-3">
              <span className="rounded-lg bg-red-50 p-2 text-red-700">
                <Trash2 className="h-5 w-5" aria-hidden="true" />
              </span>
              <div>
                <h2 id="delete-workspace-title" className="text-lg font-semibold">
                  Delete workspace?
                </h2>
                <p className="mt-1 text-sm text-slate-600">
                  This permanently removes all documents, conversations and stored
                  files in <span className="font-medium text-slate-900">{workspaceName}</span>.
                  This action cannot be undone.
                </p>
              </div>
            </div>
            {deleteError ? (
              <p
                role="alert"
                className="mt-3 flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                {deleteError}
              </p>
            ) : null}
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmDelete(false)}
                disabled={deleteMutation.isPending}
                className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium hover:bg-slate-50 disabled:opacity-60"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => deleteMutation.mutate()}
                disabled={deleteMutation.isPending}
                className="inline-flex items-center gap-1.5 rounded-md bg-red-700 px-3 py-2 text-sm font-medium text-white hover:bg-red-800 disabled:opacity-60"
              >
                {deleteMutation.isPending ? <Spinner className="h-4 w-4" /> : null}
                {deleteMutation.isPending
                  ? "Deleting workspace..."
                  : "Confirm delete workspace"}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,380px)_minmax(0,1fr)]">
        <DocumentLibrary
          workspaceId={workspaceId}
          token={token}
          documents={documents}
          isLoading={documentsQuery.isPending}
          isError={documentsQuery.isError}
          onReload={() => void documentsQuery.refetch()}
        />
        <ChatPanel workspaceId={workspaceId} token={token} documents={documents} />
      </div>
    </main>
  );
}
