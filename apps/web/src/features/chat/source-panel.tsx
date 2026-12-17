"use client";

import { useEffect, useRef } from "react";
import { BookOpen, ExternalLink, FileText, X } from "lucide-react";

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
    <>
      <button
        type="button"
        aria-label="Close source panel"
        className="fixed inset-0 z-10 cursor-default bg-slate-900/25 backdrop-blur-[2px]"
        onClick={onClose}
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={`Source ${source.label}`}
        className="fixed inset-y-0 right-0 z-20 flex w-full max-w-md flex-col gap-5 overflow-y-auto border-l border-slate-200 bg-white p-5 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-start gap-3">
            <span className="rounded-lg bg-slate-100 p-2 text-slate-700">
              <BookOpen className="h-5 w-5" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Source {source.label}
              </p>
              <h2 className="mt-0.5 break-words text-lg font-semibold">
                {source.documentTitle}
              </h2>
              <p className="mt-0.5 inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                <FileText className="h-3 w-3" aria-hidden="true" />
                {pageLabel}
              </p>
            </div>
          </div>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-2.5 py-1 text-sm font-medium hover:bg-slate-50"
          >
            <X className="h-4 w-4" aria-hidden="true" />
            Close
          </button>
        </div>

        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Retrieved excerpt
          </h3>
          <blockquote className="mt-2 whitespace-pre-wrap rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm leading-6 text-slate-800">
            {source.excerpt}
          </blockquote>
        </div>

        <div className="mt-auto flex flex-col gap-2">
          <button
            type="button"
            disabled={!source.documentId || opening}
            onClick={() => onOpenSource(source)}
            className="inline-flex items-center justify-center gap-2 rounded-md bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60"
          >
            <ExternalLink className="h-4 w-4" aria-hidden="true" />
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
    </>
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
