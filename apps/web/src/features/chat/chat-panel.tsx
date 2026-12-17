"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  BookOpen,
  Check,
  FileText,
  MessageSquare,
  Plus,
  Send,
  Sparkles,
  Square,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import { useRef, useState } from "react";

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
import { Skeleton, Spinner } from "@/components/ui/spinner";

const STAGE_LABELS: Record<string, string> = {
  validating: "Validating request",
  retrieving: "Retrieving relevant passages",
  retrieved: "Passages retrieved",
  generating: "Generating answer",
  validating_answer: "Validating citations",
  abstained: "Checking evidence",
};

const PIPELINE_STEPS = [
  { key: "retrieve", label: "Retrieve" },
  { key: "generate", label: "Generate" },
  { key: "validate", label: "Validate" },
];

function stageLabel(stage: string): string {
  return STAGE_LABELS[stage] ?? "Processing";
}

function activeStep(stage: string | null): number {
  if (!stage) return 0;
  if (stage === "generating" || stage === "retrieved") return 1;
  if (stage === "validating_answer" || stage === "abstained") return 2;
  return 0;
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
  const currentStep = activeStep(stage);

  return (
    <section
      aria-labelledby="chat-heading"
      className="flex min-w-0 flex-col gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <span className="rounded-lg bg-slate-100 p-2 text-slate-700">
            <MessageSquare className="h-5 w-5" aria-hidden="true" />
          </span>
          <div>
            <h2 id="chat-heading" className="text-lg font-semibold">
              Chat
            </h2>
            <p className="text-xs text-slate-500">
              Grounded answers with document citations
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => createConversationMutation.mutate()}
          disabled={createConversationMutation.isPending}
          className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60"
        >
          {createConversationMutation.isPending ? (
            <Spinner className="h-4 w-4" />
          ) : (
            <Plus className="h-4 w-4" aria-hidden="true" />
          )}
          New conversation
        </button>
      </div>
      {createConversationMutation.isError ? (
        <p role="alert" className="flex items-center gap-1.5 text-sm text-red-700">
          <AlertCircle className="h-4 w-4" aria-hidden="true" />
          Could not create a conversation.
        </p>
      ) : null}

      {conversationsQuery.isPending ? (
        <div className="flex gap-2" role="status" aria-label="Loading conversations">
          <Skeleton className="h-8 w-36 rounded-full" />
          <Skeleton className="h-8 w-32 rounded-full" />
        </div>
      ) : null}
      {conversationsQuery.isError ? (
        <div
          role="alert"
          className="flex items-center justify-between gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 ring-1 ring-red-200"
        >
          Could not load conversations.
          <button
            type="button"
            onClick={() => void conversationsQuery.refetch()}
            className="rounded-md border border-red-300 px-2 py-0.5 text-xs font-medium"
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
          {conversations.map((conversation) => {
            const isActive = activeConversationId === conversation.id;
            return (
              <button
                key={conversation.id}
                type="button"
                aria-pressed={isActive}
                onClick={() => setSelectedConversationId(conversation.id)}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                  isActive
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                <MessageSquare className="h-3.5 w-3.5" aria-hidden="true" />
                {conversation.title}
              </button>
            );
          })}
        </div>
      ) : null}

      {!activeConversationId && !conversationsQuery.isPending ? (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-slate-300 p-6 text-center">
          <MessageSquare className="h-8 w-8 text-slate-400" aria-hidden="true" />
          <p className="text-sm font-medium text-slate-700">No conversation yet</p>
          <p className="text-xs text-slate-500">
            Create a new conversation to ask questions about your documents.
          </p>
        </div>
      ) : null}

      {activeConversationId ? (
        <div
          className="flex max-h-[440px] min-h-[220px] flex-col gap-3 overflow-y-auto rounded-xl border border-slate-200 bg-slate-50/70 p-3"
          aria-live="polite"
          aria-label="Messages"
        >
          {messagesQuery.isPending ? (
            <div role="status" aria-label="Loading messages" className="space-y-3">
              <Skeleton className="ml-auto h-10 w-2/3" />
              <Skeleton className="h-24 w-5/6" />
            </div>
          ) : null}
          {messagesQuery.isError ? (
            <div
              role="alert"
              className="flex items-center justify-between gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800"
            >
              Could not load messages.
              <button
                type="button"
                onClick={() => void messagesQuery.refetch()}
                className="rounded-md border border-red-300 px-2 py-0.5 text-xs font-medium"
              >
                Retry
              </button>
            </div>
          ) : null}
          {!messagesQuery.isPending && messages.length === 0 && !streaming ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-2 py-8 text-center">
              <Sparkles className="h-7 w-7 text-slate-400" aria-hidden="true" />
              <p className="text-sm font-medium text-slate-700">
                Ask your first question
              </p>
              <p className="max-w-sm text-xs text-slate-500">
                Answers are grounded in your ready documents and cite the exact page.
              </p>
            </div>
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
              <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-sm bg-slate-900 px-3.5 py-2 text-sm text-white shadow-sm">
                {pendingQuestion}
              </div>
              <div className="max-w-[95%] rounded-2xl rounded-bl-sm border border-slate-200 bg-white px-4 py-3 shadow-sm">
                <div className="flex items-center gap-2 text-sm font-medium text-slate-800">
                  <Spinner className="h-4 w-4" />
                  <span role="status">{stage ? stageLabel(stage) : "Working..."}</span>
                </div>
                <ol className="mt-3 flex items-center gap-2 text-[11px]">
                  {PIPELINE_STEPS.map((step, index) => {
                    const done = index < currentStep;
                    const active = index === currentStep;
                    return (
                      <li key={step.key} className="flex items-center gap-2">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium ${
                            done
                              ? "bg-emerald-50 text-emerald-800"
                              : active
                                ? "bg-slate-900 text-white"
                                : "bg-slate-100 text-slate-500"
                          }`}
                        >
                          {done ? (
                            <Check className="h-3 w-3" aria-hidden="true" />
                          ) : active ? (
                            <Spinner className="h-3 w-3" />
                          ) : null}
                          {step.label}
                        </span>
                        {index < PIPELINE_STEPS.length - 1 ? (
                          <span className="h-px w-4 bg-slate-200" aria-hidden="true" />
                        ) : null}
                      </li>
                    );
                  })}
                </ol>
                {provisionalText ? (
                  <div
                    className="mt-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 px-3 py-2"
                    aria-label="Provisional answer"
                  >
                    <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                      Provisional answer · not yet validated
                    </p>
                    <p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-700">
                      {provisionalText}
                      <span
                        className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-slate-500 align-middle"
                        aria-hidden="true"
                      />
                    </p>
                  </div>
                ) : null}
              </div>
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
        <p
          role="alert"
          className="flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 ring-1 ring-red-200"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          {streamError}
        </p>
      ) : null}

      {readyDocuments.length > 0 ? (
        <fieldset className="rounded-xl border border-slate-200 p-3">
          <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slate-600">
            Document scope
          </legend>
          <p className="mb-2 text-xs text-slate-500">
            Leave all unchecked to search every ready document.
          </p>
          <div className="flex flex-wrap gap-2">
            {readyDocuments.map((document) => {
              const checked = scopeIds.includes(document.id);
              return (
                <label
                  key={document.id}
                  className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1 text-xs transition ${
                    checked
                      ? "border-slate-900 bg-slate-900 text-white"
                      : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleScope(document.id)}
                    className="sr-only"
                  />
                  <FileText className="h-3 w-3" aria-hidden="true" />
                  <span className="max-w-[180px] truncate">{document.title}</span>
                </label>
              );
            })}
          </div>
        </fieldset>
      ) : (
        <p className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-500">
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
          className="resize-y rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900/10 disabled:bg-slate-100"
        />
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="submit"
            disabled={!activeConversationId || streaming || !question.trim()}
            className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60"
          >
            {streaming ? (
              <Spinner className="h-4 w-4" />
            ) : (
              <Send className="h-4 w-4" aria-hidden="true" />
            )}
            {streaming ? "Generating..." : "Ask"}
          </button>
          {streaming ? (
            <button
              type="button"
              onClick={stopStreaming}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 px-3 py-2 text-sm font-medium hover:bg-slate-50"
            >
              <Square className="h-3.5 w-3.5" aria-hidden="true" />
              Stop
            </button>
          ) : null}
          <span className="ml-auto text-xs text-slate-500">
            {effectiveScopeIds.length > 0
              ? `Scope: ${effectiveScopeIds.length} selected document(s)`
              : "Scope: all ready documents"}
          </span>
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
      <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-sm bg-slate-900 px-3.5 py-2 text-sm text-white shadow-sm">
        {message.content}
      </div>
    );
  }

  const citedLabels = [...new Set(message.sources.map((source) => source.citation_label))];

  return (
    <article className="max-w-[95%] rounded-2xl rounded-bl-sm border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
        <span className="rounded-md bg-slate-100 p-1 text-slate-700">
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
        </span>
        DocuMind
        {message.model ? (
          <span className="font-normal normal-case text-slate-400">
            · {message.model}
          </span>
        ) : null}
      </div>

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
        <div className="mt-3 border-t border-slate-100 pt-2">
          <p className="mb-1.5 inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
            Sources
          </p>
          <div className="flex flex-wrap gap-2">
            {message.sources.map((source) => (
              <button
                key={`${source.citation_label}-${source.document_id ?? "doc"}-${source.page_start ?? "p"}`}
                type="button"
                onClick={() => onCitation(source)}
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-800 hover:border-slate-900 hover:bg-slate-50"
              >
                <FileText className="h-3 w-3" aria-hidden="true" />
                {source.citation_label}
                {source.page_start !== null ? ` · page ${source.page_start}` : ""}
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {message.state === "complete" ? (
        <div className="mt-3 flex items-center gap-2 text-xs text-slate-500">
          <span>Was this helpful?</span>
          <button
            type="button"
            aria-label="Rate answer helpful"
            aria-pressed={feedback === 1}
            disabled={feedbackPending}
            onClick={() => onFeedback(1)}
            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 transition ${
              feedback === 1
                ? "border-emerald-700 bg-emerald-50 text-emerald-900"
                : "border-slate-300 hover:bg-slate-50"
            }`}
          >
            <ThumbsUp className="h-3 w-3" aria-hidden="true" />
            Yes
          </button>
          <button
            type="button"
            aria-label="Rate answer not helpful"
            aria-pressed={feedback === -1}
            disabled={feedbackPending}
            onClick={() => onFeedback(-1)}
            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 transition ${
              feedback === -1
                ? "border-red-700 bg-red-50 text-red-900"
                : "border-slate-300 hover:bg-slate-50"
            }`}
          >
            <ThumbsDown className="h-3 w-3" aria-hidden="true" />
            No
          </button>
        </div>
      ) : null}
    </article>
  );
}
