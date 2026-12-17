"use client";

import type { MessageSource } from "@/types/api";

interface AnswerTextProps {
  answer: string;
  sources: MessageSource[];
  onCitation: (source: MessageSource) => void;
}

export function AnswerText({ answer, sources, onCitation }: AnswerTextProps) {
  const parts = answer.split(/(\[S\d+\])/g);
  return (
    <p className="whitespace-pre-wrap text-sm leading-6">
      {parts.map((part, index) => {
        const match = /^\[(S\d+)\]$/.exec(part);
        if (!match) return <span key={`${index}-text`}>{part}</span>;
        const label = match[1];
        const source = sources.find((item) => item.citation_label === label);
        if (!source) {
          return <span key={`${index}-unknown`}>{part}</span>;
        }
        return (
          <button
            key={`${index}-citation`}
            type="button"
            onClick={() => onCitation(source)}
            className="mx-0.5 inline-flex translate-y-[-1px] items-center rounded bg-slate-100 px-1.5 py-0.5 align-baseline text-[11px] font-semibold text-slate-900 underline decoration-slate-400 underline-offset-2 hover:bg-slate-200"
            aria-label={`Open source ${label}`}
          >
            {part}
          </button>
        );
      })}
    </p>
  );
}
