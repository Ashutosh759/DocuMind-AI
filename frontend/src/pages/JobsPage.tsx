import { AlertCircle, RefreshCw, RotateCcw, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { api, errorMessage } from "../api/client";
import type { Document, EvaluationRun, Job } from "../api/types";
import { useApiResource } from "../hooks/useApiResource";
import {
  Button,
  EmptyState,
  ErrorNotice,
  formatDate,
  LoadingState,
  PageHeader,
  StatusPill,
} from "../components/ui";

type JobData = { jobs: Job[]; documents: Document[]; evaluations: EvaluationRun[] };

export function JobsPage() {
  const { data, loading, error, refresh } = useApiResource<JobData>(async () => {
    const [jobPage, documentPage, evaluationPage] = await Promise.all([
      api.jobs(),
      api.documents({ limit: 100 }),
      api.evaluations(),
    ]);
    return { jobs: jobPage.items, documents: documentPage.items, evaluations: evaluationPage.items };
  });
  const [actionError, setActionError] = useState("");
  const [busyJob, setBusyJob] = useState("");
  const [polls, setPolls] = useState(0);
  const active = data?.jobs.some((job) => job.status === "queued" || job.status === "running") ?? false;

  useEffect(() => {
    if (!active || polls >= 12) return;
    const timer = window.setTimeout(() => {
      setPolls((count) => count + 1);
      void refresh();
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [active, polls, refresh]);

  const documentNames = new Map(data?.documents.map((item) => [item.id, item.original_filename]));
  const evaluationNames = new Map(data?.evaluations.map((item) => [item.id, item.name]));

  async function act(job: Job, action: "retry" | "cancel") {
    setBusyJob(job.id);
    setActionError("");
    try {
      if (action === "retry") await api.retryJob(job.id);
      else await api.cancelJob(job.id);
      setPolls(0);
      await refresh();
    } catch (reason) {
      setActionError(errorMessage(reason));
    } finally {
      setBusyJob("");
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="Background processing"
        title="Jobs"
        description="Track indexing and evaluation work handled by the backend worker."
        action={<Button variant="secondary" onClick={() => { setPolls(0); void refresh(); }}><RefreshCw size={15} /> Refresh</Button>}
      />
      {error && <div className="mb-5"><ErrorNotice message={error} /></div>}
      {actionError && <div className="mb-5"><ErrorNotice message={actionError} onDismiss={() => setActionError("")} /></div>}
      {active && <div className="mb-4 text-xs text-neutral-500">Refreshing active jobs for a limited time…</div>}
      {loading && !data ? (
        <LoadingState label="Loading processing jobs" />
      ) : data?.jobs.length ? (
        <div className="overflow-hidden rounded-2xl border border-neutral-200 bg-white shadow-sm shadow-neutral-100/60">
          <div className="hidden grid-cols-[minmax(190px,1fr)_minmax(180px,1fr)_120px_100px_140px] gap-4 border-b border-neutral-100 bg-neutral-50/70 px-5 py-3 text-[10px] font-semibold uppercase tracking-[0.13em] text-neutral-400 md:grid">
            <span>Job</span><span>Resource</span><span>Status</span><span>Attempts</span><span className="text-right">Actions</span>
          </div>
          <div className="divide-y divide-neutral-100">
            {data.jobs.map((job) => {
              const resource = job.document_id
                ? documentNames.get(job.document_id) ?? `Document ${job.document_id.slice(0, 8)}`
                : job.evaluation_run_id
                  ? evaluationNames.get(job.evaluation_run_id) ?? `Evaluation ${job.evaluation_run_id.slice(0, 8)}`
                  : "—";
              return (
                <div key={job.id} className="grid gap-3 px-4 py-4 md:grid-cols-[minmax(190px,1fr)_minmax(180px,1fr)_120px_100px_140px] md:items-center md:gap-4 md:px-5">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-neutral-800">{job.job_type === "document_index" ? "Document indexing" : "Evaluation run"}</p>
                    <p className="mt-1 truncate font-mono text-[10px] text-neutral-400">{job.id}</p>
                    <p className="mt-1 text-[10px] text-neutral-400">Created {formatDate(job.created_at)}</p>
                  </div>
                  <div className="min-w-0 pl-1 md:pl-0">
                    <p className="truncate text-sm text-neutral-700">{resource}</p>
                    {job.error_message && (
                      <p className="mt-1 flex items-start gap-1.5 text-xs text-red-600" title={job.error_message}>
                        <AlertCircle size={13} className="mt-0.5 shrink-0" />
                        <span className="line-clamp-2">{job.error_message}</span>
                      </p>
                    )}
                    {job.status === "running" && job.lease_expires_at && <p className="mt-1 text-[10px] text-neutral-400">Lease ends {formatDate(job.lease_expires_at)}</p>}
                  </div>
                  <div><StatusPill status={job.status} /></div>
                  <span className="text-xs text-neutral-500">{job.attempt_count} / {job.max_attempts}</span>
                  <div className="flex justify-end gap-2">
                    {job.status === "queued" && (
                      <Button variant="secondary" className="min-h-9 px-2.5 text-xs" disabled={busyJob === job.id} onClick={() => void act(job, "cancel")}>
                        <XCircle size={14} /> Cancel
                      </Button>
                    )}
                    {job.status === "failed" && (
                      <Button variant="secondary" className="min-h-9 px-2.5 text-xs" disabled={busyJob === job.id} onClick={() => void act(job, "retry")}>
                        <RotateCcw size={14} /> Retry
                      </Button>
                    )}
                    {job.status === "running" && <span className="text-xs text-neutral-400">Worker active</span>}
                    {(job.status === "succeeded" || job.status === "cancelled") && <span className="text-xs text-neutral-400">{job.completed_at ? formatDate(job.completed_at) : "Finished"}</span>}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ) : (
        <EmptyState
          icon={<RefreshCw size={19} />}
          title="No jobs yet"
          description="Index a document or start an evaluation to see background work here."
        />
      )}
      <p className="mt-4 text-xs leading-5 text-neutral-400">
        Jobs require the backend worker to be running. Only queued jobs can be cancelled; only failed jobs can be retried.
      </p>
    </>
  );
}
