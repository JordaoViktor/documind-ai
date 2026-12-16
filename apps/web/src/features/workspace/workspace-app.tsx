"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { getReadyHealth, listDocuments, listWorkspaces } from "@/lib/api";
import { getAccessToken, getSupabaseBrowserClient } from "@/lib/supabase/client";
import { DocumentLibrary } from "@/features/documents/document-library";
import { ChatPanel } from "@/features/chat/chat-panel";

const ACTIVE_STATUSES = new Set(["uploaded", "queued", "processing", "deleting"]);

function documentsPollInterval(data: Array<{ status: string }> | undefined, count: number) {
  if (data?.some((document) => ACTIVE_STATUSES.has(document.status))) {
    return Math.min(5000, 800 * 2 ** Math.min(count, 4));
  }
  return false;
}

export function WorkspaceApp({ workspaceId }: { workspaceId: string }) {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [showSettings, setShowSettings] = useState(false);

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

  async function signOut() {
    await getSupabaseBrowserClient().auth.signOut();
    router.push("/login");
    router.refresh();
  }

  if (sessionError) {
    return (
      <main className="mx-auto max-w-3xl px-6 py-16">
        <p role="alert" className="text-sm text-red-700">
          {sessionError}
        </p>
      </main>
    );
  }

  if (!token) {
    return (
      <main className="mx-auto max-w-3xl px-6 py-16">
        <p role="status" className="text-sm text-slate-600">
          Loading workspace...
        </p>
      </main>
    );
  }

  const documents = documentsQuery.data ?? [];

  return (
    <main className="mx-auto flex min-h-screen max-w-7xl flex-col gap-5 px-4 py-6 sm:px-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <Link href="/workspaces" className="text-xs text-slate-600 underline">
            All workspaces
          </Link>
          <h1 className="truncate text-2xl font-semibold tracking-tight">
            {workspaceName}
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowSettings((value) => !value)}
            aria-expanded={showSettings}
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium"
          >
            Settings
          </button>
          <button
            type="button"
            onClick={() => void signOut()}
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium"
          >
            Sign out
          </button>
        </div>
      </header>

      {showSettings ? (
        <section
          aria-labelledby="settings-heading"
          className="rounded-xl border border-slate-200 bg-white p-4 text-sm shadow-sm"
        >
          <h2 id="settings-heading" className="font-semibold">
            Local model status
          </h2>
          {healthQuery.isPending ? (
            <p role="status" className="mt-2 text-slate-600">
              Checking services...
            </p>
          ) : null}
          {healthQuery.isError ? (
            <p role="alert" className="mt-2 text-red-700">
              Could not read API readiness.
            </p>
          ) : null}
          {healthQuery.data ? (
            <dl className="mt-2 grid gap-1 sm:grid-cols-2">
              <div>
                <dt className="text-slate-500">Status</dt>
                <dd>{healthQuery.data.status}</dd>
              </div>
              {Object.entries(healthQuery.data.checks).map(([key, value]) => (
                <div key={key}>
                  <dt className="text-slate-500">{key}</dt>
                  <dd className="break-words">{value}</dd>
                </div>
              ))}
            </dl>
          ) : null}
        </section>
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
