import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AnswerText } from "@/features/chat/answer-text";
import type { MessageSource } from "@/types/api";

const source: MessageSource = {
  citation_label: "S1",
  document_id: "doc-1",
  version_id: "ver-1",
  chunk_id: "chunk-1",
  page_start: 1,
  page_end: 1,
  excerpt: "Employees receive 25 days of annual leave per year.",
};

afterEach(cleanup);

describe("AnswerText", () => {
  it("renders clickable citation markers for known sources", () => {
    const onCitation = vi.fn();
    render(
      <AnswerText
        answer="Employees receive 25 days [S1]."
        sources={[source]}
        onCitation={onCitation}
      />,
    );
    const citation = screen.getByRole("button", { name: "Open source S1" });
    fireEvent.click(citation);
    expect(onCitation).toHaveBeenCalledWith(source);
  });

  it("leaves unknown markers as plain text", () => {
    render(
      <AnswerText answer="Answer [S9]" sources={[source]} onCitation={vi.fn()} />,
    );
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("[S9]")).toBeTruthy();
  });
});
