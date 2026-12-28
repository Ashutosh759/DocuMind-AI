import {
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  FileText,
  MessageSquareText,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  Quote,
  Search,
  ShieldCheck,
  Square,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useOutletContext } from "react-router-dom";
import { ApiError, api, assertResponse, errorMessage } from "../api/client";
import type {
  ChatResponse,
  Citation,
  Collection,
  Conversation,
  Message,
  PersistedCitation,
} from "../api/types";
import { Markdown } from "../components/Markdown";
import {
  Button,
  EmptyState,
  ErrorNotice,
  IconButton,
  LoadingState,
  StatusPill,
} from "../components/ui";

type SourceSelection =
  | { kind: "live"; citation: Citation }
  | { kind: "saved"; citation: PersistedCitation; filename?: string };

type StreamFrame = { event: string; data: string };

function parseFrame(frame: string): StreamFrame | undefined {
  let event = "message";
  const data: string[] = [];
  for (const line of frame.split(/\r?\n/)) {
    if (!line || line.startsWith(":")) continue;
    const separator = line.indexOf(":");
    const field = separator < 0 ? line : line.slice(0, separator);
    const value = separator < 0 ? "" : line.slice(separator + 1).replace(/^ /, "");
    if (field === "event") event = value;
    if (field === "data") data.push(value);
  }
  return data.length ? { event, data: data.join("\n") } : undefined;
}

function makeMessage(conversationId: string, role: Message["role"], content: string): Message {
  return {
    id: `temporary-${crypto.randomUUID()}`,
    conversation_id: conversationId,
    role,
    content,
    input_tokens: null,
    output_tokens: null,
    created_at: new Date().toISOString(),
    citations: [],
  };
}

