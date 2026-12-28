import {
  ArrowDownToLine,
  ArrowRight,
  AudioLines,
  Clock3,
  FileStack,
  MessageSquareText,
  Plus,
  Sparkles,
  Upload,
} from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import { runtimeConfig } from "../runtime-config";
import type {
  Conversation,
  DashboardSummary,
  Document,
  DocumentList,
} from "../api/types";
import {
  Button,
  EmptyState,
  ErrorNotice,
  formatBytes,
  formatDate,
  LoadingState,
  MetricCard,
  PageHeader,
  StatusPill,
} from "../components/ui";

export function OverviewPage() {
  const [dashboard, setDashboard] = useState<DashboardSummary>();
  const [documents, setDocuments] = useState<DocumentList>();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [starting, setStarting] = useState(false);
  const navigate = useNavigate();

  async function load() {
    setLoading(true);
    setError("");
    try {
      const [summary, documentPage, conversationPage] = await Promise.all([
        api.dashboard(),
        api.documents({ limit: 5 }),
        api.conversations(),
      ]);
      setDashboard(summary);
      setDocuments(documentPage);
      setConversations(conversationPage.items);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function startChat() {
    setStarting(true);
    try {
      const conversation = await api.createConversation();
      navigate(`/chat/${conversation.id}`);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setStarting(false);
    }
  }

  if (loading && !dashboard) return <LoadingState label="Loading workspace" />;
  const statusCounts = dashboard?.document_status_counts ?? {};
  const activeDocs = (statusCounts.pending ?? 0) + (statusCounts.processing ?? 0);
  const usage = dashboard?.usage;
  const recentDocs = documents?.items ?? [];
  const recentChats = conversations.slice(0, 4);

  return (
    <>
      <PageHeader
        eyebrow="Your workspace"
        title="Good work starts with good sources."
        description="A clear view of your documents, conversations, and processing activity."
        action={
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => navigate("/documents")}>
              <Upload size={16} />
              Upload files
            </Button>
            <Button onClick={startChat} disabled={starting}>
              <Plus size={16} />
              {starting ? "Starting…" : "New chat"}
            </Button>
          </div>
        }
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError("")} />}

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-label="Workspace summary">
        <MetricCard
          label="Documents"
          value={documents?.total ?? "—"}
          detail={`${statusCounts.ready ?? 0} extracted and ready`}
          icon={<FileStack size={17} />}
        />
        <MetricCard
          label="Conversations"
          value={conversations.length}
          detail="Saved chat history"
          icon={<MessageSquareText size={17} />}
        />
        <MetricCard
          label="In progress"
          value={activeDocs}
          detail={`${dashboard?.job_status_counts.queued ?? 0} queued jobs`}
          icon={<AudioLines size={17} />}
        />
        <MetricCard
          label="Tokens · 24h"
          value={
            usage
              ? (usage.input_tokens + usage.output_tokens).toLocaleString()
              : "—"
          }
          detail={`${usage?.total_requests ?? 0} recorded provider calls`}
          icon={<ArrowDownToLine size={17} />}
        />
      </section>

      <section className="mt-8 grid gap-6 xl:grid-cols-[1.4fr_0.85fr]">
        <div className="rounded-2xl border border-neutral-200 bg-white p-5 shadow-sm shadow-neutral-100/60 sm:p-6">
          <div className="mb-5 flex items-center justify-between">
            <div>
              <h2 className="font-semibold text-neutral-950">Recent documents</h2>
              <p className="mt-1 text-xs text-neutral-500">
                Extracted documents still need indexing before they can ground answers.
              </p>
            </div>
            <Link to="/documents" className="inline-flex items-center gap-1 text-sm font-medium text-neutral-600 hover:text-black">
              All documents <ArrowRight size={15} />
            </Link>
          </div>
          {recentDocs.length ? (
            <div className="divide-y divide-neutral-100">
              {recentDocs.map((document) => (
                <RecentDocument key={document.id} document={document} />
              ))}
            </div>
          ) : (
            <EmptyState
              icon={<FileStack size={20} />}
              title="Your library is ready"
              description="Upload a PDF, DOCX, HTML, or Markdown file to get started."
              action={
                <Button variant="secondary" onClick={() => navigate("/documents")}>
                  <Upload size={15} /> Upload a document
                </Button>
              }
            />
          )}
        </div>

        <div className="rounded-2xl border border-neutral-200 bg-white p-5 shadow-sm shadow-neutral-100/60 sm:p-6">
          <div className="mb-5 flex items-center justify-between">
            <div>
              <h2 className="font-semibold text-neutral-950">Recent conversations</h2>
              <p className="mt-1 text-xs text-neutral-500">Pick up where you left off.</p>
            </div>
            <Clock3 size={17} className="text-neutral-400" />
          </div>
          {recentChats.length ? (
            <div className="space-y-1">
              {recentChats.map((conversation) => (
                <Link
                  key={conversation.id}
                  to={`/chat/${conversation.id}`}
                  className="group flex items-center gap-3 rounded-xl px-3 py-3 hover:bg-neutral-50"
                >
                  <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-neutral-100 text-neutral-500 group-hover:bg-white">
                    <MessageSquareText size={16} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium text-neutral-800">
                      {conversation.title}
                    </span>
                    <span className="mt-1 block text-xs text-neutral-400">
                      {formatDate(conversation.updated_at)}
                    </span>
                  </span>
                  <ArrowRight size={15} className="text-neutral-300 group-hover:text-neutral-600" />
                </Link>
              ))}
            </div>
          ) : (
            <EmptyState
              icon={<Sparkles size={20} />}
              title="Start a conversation"
              description="Ask a question and inspect the evidence behind the answer."
              action={<Button onClick={startChat} disabled={starting}>Start chatting</Button>}
            />
          )}
        </div>
      </section>

      <section className="mt-6 flex flex-col gap-3 rounded-2xl border border-neutral-200 bg-white px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-neutral-100 text-neutral-700">
            <Sparkles size={17} />
          </span>
          <div>
            <p className="text-sm font-semibold text-neutral-900">Grounded answers, with evidence.</p>
            <p className="mt-1 text-xs leading-5 text-neutral-500">
              Answers are limited to indexed documents. Citations link to retrieved evidence.
            </p>
          </div>
        </div>
        {!runtimeConfig.hosted && (
          <Link to="/evaluations" className="shrink-0 text-sm font-medium text-neutral-600 hover:text-black">
            View evaluation runs <ArrowRight size={15} className="ml-1 inline" />
          </Link>
        )}
      </section>
    </>
  );
}

function RecentDocument({ document }: { document: Document }) {
  return (
    <div className="flex items-center gap-3 py-3.5">
      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-neutral-100 text-neutral-500">
        <FileStack size={16} />
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-neutral-800">
          {document.original_filename}
        </p>
        <p className="mt-1 text-xs text-neutral-400">
          {formatBytes(document.file_size)} · {formatDate(document.created_at)}
        </p>
      </div>
      <StatusPill status={document.processing_status} />
    </div>
  );
}
