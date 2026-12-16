"use client";

import { useEffect, useRef } from "react";

import type { MessageSource } from "@/types/api";

export interface SourceSelection {
  label: string;
  documentId: string | null;
  documentTitle: string;
  pageStart: number | null;
  pageEnd: number | null;
  excerpt: string;
}

interface SourcePanelProps {
  source: SourceSelection;
  onClose: () => void;
  onOpenSource: (source: SourceSelection) => void;
  opening: boolean;
  error: string | null;
}

export function SourcePanel({
  source,
  onClose,
  onOpenSource,
  opening,
  error,
}: SourcePanelProps) {
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    closeRef.current?.focus();
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [onClose]);

  const pageLabel =
    source.pageStart === null
      ? "Plain text document"
      : source.pageEnd !== null && source.pageEnd !== source.pageStart
        ? `Pages ${source.pageStart}-${source.pageEnd}`
        : `Page ${source.pageStart}`;

  return (
    <aside
      role="dialog"
      aria-modal="true"
      aria-labelledby="source-panel-title"
      className="fixed inset-y-0 right-0 z-20 flex w-full max-w-md flex-col gap-4 overflow-y-auto border-l border-slate-200 bg-white p-5 shadow-xl"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 id="source-panel-title" className="text-lg font-semibold">
            Source {source.label}
          </h2>
          <p className="mt-1 text-sm font-medium text-slate-700">
            {source.documentTitle}
          </p>
          <p className="text-xs text-slate-500">{pageLabel}</p>
        </div>
        <button
          ref={closeRef}
          type="button"
          onClick={onClose}
          className="rounded-md border border-slate-300 px-2.5 py-1 text-sm"
        >
          Close
        </button>
      </div>

      <div>
        <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Retrieved excerpt
        </h3>
        <blockquote className="mt-2 whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-sm text-slate-800">
          {source.excerpt}
        </blockquote>
      </div>

      <div className="flex flex-col gap-2">
        <button
          type="button"
          disabled={!source.documentId || opening}
          onClick={() => onOpenSource(source)}
          className="rounded-md bg-slate-900 px-3 py-2 text-sm font-medium text-white disabled:opacity-60"
        >
          {opening ? "Creating link..." : "Open original file"}
        </button>
        {error ? (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        ) : null}
        <p className="text-xs text-slate-500">
          Links expire after a short time and require workspace access.
        </p>
      </div>
    </aside>
  );
}

export function citationFromSource(
  source: MessageSource,
  documents: Array<{ id: string; title: string }>,
): SourceSelection {
  const match = documents.find((document) => document.id === source.document_id);
  return {
    label: source.citation_label,
    documentId: source.document_id,
    documentTitle: match?.title ?? "Unavailable document",
    pageStart: source.page_start,
    pageEnd: source.page_end,
    excerpt: source.excerpt,
  };
}
