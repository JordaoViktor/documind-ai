"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import {
  ApiError,
  createConversation,
  getDocumentSource,
  listConversations,
  listMessages,
  sendFeedback,
  streamQuestion,
} from "@/lib/api";
import type { Document, Message, MessageSource } from "@/types/api";
import { AnswerText } from "@/features/chat/answer-text";
import { SourcePanel, citationFromSource } from "@/features/chat/source-panel";
import type { SourceSelection } from "@/features/chat/source-panel";

const STAGE_LABELS: Record<string, string> = {
  validating: "Validating request",
  retrieving: "Retrieving relevant passages",
  retrieved: "Passages retrieved",
  generating: "Generating answer",
  validating_answer: "Validating citations",
  abstained: "Checking evidence",
};

function stageLabel(stage: string): string {
  return STAGE_LABELS[stage] ?? "Processing";
}

interface ChatPanelProps {
  workspaceId: string;
  token: string;
  documents: Document[];
}

export function ChatPanel({ workspaceId, token, documents }: ChatPanelProps) {
  const queryClient = useQueryClient();
  const [selectedConversationId, setSelectedConversationId] = useState<
    string | null
  >(null);
  const [question, setQuestion] = useState("");
  const [scopeIds, setScopeIds] = useState<string[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [stage, setStage] = useState<string | null>(null);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [provisionalText, setProvisionalText] = useState("");
  const [sourceSelection, setSourceSelection] = useState<SourceSelection | null>(
    null,
  );
  const [sourceOpening, setSourceOpening] = useState(false);
  const [sourceError, setSourceError] = useState<string | null>(null);
  const [feedbackState, setFeedbackState] = useState<Record<string, 1 | -1>>({});
  const [feedbackError, setFeedbackError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const readyDocuments = documents.filter((document) => document.status === "ready");
  const effectiveScopeIds = scopeIds.filter((id) =>
    readyDocuments.some((document) => document.id === id),
  );

  const conversationsQuery = useQuery({
    queryKey: ["conversations", workspaceId],
    queryFn: () => listConversations(workspaceId, token),
  });

  const activeConversationId =
    selectedConversationId ?? conversationsQuery.data?.[0]?.id ?? null;

  const messagesQuery = useQuery({
    queryKey: ["messages", workspaceId, activeConversationId],
    queryFn: () =>
      listMessages(workspaceId, activeConversationId as string, token),
    enabled: activeConversationId !== null,
  });

  const createConversationMutation = useMutation({
    mutationFn: () => createConversation(workspaceId, token),
    onSuccess: async (conversation) => {
      setSelectedConversationId(conversation.id);
      await queryClient.invalidateQueries({
        queryKey: ["conversations", workspaceId],
      });
    },
  });

  const feedbackMutation = useMutation({
    mutationFn: (payload: { messageId: string; rating: 1 | -1 }) =>
      sendFeedback(workspaceId, payload.messageId, payload.rating, token),
    onSuccess: (result) => {
      setFeedbackError(null);
      const rating = result.rating === 1 ? 1 : -1;
      setFeedbackState((previous) => ({
        ...previous,
        [result.message_id]: rating,
      }));
    },
    onError: () => setFeedbackError("Could not save feedback. Try again."),
  });

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messagesQuery.data, streaming]);

  async function submitQuestion(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleaned = question.trim();
    if (!cleaned || !activeConversationId || streaming) return;
    setStreamError(null);
    setStreaming(true);
    setStage("validating");
    setPendingQuestion(cleaned);
    setProvisionalText("");
    setQuestion("");
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamQuestion(
        workspaceId,
        activeConversationId,
        {
          question: cleaned,
          document_ids:
            effectiveScopeIds.length > 0 ? effectiveScopeIds : undefined,
        },
        token,
        {
          onStatus: (nextStage) => setStage(nextStage),
          onDelta: (text, reset) =>
            setProvisionalText((previous) => (reset ? text : previous + text)),
          onFinal: () => {
            setStage(null);
            setProvisionalText("");
          },
          onError: (error) => {
            setStreamError(
              `${error.message}${error.request_id ? ` (request ${error.request_id})` : ""}`,
            );
          },
        },
        controller.signal,
      );
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        setStreamError(null);
      } else if (error instanceof ApiError) {
        setStreamError(`${error.message} (${error.code})`);
      } else {
        setStreamError("Could not send the question. Try again.");
      }
    } finally {
      setStreaming(false);
      setPendingQuestion(null);
      setStage(null);
      setProvisionalText("");
      abortRef.current = null;
      await queryClient.invalidateQueries({
        queryKey: ["messages", workspaceId, activeConversationId],
      });
      await queryClient.invalidateQueries({
        queryKey: ["conversations", workspaceId],
      });
    }
  }

  function stopStreaming() {
    abortRef.current?.abort();
  }

  async function openOriginalSource(selection: SourceSelection) {
    if (!selection.documentId) return;
    setSourceOpening(true);
    setSourceError(null);
    try {
      const source = await getDocumentSource(
        workspaceId,
        selection.documentId,
        token,
      );
      window.open(source.url, "_blank", "noopener,noreferrer");
    } catch {
      setSourceError("Could not create a source link. Try again.");
    } finally {
      setSourceOpening(false);
    }
  }

  function showCitation(source: MessageSource) {
    setSourceError(null);
    setSourceSelection(citationFromSource(source, documents));
  }

  function toggleScope(documentId: string) {
    setScopeIds((previous) =>
      previous.includes(documentId)
        ? previous.filter((id) => id !== documentId)
        : [...previous, documentId],
    );
  }

  const conversations = conversationsQuery.data ?? [];
  const messages = messagesQuery.data ?? [];

  return (
    <section
      aria-labelledby="chat-heading"
      className="flex min-w-0 flex-col gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="chat-heading" className="text-lg font-semibold">
          Chat
        </h2>
        <button
          type="button"
          onClick={() => createConversationMutation.mutate()}
          disabled={createConversationMutation.isPending}
          className="rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-60"
        >
          {createConversationMutation.isPending
            ? "Creating..."
            : "New conversation"}
        </button>
      </div>
      {createConversationMutation.isError ? (
        <p role="alert" className="text-sm text-red-700">
          Could not create a conversation.
        </p>
      ) : null}

      {conversationsQuery.isPending ? (
        <p role="status" className="text-xs text-slate-600">
          Loading conversations...
        </p>
      ) : null}
      {conversationsQuery.isError ? (
        <div role="alert" className="text-sm text-red-700">
          Could not load conversations.
          <button
            type="button"
            onClick={() => void conversationsQuery.refetch()}
            className="ml-2 rounded-md border border-red-300 px-2 py-0.5 text-xs"
          >
            Retry
          </button>
        </div>
      ) : null}

      {conversations.length > 0 ? (
        <div
          aria-label="Conversation history"
          className="flex gap-2 overflow-x-auto pb-1"
        >
          {conversations.map((conversation) => (
            <button
              key={conversation.id}
              type="button"
              aria-pressed={activeConversationId === conversation.id}
              onClick={() => setSelectedConversationId(conversation.id)}
              className={`shrink-0 rounded-md border px-3 py-1.5 text-xs font-medium ${
                activeConversationId === conversation.id
                  ? "border-slate-900 bg-slate-900 text-white"
                  : "border-slate-300 bg-white text-slate-700"
              }`}
            >
              {conversation.title}
            </button>
          ))}
        </div>
      ) : null}

      {!activeConversationId && !conversationsQuery.isPending ? (
        <p className="rounded-lg border border-dashed border-slate-300 p-4 text-sm text-slate-600">
          No conversation selected. Create a new conversation to ask questions
          about your documents.
        </p>
      ) : null}

      {activeConversationId ? (
        <div
          className="flex max-h-[420px] min-h-[180px] flex-col gap-3 overflow-y-auto rounded-lg border border-slate-100 bg-slate-50 p-3"
          aria-live="polite"
          aria-label="Messages"
        >
          {messagesQuery.isPending ? (
            <p role="status" className="text-xs text-slate-600">
              Loading messages...
            </p>
          ) : null}
          {messagesQuery.isError ? (
            <div role="alert" className="text-sm text-red-700">
              Could not load messages.
              <button
                type="button"
                onClick={() => void messagesQuery.refetch()}
                className="ml-2 rounded-md border border-red-300 px-2 py-0.5 text-xs"
              >
                Retry
              </button>
            </div>
          ) : null}
          {!messagesQuery.isPending && messages.length === 0 && !streaming ? (
            <p className="text-sm text-slate-600">
              Ask a question about the selected documents.
            </p>
          ) : null}

          {messages.map((message) => (
            <MessageBubble
              key={message.id}
              message={message}
              feedback={feedbackState[message.id]}
              feedbackPending={feedbackMutation.isPending}
              onCitation={showCitation}
              onFeedback={(rating) =>
                feedbackMutation.mutate({ messageId: message.id, rating })
              }
            />
          ))}

          {streaming && pendingQuestion ? (
            <>
              <div className="ml-auto max-w-[85%] rounded-lg bg-slate-900 px-3 py-2 text-sm text-white">
                {pendingQuestion}
              </div>
              <p role="status" className="text-xs text-slate-600">
                {stage ? stageLabel(stage) : "Working..."}
              </p>
              {provisionalText ? (
                <div
                  className="max-w-[95%] rounded-lg border border-dashed border-slate-300 bg-white px-3 py-2 shadow-sm"
                  aria-label="Provisional answer"
                >
                  <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
                    Provisional answer (not yet validated)
                  </p>
                  <p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-700">
                    {provisionalText}
                  </p>
                </div>
              ) : null}
            </>
          ) : null}
          {feedbackError ? (
            <p role="alert" className="text-xs text-red-700">
              {feedbackError}
            </p>
          ) : null}
          <div ref={messagesEndRef} />
        </div>
      ) : null}

      {streamError ? (
        <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-800">
          {streamError}
        </p>
      ) : null}

      {readyDocuments.length > 0 ? (
        <fieldset className="rounded-lg border border-slate-200 p-3">
          <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slate-600">
            Document scope
          </legend>
          <p className="mb-2 text-xs text-slate-600">
            Leave all unchecked to search every ready document.
          </p>
          <div className="flex flex-wrap gap-3">
            {readyDocuments.map((document) => (
              <label
                key={document.id}
                className="flex items-center gap-1.5 text-xs"
              >
                <input
                  type="checkbox"
                  checked={scopeIds.includes(document.id)}
                  onChange={() => toggleScope(document.id)}
                />
                <span className="max-w-[180px] truncate">{document.title}</span>
              </label>
            ))}
          </div>
        </fieldset>
      ) : (
        <p className="text-xs text-slate-600">
          Ready documents appear here as search scope once processing finishes.
        </p>
      )}

      <form onSubmit={submitQuestion} className="flex flex-col gap-2">
        <label htmlFor="question-input" className="text-sm font-medium">
          Ask a question
        </label>
        <textarea
          id="question-input"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          rows={3}
          maxLength={2000}
          disabled={!activeConversationId || streaming}
          placeholder="What does the leave policy say?"
          className="rounded-md border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-slate-900 disabled:bg-slate-100"
        />
        <div className="flex items-center gap-2">
          <button
            type="submit"
            disabled={!activeConversationId || streaming || !question.trim()}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
          >
            {streaming ? "Generating..." : "Ask"}
          </button>
          {streaming ? (
            <button
              type="button"
              onClick={stopStreaming}
              className="rounded-md border border-slate-300 px-3 py-2 text-sm font-medium"
            >
              Stop
            </button>
          ) : null}
          {effectiveScopeIds.length > 0 ? (
            <span className="text-xs text-slate-600">
              Scope: {effectiveScopeIds.length} selected document(s)
            </span>
          ) : (
            <span className="text-xs text-slate-600">Scope: all ready documents</span>
          )}
        </div>
      </form>

      {sourceSelection ? (
        <SourcePanel
          source={sourceSelection}
          onClose={() => setSourceSelection(null)}
          onOpenSource={(selection) => void openOriginalSource(selection)}
          opening={sourceOpening}
          error={sourceError}
        />
      ) : null}
    </section>
  );
}

