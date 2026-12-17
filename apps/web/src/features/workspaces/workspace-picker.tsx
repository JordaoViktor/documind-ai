"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowRight,
  FolderOpen,
  LogOut,
  Plus,
  RefreshCw,
  Trash2,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ApiError, createWorkspace, deleteWorkspace, listWorkspaces } from "@/lib/api";
import { getSupabaseBrowserClient } from "@/lib/supabase/client";
import { Skeleton, Spinner } from "@/components/ui/spinner";

async function accessToken(): Promise<string> {
  const supabase = getSupabaseBrowserClient();
  const { data, error } = await supabase.auth.getSession();
  if (error || !data.session) {
    throw new Error("Session expired. Sign in again.");
  }
  return data.session.access_token;
}

export function WorkspacePicker() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ["workspaces"],
    queryFn: async () => listWorkspaces(await accessToken()),
  });

  const mutation = useMutation({
    mutationFn: async (workspaceName: string) =>
      createWorkspace(workspaceName, await accessToken()),
    onSuccess: async (workspace) => {
      setName("");
      await queryClient.invalidateQueries({ queryKey: ["workspaces"] });
      router.push(`/workspaces/${workspace.id}`);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: async (workspaceId: string) =>
      deleteWorkspace(workspaceId, await accessToken()),
    onSuccess: async () => {
      setConfirmDeleteId(null);
      setDeleteError(null);
      await queryClient.invalidateQueries({ queryKey: ["workspaces"] });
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

  function handleCreate(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = name.trim();
    if (trimmed && !mutation.isPending) {
      mutation.mutate(trimmed);
    }
  }

  async function signOut() {
    await getSupabaseBrowserClient().auth.signOut();
    router.push("/login");
    router.refresh();
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-4xl flex-col gap-8 px-4 py-12 sm:px-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <span className="rounded-xl bg-slate-900 p-2.5 text-white shadow-sm">
            <FolderOpen className="h-5 w-5" aria-hidden="true" />
          </span>
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Workspaces</h1>
            <p className="text-sm text-slate-600">
              Choose a workspace or create a new one.
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void signOut()}
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium hover:bg-slate-50"
        >
          <LogOut className="h-4 w-4" aria-hidden="true" />
          Sign out
        </button>
      </header>

      <form
        onSubmit={handleCreate}
        className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-white p-3 shadow-sm sm:flex-row"
      >
        <label htmlFor="workspace-name" className="sr-only">
          New workspace name
        </label>
        <input
          id="workspace-name"
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="New workspace name"
          maxLength={120}
          className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/10"
        />
        <button
          type="submit"
          disabled={mutation.isPending || !name.trim()}
          className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60"
        >
          {mutation.isPending ? (
            <Spinner className="h-4 w-4" />
          ) : (
            <Plus className="h-4 w-4" aria-hidden="true" />
          )}
          {mutation.isPending ? "Creating..." : "Create workspace"}
        </button>
      </form>

      {mutation.isError ? (
        <p
          role="alert"
          className="flex items-center gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 ring-1 ring-red-200"
        >
          <AlertCircle className="h-4 w-4" aria-hidden="true" />
          Could not create workspace. Try again.
        </p>
      ) : null}
      {deleteError ? (
        <p
          role="alert"
          className="flex items-center gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 ring-1 ring-red-200"
        >
          <AlertCircle className="h-4 w-4" aria-hidden="true" />
          {deleteError}
        </p>
      ) : null}

      {query.isPending ? (
        <div
          role="status"
          aria-label="Loading workspaces"
          className="grid gap-3 sm:grid-cols-2"
        >
          <Skeleton className="h-24 w-full rounded-xl" />
          <Skeleton className="h-24 w-full rounded-xl" />
          <p className="flex items-center gap-2 text-sm text-slate-600 sm:col-span-2">
            <Spinner className="h-4 w-4" />
            Loading workspaces...
          </p>
        </div>
      ) : null}

      {query.isError ? (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 ring-1 ring-red-200"
        >
          <span className="inline-flex items-center gap-2">
            <AlertCircle className="h-4 w-4" aria-hidden="true" />
            Could not load workspaces.
          </span>
          <button
            type="button"
            onClick={() => void query.refetch()}
            className="inline-flex items-center gap-1 rounded-md border border-red-300 px-2.5 py-1 text-xs font-medium"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Retry
          </button>
        </div>
      ) : null}

      {query.data && query.data.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-slate-300 p-8 text-center">
          <FolderOpen className="h-8 w-8 text-slate-400" aria-hidden="true" />
          <p className="text-sm font-medium text-slate-700">No workspaces yet</p>
          <p className="text-xs text-slate-500">
            Create your first workspace to get started.
          </p>
        </div>
      ) : null}

      {query.data && query.data.length > 0 ? (
        <ul className="grid gap-3 sm:grid-cols-2">
          {query.data.map((workspace) => {
            const confirming = confirmDeleteId === workspace.id;
            return (
              <li
                key={workspace.id}
                className="rounded-xl border border-slate-200 bg-white shadow-sm"
              >
                <div className="flex items-stretch justify-between gap-2 p-2">
                  <button
                    type="button"
                    onClick={() => router.push(`/workspaces/${workspace.id}`)}
                    className="group flex min-w-0 flex-1 items-center justify-between gap-3 rounded-lg p-2 text-left hover:bg-slate-50"
                  >
                    <span className="flex min-w-0 items-center gap-3">
                      <span className="rounded-lg bg-slate-100 p-2 text-slate-700 group-hover:bg-slate-900 group-hover:text-white">
                        <FolderOpen className="h-4 w-4" aria-hidden="true" />
                      </span>
                      <span className="min-w-0">
                        <span className="block truncate font-medium">
                          {workspace.name}
                        </span>
                        <span className="mt-0.5 block text-xs text-slate-500">
                          Created {new Date(workspace.created_at).toLocaleDateString()}
                        </span>
                      </span>
                    </span>
                    <ArrowRight
                      className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-slate-900"
                      aria-hidden="true"
                    />
                  </button>
                  <button
                    type="button"
                    aria-label={`Delete workspace ${workspace.name}`}
                    onClick={() => {
                      setDeleteError(null);
                      setConfirmDeleteId(confirming ? null : workspace.id);
                    }}
                    className="inline-flex items-center justify-center rounded-lg border border-red-200 px-2.5 text-red-700 hover:bg-red-50"
                  >
                    {deleteMutation.isPending && confirming ? (
                      <Spinner className="h-4 w-4" />
                    ) : (
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    )}
                  </button>
                </div>
                {confirming ? (
                  <div
                    role="alertdialog"
                    aria-label={`Confirm deletion of ${workspace.name}`}
                    className="m-2 mt-0 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-900"
                  >
                    <p className="font-medium">
                      Delete &ldquo;{workspace.name}&rdquo; and all its documents,
                      chats and stored files?
                    </p>
                    <div className="mt-2 flex gap-2">
                      <button
                        type="button"
                        onClick={() => deleteMutation.mutate(workspace.id)}
                        disabled={deleteMutation.isPending}
                        className="inline-flex items-center gap-1.5 rounded-md bg-red-700 px-2.5 py-1.5 font-medium text-white hover:bg-red-800 disabled:opacity-60"
                      >
                        {deleteMutation.isPending ? <Spinner className="h-3 w-3" /> : null}
                        {deleteMutation.isPending ? "Deleting..." : "Confirm delete"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(null)}
                        disabled={deleteMutation.isPending}
                        className="rounded-md border border-red-300 bg-white px-2.5 py-1.5 font-medium"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}
    </main>
  );
}
