import {
  AlertCircle,
  Check,
  ChevronDown,
  Eye,
  FileStack,
  FileText,
  RefreshCw,
  Search,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import type { Collection, CollectionDetail, Document, DocumentDetail, Job } from "../api/types";
import {
  Button,
  EmptyState,
  ErrorNotice,
  formatBytes,
  formatDate,
  IconButton,
  LoadingState,
  Modal,
  PageHeader,
  StatusPill,
} from "../components/ui";

const allowedTypes = ".pdf,.docx,.html,.htm,.md,.markdown";

export function DocumentsPage() {
  const refreshLimits = useOutletContext<() => void>();
  const [documents, setDocuments] = useState<Document[]>([]);
  const [total, setTotal] = useState(0);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [collections, setCollections] = useState<Collection[]>([]);
  const [search, setSearch] = useState("");
  const [filterCollection, setFilterCollection] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [detail, setDetail] = useState<DocumentDetail>();
  const [membershipDetails, setMembershipDetails] = useState<CollectionDetail[]>([]);
  const [dragging, setDragging] = useState(false);
  const [pollCount, setPollCount] = useState(0);
  const fileInput = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const [page, jobPage, collectionPage] = await Promise.all([
        api.documents({
          search: search.trim() || undefined,
          collection_id: filterCollection || undefined,
          limit: 100,
        }),
        api.jobs(),
        api.collections(),
      ]);
      setDocuments(page.items);
      setTotal(page.total);
      setJobs(jobPage.items);
      setCollections(collectionPage.items);
      setError("");
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setLoading(false);
    }
  }, [search, filterCollection]);

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 220);
    return () => window.clearTimeout(timer);
  }, [load]);

  useEffect(() => {
    setPollCount(0);
  }, [search, filterCollection]);

  const hasActiveWork =
    documents.some((document) => document.processing_status === "processing" || document.processing_status === "pending") ||
    jobs.some((job) => job.status === "queued" || job.status === "running");

  useEffect(() => {
    if (!hasActiveWork || pollCount >= 15) return;
    const timer = window.setTimeout(() => {
      setPollCount((count) => count + 1);
      void load();
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [hasActiveWork, load, pollCount]);

  const latestJobByDocument = useMemo(() => {
    const map = new Map<string, Job>();
    for (const job of [...jobs].sort(
      (a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at),
    )) {
      if (job.job_type === "document_index" && job.document_id && !map.has(job.document_id)) {
        map.set(job.document_id, job);
      }
    }
    return map;
  }, [jobs]);

  async function upload(file?: File) {
    if (!file) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const document = await api.upload(file);
      refreshLimits();
      setNotice(`${document.original_filename} was extracted and is ready to index.`);
      await load();
      await openDetail(document.id);
    } catch (reason) {
      setError(errorMessage(reason));
      await load();
    } finally {
      setBusy(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function openDetail(id: string) {
    setError("");
    try {
      const [document, collectionDetails] = await Promise.all([
        api.document(id),
        api.collections().then(({ items }) =>
          Promise.all(items.map((collection) => api.collection(collection.id))),
        ),
      ]);
      setDetail(document);
      setMembershipDetails(
        collectionDetails.filter((collection) =>
          collection.documents.some((item) => item.id === document.id),
        ),
      );
    } catch (reason) {
      setError(errorMessage(reason));
    }
  }

  async function runIndex(document: Document, job?: Job) {
    setBusy(true);
    setError("");
    try {
      if (job?.status === "failed") {
        await api.retryJob(job.id);
      } else {
        await api.indexDocument(document.id);
      }
      setNotice(`Indexing queued for ${document.original_filename}.`);
      await load();
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function deleteDocument(document: Document) {
    if (!window.confirm(`Delete “${document.original_filename}” and its extracted text?`)) return;
    setBusy(true);
    setError("");
    try {
      await api.deleteDocument(document.id);
      refreshLimits();
      if (detail?.id === document.id) setDetail(undefined);
      setNotice("Document deleted.");
      await load();
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function changeMembership(collectionId: string, documentId: string, isMember: boolean) {
    setBusy(true);
    setError("");
    try {
      if (isMember) {
        await api.removeDocumentFromCollection(collectionId, documentId);
      } else {
        await api.addDocumentToCollection(collectionId, documentId);
      }
      await openDetail(documentId);
      await load();
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  function onDrop(event: React.DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    void upload(event.dataTransfer.files[0]);
  }

  return (
    <>
      <PageHeader
        eyebrow="Library"
        title="Documents"
        description="Upload, organize, and index the sources used to ground your answers."
        action={
          <Button onClick={() => fileInput.current?.click()} disabled={busy}>
            <Upload size={16} /> Upload document
          </Button>
        }
      />
      {error && <div className="mb-5"><ErrorNotice message={error} onDismiss={() => setError("")} /></div>}
      {notice && (
        <div className="mb-5 flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {notice}
          <IconButton label="Dismiss notice" onClick={() => setNotice("")}><X size={15} /></IconButton>
        </div>
      )}
      <input
        ref={fileInput}
        type="file"
        accept={allowedTypes}
        className="hidden"
        onChange={(event) => void upload(event.target.files?.[0])}
      />

      <div
        onDragEnter={(event) => { event.preventDefault(); setDragging(true); }}
        onDragOver={(event) => event.preventDefault()}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
        }}
        onDrop={onDrop}
        className={`mb-6 flex flex-col items-center justify-center rounded-2xl border border-dashed px-5 py-7 text-center transition-colors ${
          dragging ? "border-neutral-950 bg-neutral-100" : "border-neutral-300 bg-white hover:bg-neutral-50"
        }`}
      >
        <span className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl bg-neutral-100 text-neutral-700">
          <Upload size={18} />
        </span>
        <p className="text-sm font-medium text-neutral-800">
          {busy ? "Uploading…" : "Drop a file here, or browse"}
        </p>
        <p className="mt-1 text-xs text-neutral-400">PDF, DOCX, HTML, or Markdown · processed by your local backend</p>
      </div>

      <div className="mb-4 flex flex-col gap-3 sm:flex-row">
        <label className="relative min-w-0 flex-1">
          <Search size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-neutral-400" />
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search document names…"
            className="h-11 w-full rounded-xl border border-neutral-200 bg-white pl-10 pr-4 text-sm outline-none transition focus:border-neutral-500"
          />
        </label>
        <label className="relative sm:w-56">
          <select
            value={filterCollection}
            onChange={(event) => setFilterCollection(event.target.value)}
            className="h-11 w-full appearance-none rounded-xl border border-neutral-200 bg-white px-3.5 pr-9 text-sm text-neutral-700 outline-none focus:border-neutral-500"
          >
            <option value="">All collections</option>
            {collections.map((collection) => (
              <option key={collection.id} value={collection.id}>{collection.name}</option>
            ))}
          </select>
          <ChevronDown size={15} className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-neutral-400" />
        </label>
        <Button variant="secondary" onClick={() => { setPollCount(0); void load(); }} aria-label="Refresh documents">
          <RefreshCw size={15} />
        </Button>
      </div>

      <div className="overflow-hidden rounded-2xl border border-neutral-200 bg-white shadow-sm shadow-neutral-100/60">
        <div className="flex items-center justify-between border-b border-neutral-100 px-5 py-4">
          <div>
            <h2 className="text-sm font-semibold text-neutral-900">Your files</h2>
            <p className="mt-1 text-xs text-neutral-400">{total} document{total === 1 ? "" : "s"}</p>
          </div>
          {hasActiveWork && <span className="text-xs text-neutral-500">Refreshing processing state…</span>}
        </div>
        {loading && !documents.length ? (
          <div className="px-5"><LoadingState label="Loading documents" /></div>
        ) : documents.length ? (
          <>
            <div className="hidden grid-cols-[minmax(240px,1.7fr)_minmax(120px,0.7fr)_minmax(130px,0.8fr)_100px] gap-4 bg-neutral-50/70 px-5 py-3 text-[10px] font-semibold uppercase tracking-[0.13em] text-neutral-400 md:grid">
              <span>Name</span><span>Status</span><span>Uploaded</span><span className="text-right">Actions</span>
            </div>
            <div className="divide-y divide-neutral-100">
              {documents.map((document) => (
                <DocumentRow
                  key={document.id}
                  document={document}
                  job={latestJobByDocument.get(document.id)}
                  busy={busy}
                  onDetail={() => void openDetail(document.id)}
                  onIndex={() => void runIndex(document, latestJobByDocument.get(document.id))}
                  onDelete={() => void deleteDocument(document)}
                />
              ))}
            </div>
          </>
        ) : (
          <div className="p-5">
            <EmptyState
              icon={<FileStack size={20} />}
              title={search || filterCollection ? "No matching documents" : "No documents yet"}
              description={search || filterCollection ? "Try another search or collection filter." : "Upload a file to begin building your document library."}
              action={!(search || filterCollection) ? <Button onClick={() => fileInput.current?.click()}><Upload size={15} /> Upload a file</Button> : undefined}
            />
          </div>
        )}
      </div>

      {detail && (
        <Modal title="Document details" onClose={() => setDetail(undefined)}>
          <div className="flex flex-col gap-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="break-all font-semibold text-neutral-900">{detail.original_filename}</p>
                <p className="mt-1 text-xs text-neutral-500">{formatBytes(detail.file_size)} · {detail.file_type}</p>
              </div>
              <StatusPill status={detail.processing_status} />
            </div>
            {detail.error_message && (
              <ErrorNotice message={detail.error_message} />
            )}
            {detail.processing_status === "ready" && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                Extraction is complete. {latestJobByDocument.get(detail.id)?.status === "succeeded"
                  ? "Indexing succeeded; this document is available for retrieval."
                  : "This document still needs indexing before it can ground answers."}
              </div>
            )}
            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-neutral-500">Collections</h3>
              {collections.length ? (
                <div className="space-y-2">
                  {collections.map((collection) => {
                    const included = membershipDetails.some((member) => member.id === collection.id);
                    return (
                      <label key={collection.id} className="flex items-center gap-3 rounded-xl border border-neutral-200 px-3 py-2.5 text-sm">
                        <input
                          type="checkbox"
                          checked={included}
                          disabled={busy}
                          onChange={() => void changeMembership(collection.id, detail.id, included)}
                          className="h-4 w-4 accent-neutral-950"
                        />
                        <span className="flex-1">{collection.name}</span>
                        {included && <Check size={15} className="text-emerald-600" />}
                      </label>
                    );
                  })}
                </div>
              ) : (
                <p className="text-sm text-neutral-500">No collections yet. <Link className="underline" to="/collections" onClick={() => setDetail(undefined)}>Create one</Link>.</p>
              )}
            </div>
            <div>
              <div className="mb-2 flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-neutral-500">Extracted text</h3>
                <span className="text-xs text-neutral-400">{detail.extracted_text?.length.toLocaleString() ?? 0} characters</span>
              </div>
              <pre className="max-h-72 overflow-auto whitespace-pre-wrap rounded-xl border border-neutral-200 bg-neutral-50 p-4 text-xs leading-5 text-neutral-700">
                {detail.extracted_text || "No extracted text is available."}
              </pre>
            </div>
            <div className="flex flex-wrap justify-between gap-2 border-t border-neutral-100 pt-4">
              <Button variant="danger" onClick={() => void deleteDocument(detail)} disabled={busy}>
                <Trash2 size={15} /> Delete
              </Button>
              <div className="flex gap-2">
                <Button variant="secondary" onClick={() => setDetail(undefined)}>Close</Button>
                {detail.processing_status === "ready" && latestJobByDocument.get(detail.id)?.status !== "succeeded" && (
                  <Button onClick={() => void runIndex(detail, latestJobByDocument.get(detail.id))} disabled={busy}>
                    <RefreshCw size={15} /> {latestJobByDocument.get(detail.id)?.status === "failed" ? "Retry indexing" : "Index now"}
                  </Button>
                )}
              </div>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}

function DocumentRow({
  document,
  job,
  busy,
  onDetail,
  onIndex,
  onDelete,
}: {
  document: Document;
  job?: Job;
  busy: boolean;
  onDetail: () => void;
  onIndex: () => void;
  onDelete: () => void;
}) {
  const indexed = document.processing_status === "ready" && job?.status === "succeeded";
  const jobActive = job?.status === "queued" || job?.status === "running";
  const statusLabel = indexed
    ? "indexed"
    : jobActive
      ? job.status
      : job?.status === "failed"
        ? "failed"
        : document.processing_status === "ready"
          ? "extracted"
          : document.processing_stage;
  return (
    <div className="grid gap-3 px-4 py-4 sm:px-5 md:grid-cols-[minmax(240px,1.7fr)_minmax(120px,0.7fr)_minmax(130px,0.8fr)_100px] md:items-center md:gap-4">
      <button type="button" onClick={onDetail} className="flex min-w-0 items-center gap-3 text-left">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-neutral-100 text-neutral-600">
          <FileText size={17} />
        </span>
        <span className="min-w-0">
          <span className="block truncate text-sm font-medium text-neutral-850">{document.original_filename}</span>
          <span className="mt-1 block truncate text-xs text-neutral-400">{formatBytes(document.file_size)} · {document.file_type}</span>
        </span>
      </button>
      <div className="flex items-center gap-2 pl-[52px] md:pl-0">
        <StatusPill status={statusLabel} />
        {job?.status === "failed" && job.error_message && (
          <span className="max-w-40 truncate text-xs text-red-600" title={job.error_message}>{job.error_message}</span>
        )}
        {document.processing_status === "failed" && (
          <span title="Extraction cannot be retried from this API; upload the file again." className="text-neutral-400"><AlertCircle size={14} /></span>
        )}
      </div>
      <span className="pl-[52px] text-xs text-neutral-500 md:pl-0">{formatDate(document.created_at)}</span>
      <div className="flex items-center justify-end gap-1">
        {!indexed && !jobActive && document.processing_status === "ready" && (
          <Button variant="ghost" className="min-h-9 px-2.5 text-xs" onClick={onIndex} disabled={busy}>
            <RefreshCw size={14} /> {job?.status === "failed" ? "Retry" : "Index"}
          </Button>
        )}
        {indexed && <span className="mr-2 text-xs text-emerald-700">Available</span>}
        <IconButton label={`View ${document.original_filename}`} onClick={onDetail}><Eye size={15} /></IconButton>
        <IconButton label={`Delete ${document.original_filename}`} onClick={onDelete} className="hover:text-red-600"><Trash2 size={15} /></IconButton>
      </div>
    </div>
  );
}