export function ChatPage() {
  const refreshLimits = useOutletContext<() => void>();
  const { conversationId } = useParams();
  const navigate = useNavigate();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [collections, setCollections] = useState<Collection[]>([]);
  const [conversation, setConversation] = useState<Conversation>();
  const [messages, setMessages] = useState<Message[]>([]);
  const [streamMeta, setStreamMeta] = useState<Record<string, ChatResponse>>({});
  const [relatedSources, setRelatedSources] = useState<Citation[]>([]);
  const [draft, setDraft] = useState("");
  const [selectedCollection, setSelectedCollection] = useState("");
  const [selectedSource, setSelectedSource] = useState<SourceSelection>();
  const [savedFilename, setSavedFilename] = useState("");
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState("");
  const [sourcesOpen, setSourcesOpen] = useState(true);
  const [historySearch, setHistorySearch] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);
  const controllerRef = useRef<AbortController | null>(null);

  const loadHistory = useCallback(async () => {
    try {
      const [conversationPage, collectionPage] = await Promise.all([
        api.conversations(),
        api.collections(),
      ]);
      setConversations(conversationPage.items);
      setCollections(collectionPage.items);
      if (conversationId) {
        const [detail, messagePage] = await Promise.all([
          api.conversation(conversationId),
          api.messages(conversationId),
        ]);
        setConversation(detail);
        setMessages(messagePage.items);
      } else {
        setConversation(undefined);
        setMessages([]);
      }
      setError("");
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setLoading(false);
    }
  }, [conversationId]);

  useEffect(() => {
    setSelectedSource(undefined);
    setSavedFilename("");
    setStreamMeta({});
    setRelatedSources([]);
    void loadHistory();
  }, [loadHistory]);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, status]);

  const visibleConversations = useMemo(
    () =>
      conversations.filter((item) =>
        item.title.toLowerCase().includes(historySearch.toLowerCase()),
      ),
    [conversations, historySearch],
  );

  async function createConversation(collectionId = selectedCollection) {
    setStarting(true);
    setError("");
    try {
      const created = await api.createConversation(collectionId || null);
      setSelectedCollection("");
      await loadHistory();
      navigate(`/chat/${created.id}`);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setStarting(false);
    }
  }

  async function removeConversation(item: Conversation) {
    if (!window.confirm(`Delete “${item.title}” and its saved messages?`)) return;
    try {
      await api.deleteConversation(item.id);
      setConversations((current) => current.filter((value) => value.id !== item.id));
      if (conversationId === item.id) navigate("/chat");
    } catch (reason) {
      setError(errorMessage(reason));
    }
  }

  async function refreshMessages() {
    if (!conversationId) return;
    try {
      const page = await api.messages(conversationId);
      setMessages(page.items);
      const detail = await api.conversation(conversationId);
      setConversation(detail);
      setConversations((current) => {
        const without = current.filter((item) => item.id !== detail.id);
        return [detail, ...without];
      });
    } catch (reason) {
      setError(errorMessage(reason));
    }
  }

  async function sendMessage(event: React.FormEvent) {
    event.preventDefault();
    const question = draft.trim();
    if (!question || !conversationId || streaming) return;

    const userMessage = makeMessage(conversationId, "user", question);
    const assistantMessage = makeMessage(conversationId, "assistant", "");
    setMessages((current) => [...current, userMessage, assistantMessage]);
    setDraft("");
    setStreaming(true);
    setStatus("retrieving");
    setError("");
    const controller = new AbortController();
    controllerRef.current = controller;
    let provisionalAnswer = "";
    let complete = false;

    try {
      const response = await api.streamMessage(conversationId, question, controller.signal);
      await assertResponse(response);
      if (!response.body) throw new Error("The server did not return a readable response stream.");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      const processFrame = (rawFrame: string) => {
        const frame = parseFrame(rawFrame);
        if (!frame) return;
        let payload: unknown;
        try {
          payload = JSON.parse(frame.data);
        } catch {
          throw new Error("The server returned an invalid streaming event.");
        }
        if (frame.event === "status") {
          const value = payload as { status?: string };
          setStatus(value.status ?? "retrieving");
        } else if (frame.event === "token") {
          const value = payload as { text?: string };
          provisionalAnswer += value.text ?? "";
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantMessage.id
                ? { ...item, content: provisionalAnswer }
                : item,
            ),
          );
        } else if (frame.event === "complete") {
          const result = payload as ChatResponse;
          if (!result.assistant_message?.id || typeof result.answer !== "string") {
            throw new Error("The server completed the stream without a validated answer.");
          }
          complete = true;
          setStreamMeta((current) => ({
            ...current,
            [result.assistant_message.id]: result,
          }));
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantMessage.id ? result.assistant_message : item,
            ),
          );
          setSelectedSource(
            result.citations[0]
              ? { kind: "live", citation: result.citations[0] }
              : undefined,
          );
          setRelatedSources(result.retrieved_sources);
          setSourcesOpen(Boolean(result.citations.length || result.retrieved_sources.length));
          setStatus("");
        } else if (frame.event === "error") {
          const value = payload as { detail?: string; status_code?: number };
          throw new ApiError(value.detail || "The answer stream failed.", value.status_code ?? 503);
        }
      };

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        while (true) {
          const delimiter = /\r?\n\r?\n/.exec(buffer);
          if (!delimiter || delimiter.index === undefined) break;
          processFrame(buffer.slice(0, delimiter.index));
          buffer = buffer.slice(delimiter.index + delimiter[0].length);
        }
      }
      buffer += decoder.decode();
      if (buffer.trim()) processFrame(buffer);
      if (!complete && !controller.signal.aborted) {
        throw new Error("The response stream ended before the validated answer arrived.");
      }
    } catch (reason) {
      if (!controller.signal.aborted) setError(errorMessage(reason));
    } finally {
      controllerRef.current = null;
      setStreaming(false);
      refreshLimits();
      setStatus("");
      await refreshMessages();
    }
  }

  function stopGeneration() {
    controllerRef.current?.abort();
  }

  function selectCitation(sourceId: string, meta: ChatResponse) {
    const citation = meta.citations.find((item) => item.source_id === sourceId);
    const retrieved = meta.retrieved_sources.find((item) => item.source_id === sourceId);
    const selected = citation ?? retrieved;
    if (selected) {
      setSelectedSource({ kind: "live", citation: selected });
      setRelatedSources(meta.retrieved_sources);
      setSourcesOpen(true);
    }
  }

  async function selectSavedCitation(citation: PersistedCitation) {
    setSelectedSource({ kind: "saved", citation });
    setRelatedSources([]);
    setSavedFilename("");
    setSourcesOpen(true);
    try {
      const document = await api.document(citation.document_id);
      setSavedFilename(document.original_filename);
    } catch {
      setSavedFilename("Document unavailable");
    }
  }

  const chatContent = (
    <div className={`grid min-h-[calc(100vh-180px)] overflow-hidden rounded-2xl border border-neutral-200 bg-white shadow-sm shadow-neutral-100/70 ${
      sourcesOpen ? "xl:grid-cols-[230px_minmax(0,1fr)_320px]" : "xl:grid-cols-[230px_minmax(0,1fr)]"
    }`}>
      <aside className="hidden border-r border-neutral-200 bg-neutral-50/60 xl:flex xl:flex-col">
        <div className="flex items-center justify-between border-b border-neutral-100 px-4 py-4">
          <span className="text-xs font-semibold uppercase tracking-[0.12em] text-neutral-500">History</span>
          <IconButton label="Start a conversation" onClick={() => void createConversation()} disabled={starting}>
            <Plus size={16} />
          </IconButton>
        </div>
        <label className="relative m-3">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-neutral-400" />
          <input
            value={historySearch}
            onChange={(event) => setHistorySearch(event.target.value)}
            placeholder="Search chats"
            className="h-9 w-full rounded-lg border border-neutral-200 bg-white pl-8 pr-2 text-xs outline-none focus:border-neutral-400"
          />
        </label>
        <div className="flex-1 space-y-1 overflow-y-auto px-2 pb-3">
          {visibleConversations.map((item) => (
            <div key={item.id} className={`group flex items-center rounded-xl ${
              item.id === conversationId ? "bg-white shadow-sm ring-1 ring-neutral-200" : "hover:bg-white"
            }`}>
              <button
                type="button"
                onClick={() => navigate(`/chat/${item.id}`)}
                className="min-w-0 flex-1 px-3 py-2.5 text-left"
              >
                <span className="block truncate text-xs font-medium text-neutral-800">{item.title}</span>
                <span className="mt-1 block text-[10px] text-neutral-400">{new Date(item.updated_at).toLocaleDateString()}</span>
              </button>
              <IconButton
                label={`Delete ${item.title}`}
                onClick={() => void removeConversation(item)}
                className="mr-1 h-7 w-7 opacity-0 group-hover:opacity-100 focus:opacity-100"
              >
                <X size={13} />
              </IconButton>
            </div>
          ))}
          {!visibleConversations.length && <p className="px-3 py-5 text-xs text-neutral-400">No saved chats.</p>}
        </div>
        <div className="border-t border-neutral-100 p-3">
          <label className="mb-2 block text-[10px] font-medium uppercase tracking-wide text-neutral-400">Scope new chat</label>
          <select
            value={selectedCollection}
            onChange={(event) => setSelectedCollection(event.target.value)}
            className="h-9 w-full rounded-lg border border-neutral-200 bg-white px-2 text-xs text-neutral-700"
          >
            <option value="">All documents</option>
            {collections.map((collection) => <option key={collection.id} value={collection.id}>{collection.name}</option>)}
          </select>
        </div>
      </aside>

      <section className="flex min-w-0 flex-col">
        <div className="flex min-h-[62px] items-center justify-between gap-3 border-b border-neutral-100 px-4 sm:px-5">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="truncate text-sm font-semibold text-neutral-900">
                {conversation?.title ?? "Document chat"}
              </h1>
              {conversation?.collection_id && <StatusPill status="collection" />}
            </div>
            <p className="mt-0.5 truncate text-[11px] text-neutral-400">
              {conversation?.collection_id
                ? `Focused on ${collections.find((item) => item.id === conversation.collection_id)?.name ?? "a collection"}`
                : "Answers grounded in your indexed documents"}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <label className="sr-only" htmlFor="mobile-conversation">Conversation</label>
            <select
              id="mobile-conversation"
              value={conversationId ?? ""}
              onChange={(event) => event.target.value && navigate(`/chat/${event.target.value}`)}
              className="mr-1 max-w-36 rounded-lg border border-neutral-200 bg-white px-2 py-2 text-xs xl:hidden"
            >
              <option value="">Choose chat</option>
              {conversations.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
            </select>
            <IconButton
              label={sourcesOpen ? "Hide evidence panel" : "Show evidence panel"}
              onClick={() => setSourcesOpen((open) => !open)}
              className="hidden xl:inline-flex"
            >
              {sourcesOpen ? <PanelRightClose size={17} /> : <PanelRightOpen size={17} />}
            </IconButton>
            <IconButton label="Start a new chat" onClick={() => void createConversation()} disabled={starting}>
              <Plus size={17} />
            </IconButton>
          </div>
        </div>

        <div ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-5 sm:px-7 sm:py-7">
          {loading ? (
            <LoadingState label="Loading conversation" />
          ) : !conversationId ? (
            <div className="mx-auto flex min-h-[55vh] max-w-xl flex-col items-center justify-center text-center">
              <span className="mb-5 flex h-14 w-14 items-center justify-center rounded-2xl bg-neutral-950 text-white">
                <MessageSquareText size={23} />
              </span>
              <h2 className="text-2xl font-semibold tracking-tight text-neutral-950">Ask your documents.</h2>
              <p className="mt-2 max-w-md text-sm leading-6 text-neutral-500">
                Answers are generated from indexed sources. Select a collection for a focused conversation.
              </p>
              <div className="mt-7 flex w-full max-w-sm flex-col gap-3">
                <select
                  aria-label="Choose a collection for this chat"
                  value={selectedCollection}
                  onChange={(event) => setSelectedCollection(event.target.value)}
                  className="h-11 rounded-xl border border-neutral-200 bg-white px-3 text-sm text-neutral-700"
                >
                  <option value="">All indexed documents</option>
                  {collections.map((collection) => <option key={collection.id} value={collection.id}>{collection.name}</option>)}
                </select>
                <Button onClick={() => void createConversation()} disabled={starting}>
                  <Plus size={16} /> {starting ? "Starting…" : "Start a conversation"}
                </Button>
              </div>
              <p className="mt-6 flex items-center gap-2 text-xs text-neutral-400">
                <ShieldCheck size={14} /> Your evidence stays in this workspace.
              </p>
            </div>
          ) : messages.length ? (
            <div className="mx-auto max-w-3xl space-y-7">
              {messages.map((message) => {
                const meta = streamMeta[message.id];
                return (
                  <article key={message.id} className={`flex gap-3 ${message.role === "user" ? "justify-end" : "justify-start"}`}>
                    {message.role === "assistant" && (
                      <span className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-neutral-950 text-white">
                        <MessageSquareText size={15} />
                      </span>
                    )}
                    <div className={`min-w-0 max-w-[88%] ${
                      message.role === "user"
                        ? "rounded-2xl rounded-tr-md bg-neutral-100 px-4 py-3"
                        : "flex-1 pt-1"
                    }`}>
                      <div className="mb-1.5 flex items-center gap-2 text-[10px] font-medium uppercase tracking-[0.12em] text-neutral-400">
                        {message.role === "user" ? "You" : "DocuMind"}
                        {meta?.insufficient_evidence && <span className="rounded-full bg-amber-50 px-2 py-0.5 normal-case tracking-normal text-amber-700">Insufficient evidence</span>}
                      </div>
                      {message.role === "assistant" ? (
                        message.content ? (
                          <Markdown onSourceClick={(sourceId) => meta && selectCitation(sourceId, meta)}>
                            {message.content}
                          </Markdown>
                        ) : (
                          <div className="flex items-center gap-2 py-2 text-sm text-neutral-400">
                            <span className="h-2 w-2 animate-pulse rounded-full bg-neutral-400" />
                            {status === "generating" ? "Preparing a grounded answer…" : "Searching indexed sources…"}
                          </div>
                        )
                      ) : (
                        <p className="whitespace-pre-wrap text-sm leading-6 text-neutral-800">{message.content}</p>
                      )}
                      {message.role === "assistant" && message.citations.length > 0 && (
                        <div className="mt-3 flex flex-wrap gap-2">
                          {meta?.citations.length
                            ? meta.citations.map((citation) => (
                                <button
                                  key={citation.source_id}
                                  type="button"
                                  onClick={() => { setSelectedSource({ kind: "live", citation }); setRelatedSources(meta.retrieved_sources); setSourcesOpen(true); }}
                                  className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-200 bg-white px-2.5 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-50"
                                >
                                  <Quote size={12} /> {citation.source_id} · {citation.filename}
                                </button>
                              ))
                            : message.citations.map((citation, index) => (
                                <button
                                  key={citation.id}
                                  type="button"
                                  onClick={() => void selectSavedCitation(citation)}
                                  className="inline-flex items-center gap-1.5 rounded-lg border border-neutral-200 bg-white px-2.5 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-50"
                                >
                                  <Quote size={12} /> Evidence {index + 1}
                                </button>
                              ))}
                        </div>
                      )}
                    </div>
                    {message.role === "user" && (
                      <span className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-neutral-100 text-xs font-semibold text-neutral-600">U</span>
                    )}
                  </article>
                );
              })}
            </div>
          ) : (
            <div className="flex min-h-[45vh] items-center justify-center">
              <EmptyState
                icon={<MessageSquareText size={20} />}
                title="Ask your first question"
                description="The assistant will search indexed sources and show its evidence alongside the answer."
              />
            </div>
          )}
          {error && <div className="mx-auto mt-5 max-w-3xl"><ErrorNotice message={error} onDismiss={() => setError("")} /></div>}
          <div className="h-4" />
        </div>

        {conversationId && (
          <form onSubmit={(event) => void sendMessage(event)} className="border-t border-neutral-100 bg-white p-3 sm:p-5">
            <div className="mx-auto max-w-3xl rounded-2xl border border-neutral-300 bg-white p-2 shadow-sm transition focus-within:border-neutral-500 focus-within:shadow-md">
              <textarea
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    event.currentTarget.form?.requestSubmit();
                  }
                }}
                maxLength={2000}
                rows={2}
                aria-label="Ask a question about your documents"
                placeholder="Ask a question about your documents…"
                className="max-h-40 min-h-12 w-full resize-y border-0 bg-transparent px-2 py-2 text-sm leading-6 text-neutral-900 outline-none placeholder:text-neutral-400"
                disabled={streaming}
              />
              <div className="flex items-center justify-between px-1 pb-1">
                <span className="text-[10px] text-neutral-400">
                  {conversation?.collection_id ? "Collection-scoped" : "All indexed documents"} · Enter to send
                </span>
                {streaming ? (
                  <Button type="button" variant="secondary" className="min-h-9 px-3" onClick={stopGeneration}>
                    <Square size={13} fill="currentColor" /> Stop
                  </Button>
                ) : (
                  <Button type="submit" className="min-h-9 px-3" disabled={!draft.trim()}>
                    <ArrowUp size={16} /> Send
                  </Button>
                )}
              </div>
            </div>
            <p className="mx-auto mt-2 max-w-3xl text-center text-[10px] text-neutral-400">
              Answers are limited to retrieved document evidence. Check citations before relying on them.
            </p>
          </form>
        )}
      </section>

      {sourcesOpen && (
        <aside className="hidden border-l border-neutral-200 bg-neutral-50/60 xl:flex xl:flex-col">
          <div className="flex items-center justify-between border-b border-neutral-100 px-4 py-4">
            <div>
              <h2 className="text-sm font-semibold text-neutral-900">Evidence</h2>
              <p className="mt-0.5 text-[11px] text-neutral-400">Sources from this workspace</p>
            </div>
            <IconButton label="Close evidence panel" onClick={() => setSourcesOpen(false)}><X size={16} /></IconButton>
          </div>
          <EvidencePanel
            source={selectedSource}
            savedFilename={savedFilename}
            onSelect={(source) => setSelectedSource(source)}
            liveSources={relatedSources}
          />
        </aside>
      )}
      {sourcesOpen && selectedSource && (
        <div className="fixed inset-0 z-40 flex justify-end bg-neutral-950/30 xl:hidden">
          <div className="flex h-full w-[min(92vw,400px)] flex-col border-l border-neutral-200 bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-neutral-100 px-4 py-4">
              <h2 className="text-sm font-semibold">Evidence</h2>
              <IconButton label="Close evidence drawer" onClick={() => setSourcesOpen(false)}><X size={16} /></IconButton>
            </div>
            <EvidencePanel
              source={selectedSource}
              savedFilename={savedFilename}
              onSelect={(source) => setSelectedSource(source)}
              liveSources={relatedSources}
            />
          </div>
        </div>
      )}
    </div>
  );

  return (
    <div className="-mx-1">
      <div className="mb-4 flex items-center justify-between gap-3 xl:hidden">
        <Link to="/" className="inline-flex items-center gap-1 text-xs text-neutral-500 hover:text-neutral-900">
          <ArrowLeft size={14} /> Workspace
        </Link>
        {!conversationId && collections.length > 0 && (
          <select
            aria-label="Choose collection for new chat"
            value={selectedCollection}
            onChange={(event) => setSelectedCollection(event.target.value)}
            className="max-w-40 rounded-lg border border-neutral-200 bg-white px-2 py-2 text-xs"
          >
            <option value="">All documents</option>
            {collections.map((collection) => <option key={collection.id} value={collection.id}>{collection.name}</option>)}
          </select>
        )}
      </div>
      {chatContent}
    </div>
  );
}

