"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { createWorkspace, listWorkspaces } from "@/lib/api";
import { getSupabaseBrowserClient } from "@/lib/supabase/client";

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
  const [selected, setSelected] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ["workspaces"],
    queryFn: async () => listWorkspaces(await accessToken()),
  });

  const mutation = useMutation({
    mutationFn: async (workspaceName: string) =>
      createWorkspace(workspaceName, await accessToken()),
    onSuccess: async (workspace) => {
      setName("");
      setSelected(workspace.id);
      await queryClient.invalidateQueries({ queryKey: ["workspaces"] });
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
    <main className="mx-auto flex min-h-screen max-w-3xl flex-col gap-8 px-6 py-12">
      <header className="flex items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Workspaces</h1>
          <p className="text-sm text-slate-600">Choose a workspace or create a new one.</p>
        </div>
        <button
          type="button"
          onClick={signOut}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium"
        >
          Sign out
        </button>
      </header>

      <form onSubmit={handleCreate} className="flex flex-col gap-2 sm:flex-row">
        <label htmlFor="workspace-name" className="sr-only">
          New workspace name
        </label>
        <input
          id="workspace-name"
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="New workspace name"
          maxLength={120}
          className="flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-slate-900"
        />
        <button
          type="submit"
          disabled={mutation.isPending || !name.trim()}
          className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
        >
          {mutation.isPending ? "Creating..." : "Create workspace"}
        </button>
      </form>

      {mutation.isError ? (
        <p role="alert" className="text-sm text-red-700">
          Could not create workspace. Try again.
        </p>
      ) : null}

      {query.isPending ? (
        <p role="status" className="text-sm text-slate-600">
          Loading workspaces...
        </p>
      ) : null}

      {query.isError ? (
        <div role="alert" className="text-sm text-red-700">
          <p>Could not load workspaces.</p>
          <button
            type="button"
            onClick={() => void query.refetch()}
            className="mt-2 rounded-md border border-red-300 px-3 py-1 text-red-800"
          >
            Retry
          </button>
        </div>
      ) : null}

      {query.data && query.data.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-300 p-6 text-sm text-slate-600">
          No workspaces yet. Create your first workspace to get started.
        </p>
      ) : null}

      {query.data && query.data.length > 0 ? (
        <ul className="grid gap-3 sm:grid-cols-2">
          {query.data.map((workspace) => (
            <li key={workspace.id}>
              <button
                type="button"
                onClick={() => setSelected(workspace.id)}
                aria-pressed={selected === workspace.id}
                className={`w-full rounded-lg border p-4 text-left ${
                  selected === workspace.id
                    ? "border-slate-900 bg-slate-50"
                    : "border-slate-200"
                }`}
              >
                <span className="block font-medium">{workspace.name}</span>
                <span className="mt-1 block text-xs text-slate-500">
                  Created {new Date(workspace.created_at).toLocaleDateString()}
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      {selected ? (
        <p role="status" className="text-sm text-slate-600">
          Selected workspace ready. Document upload arrives in the next phase.
        </p>
      ) : null}
    </main>
  );
}