interface MessageBubbleProps {
  message: Message;
  feedback: 1 | -1 | undefined;
  feedbackPending: boolean;
  onCitation: (source: MessageSource) => void;
  onFeedback: (rating: 1 | -1) => void;
}

function MessageBubble({
  message,
  feedback,
  feedbackPending,
  onCitation,
  onFeedback,
}: MessageBubbleProps) {
  if (message.role === "user") {
    return (
      <div className="ml-auto max-w-[85%] rounded-lg bg-slate-900 px-3 py-2 text-sm text-white">
        {message.content}
      </div>
    );
  }

  const citedLabels = [...new Set(message.sources.map((source) => source.citation_label))];

  return (
    <article className="max-w-[95%] rounded-lg border border-slate-200 bg-white px-3 py-2 shadow-sm">
      {message.state === "complete" ? (
        <AnswerText
          answer={message.content}
          sources={message.sources}
          onCitation={onCitation}
        />
      ) : (
        <p className="text-sm italic text-slate-600" role="status">
          {message.state === "interrupted"
            ? "Generation was interrupted."
            : "This answer could not be generated."}
        </p>
      )}

      {citedLabels.length > 0 ? (
        <div className="mt-2 flex flex-wrap gap-2">
          {message.sources.map((source) => (
            <button
              key={`${source.citation_label}-${source.document_id ?? "doc"}-${source.page_start ?? "p"}`}
              type="button"
              onClick={() => onCitation(source)}
              className="rounded-full border border-slate-300 px-2 py-0.5 text-xs font-medium text-slate-800"
            >
              {source.citation_label}
              {source.page_start !== null ? ` · page ${source.page_start}` : ""}
            </button>
          ))}
        </div>
      ) : null}

      {message.state === "complete" ? (
        <div className="mt-2 flex items-center gap-2 text-xs text-slate-600">
          <span>Helpful?</span>
          <button
            type="button"
            aria-label="Rate answer helpful"
            aria-pressed={feedback === 1}
            disabled={feedbackPending}
            onClick={() => onFeedback(1)}
            className={`rounded border px-2 py-0.5 ${
              feedback === 1
                ? "border-emerald-700 bg-emerald-50 text-emerald-900"
                : "border-slate-300"
            }`}
          >
            Yes
          </button>
          <button
            type="button"
            aria-label="Rate answer not helpful"
            aria-pressed={feedback === -1}
            disabled={feedbackPending}
            onClick={() => onFeedback(-1)}
            className={`rounded border px-2 py-0.5 ${
              feedback === -1
                ? "border-red-700 bg-red-50 text-red-900"
                : "border-slate-300"
            }`}
          >
            No
          </button>
          {message.model ? <span>· {message.model}</span> : null}
        </div>
      ) : null}
    </article>
  );
}