function EvidencePanel({
  source,
  savedFilename,
  onSelect,
  liveSources,
}: {
  source?: SourceSelection;
  savedFilename: string;
  onSelect: (source: SourceSelection) => void;
  liveSources: Citation[];
}) {
  return (
    <div className="flex-1 overflow-y-auto p-4">
      {source ? (
        <div>
          <div className="mb-3 flex items-start gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-neutral-200 text-neutral-700">
              <FileText size={16} />
            </span>
            <div className="min-w-0">
              <p className="break-all text-sm font-semibold text-neutral-900">
                {source.kind === "live" ? source.citation.filename : savedFilename || `Document ${source.citation.document_id.slice(0, 8)}`}
              </p>
              <p className="mt-1 text-xs text-neutral-500">
                {source.kind === "live"
                  ? [source.citation.page_number && `Page ${source.citation.page_number}`, source.citation.section_heading].filter(Boolean).join(" · ") || source.citation.source_id
                  : `Saved evidence · ${source.citation.chunk_id.slice(0, 8)}`}
              </p>
            </div>
          </div>
          <div className="rounded-xl border border-neutral-200 bg-white p-4 text-sm leading-6 text-neutral-700">
            <p className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-neutral-400">Quoted evidence</p>
            <blockquote className="border-l-2 border-neutral-300 pl-3">
              {source.citation.quoted_evidence}
            </blockquote>
          </div>
          {source.kind === "live" && (
            <div className="mt-5">
              <p className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-neutral-400">Retrieved sources</p>
              <div className="space-y-2">
                {liveSources.map((citation) => (
                  <button
                    type="button"
                    key={citation.source_id}
                    onClick={() => onSelect({ kind: "live", citation })}
                    className={`w-full rounded-xl border p-3 text-left transition ${
                      citation.source_id === (source.kind === "live" ? source.citation.source_id : "")
                        ? "border-neutral-500 bg-white"
                        : "border-neutral-200 bg-white/70 hover:border-neutral-400"
                    }`}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="truncate text-xs font-medium text-neutral-800">{citation.source_id} · {citation.filename}</span>
                      <ArrowDown size={13} className="shrink-0 rotate-[-45deg] text-neutral-400" />
                    </span>
                    <span className="mt-1 line-clamp-2 block text-xs leading-5 text-neutral-500">{citation.quoted_evidence}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : (
        <EmptyState
          icon={<Quote size={18} />}
          title="No source selected"
          description="Select a citation in an answer to inspect the exact evidence used."
        />
      )}
    </div>
  );
}
