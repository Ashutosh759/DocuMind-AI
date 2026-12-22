import {
  ArrowRight,
  FileStack,
  FolderOpen,
  MessageSquareText,
  Pencil,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import type { Collection, CollectionDetail, Document } from "../api/types";
import {
  Button,
  EmptyState,
  ErrorNotice,
  IconButton,
  LoadingState,
  Modal,
  PageHeader,
  formatDate,
} from "../components/ui";

type Editor = { mode: "create" } | { mode: "edit"; collection: Collection };

export function CollectionsPage() {
  const [collections, setCollections] = useState<Collection[]>([]);
  const [selected, setSelected] = useState<CollectionDetail>();
  const [documents, setDocuments] = useState<Document[]>([]);
  const [editor, setEditor] = useState<Editor>();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const navigate = useNavigate();

  const loadCollections = useCallback(async () => {
    try {
      const result = await api.collections();
      setCollections(result.items);
      setError("");
      if (selected) {
        const detail = await api.collection(selected.id);
        setSelected(detail);
      }
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setLoading(false);
    }
  }, [selected?.id]);

  useEffect(() => {
    void loadCollections();
  }, [loadCollections]);

  async function openCollection(id: string) {
    setError("");
    try {
      const [detail, documentPage] = await Promise.all([
        api.collection(id),
        api.documents({ limit: 100 }),
      ]);
      setSelected(detail);
      setDocuments(documentPage.items);
    } catch (reason) {
      setError(errorMessage(reason));
    }
  }

  function showEditor(nextEditor: Editor) {
    setEditor(nextEditor);
    setName(nextEditor.mode === "edit" ? nextEditor.collection.name : "");
    setDescription(nextEditor.mode === "edit" ? nextEditor.collection.description ?? "" : "");
  }

  async function saveCollection(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (editor?.mode === "edit") {
        await api.updateCollection(editor.collection.id, {
          name: name.trim(),
          description: description.trim() || null,
        });
      } else {
        await api.createCollection(name.trim(), description.trim());
      }
      setEditor(undefined);
      await loadCollections();
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function removeCollection(collection: Collection) {
    if (!window.confirm(`Delete “${collection.name}”? Documents themselves will not be deleted.`)) return;
    setBusy(true);
    try {
      await api.deleteCollection(collection.id);
      if (selected?.id === collection.id) setSelected(undefined);
      await loadCollections();
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function toggleDocument(documentId: string) {
    if (!selected) return;
    const included = selected.documents.some((item) => item.id === documentId);
    setBusy(true);
    setError("");
    try {
      if (included) {
        await api.removeDocumentFromCollection(selected.id, documentId);
      } else {
        await api.addDocumentToCollection(selected.id, documentId);
      }
      await openCollection(selected.id);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function startChat(collection: Collection) {
    setBusy(true);
    setError("");
    try {
      const conversation = await api.createConversation(collection.id);
      navigate(`/chat/${conversation.id}`);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="Organization"
        title="Collections"
        description="Group sources by project and focus conversations on the documents that matter."
        action={<Button onClick={() => showEditor({ mode: "create" })}><Plus size={16} /> New collection</Button>}
      />
      {error && <div className="mb-5"><ErrorNotice message={error} onDismiss={() => setError("")} /></div>}
      {loading ? (
        <LoadingState label="Loading collections" />
      ) : collections.length ? (
        <div className="grid gap-5 xl:grid-cols-[minmax(0,1.3fr)_minmax(320px,0.8fr)]">
          <div className="grid content-start gap-3 sm:grid-cols-2">
            {collections.map((collection) => (
              <button
                type="button"
                key={collection.id}
                onClick={() => void openCollection(collection.id)}
                className={`rounded-2xl border p-5 text-left transition hover:border-neutral-400 hover:shadow-sm ${
                  selected?.id === collection.id ? "border-neutral-950 bg-neutral-50" : "border-neutral-200 bg-white"
                }`}
              >
                <div className="flex items-start justify-between gap-3">
                  <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-neutral-100 text-neutral-700">
                    <FolderOpen size={18} />
                  </span>
                  <span className="rounded-full bg-neutral-100 px-2.5 py-1 text-xs text-neutral-600">
                    {selected?.id === collection.id ? `${selected.documents.length} documents` : "Open to view"}
                  </span>
                </div>
                <h2 className="mt-4 truncate font-semibold text-neutral-900">{collection.name}</h2>
                <p className="mt-1 min-h-10 line-clamp-2 text-sm leading-5 text-neutral-500">
                  {collection.description || "No description"}
                </p>
                <p className="mt-3 text-xs text-neutral-400">Updated {formatDate(collection.updated_at)}</p>
              </button>
            ))}
          </div>

          <section className="overflow-hidden rounded-2xl border border-neutral-200 bg-white shadow-sm shadow-neutral-100/60">
            {selected ? (
              <>
                <div className="flex items-start justify-between gap-3 border-b border-neutral-100 px-5 py-4">
                  <div className="min-w-0">
                    <p className="text-xs font-medium uppercase tracking-[0.12em] text-neutral-400">Collection</p>
                    <h2 className="mt-1 truncate text-lg font-semibold text-neutral-900">{selected.name}</h2>
                    {selected.description && <p className="mt-1 text-sm text-neutral-500">{selected.description}</p>}
                  </div>
                  <div className="flex shrink-0 gap-1">
                    <IconButton label="Edit collection" onClick={() => showEditor({ mode: "edit", collection: selected })}><Pencil size={15} /></IconButton>
                    <IconButton label="Delete collection" onClick={() => void removeCollection(selected)} className="hover:text-red-600"><Trash2 size={15} /></IconButton>
                    <IconButton label="Close collection details" onClick={() => setSelected(undefined)}><X size={15} /></IconButton>
                  </div>
                </div>
                <div className="p-5">
                  <div className="mb-3 flex items-center justify-between">
                    <h3 className="text-sm font-semibold">Documents</h3>
                    <span className="text-xs text-neutral-400">{selected.documents.length} added</span>
                  </div>
                  <div className="mb-5 max-h-72 space-y-1 overflow-y-auto">
                    {documents.map((document) => {
                      const included = selected.documents.some((item) => item.id === document.id);
                      return (
                        <label key={document.id} className="flex cursor-pointer items-center gap-3 rounded-xl px-2.5 py-2 hover:bg-neutral-50">
                          <input
                            type="checkbox"
                            checked={included}
                            disabled={busy}
                            onChange={() => void toggleDocument(document.id)}
                            className="h-4 w-4 accent-neutral-950"
                          />
                          <FileStack size={15} className="shrink-0 text-neutral-400" />
                          <span className="min-w-0 flex-1 truncate text-sm text-neutral-700">{document.original_filename}</span>
                          <span className={`text-xs ${included ? "text-neutral-400" : "text-neutral-500"}`}>
                            {document.processing_status === "ready" ? "extracted" : document.processing_status}
                          </span>
                        </label>
                      );
                    })}
                    {!documents.length && <p className="py-5 text-center text-sm text-neutral-500">Upload documents before adding them.</p>}
                  </div>
                  <Button className="w-full" onClick={() => void startChat(selected)} disabled={busy}>
                    <MessageSquareText size={16} /> Chat with this collection <ArrowRight size={15} />
                  </Button>
                  {!selected.documents.length && <p className="mt-2 text-center text-xs text-neutral-400">Add documents and index them to ground answers.</p>}
                </div>
              </>
            ) : (
              <div className="p-5">
                <EmptyState
                  icon={<FolderOpen size={20} />}
                  title="Choose a collection"
                  description="Select a collection to manage its documents or start a focused conversation."
                />
              </div>
            )}
          </section>
        </div>
      ) : (
        <EmptyState
          icon={<FolderOpen size={20} />}
          title="Create your first collection"
          description="Collections help keep related documents together for focused chat."
          action={<Button onClick={() => showEditor({ mode: "create" })}><Plus size={15} /> Create collection</Button>}
        />
      )}

      {editor && (
        <Modal title={editor.mode === "edit" ? "Edit collection" : "New collection"} onClose={() => setEditor(undefined)}>
          <form onSubmit={(event) => void saveCollection(event)} className="space-y-4">
            <label className="block text-sm font-medium text-neutral-700">
              Name
              <input
                autoFocus
                required
                maxLength={160}
                value={name}
                onChange={(event) => setName(event.target.value)}
                className="mt-1.5 h-11 w-full rounded-xl border border-neutral-200 px-3.5 text-sm outline-none focus:border-neutral-500"
                placeholder="e.g. Product research"
              />
            </label>
            <label className="block text-sm font-medium text-neutral-700">
              Description <span className="font-normal text-neutral-400">optional</span>
              <textarea
                maxLength={4000}
                rows={3}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                className="mt-1.5 w-full resize-y rounded-xl border border-neutral-200 px-3.5 py-3 text-sm outline-none focus:border-neutral-500"
                placeholder="What are these documents about?"
              />
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="secondary" onClick={() => setEditor(undefined)}>Cancel</Button>
              <Button type="submit" disabled={busy || !name.trim()}>{busy ? "Saving…" : editor.mode === "edit" ? "Save changes" : "Create collection"}</Button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
