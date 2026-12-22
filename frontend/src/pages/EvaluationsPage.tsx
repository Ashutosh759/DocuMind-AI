import {
  ArrowDownToLine,
  BookOpenCheck,
  Info,
  Play,
  RefreshCw,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, errorMessage } from "../api/client";
import type { EvaluationExport, EvaluationRun } from "../api/types";
import { useApiResource } from "../hooks/useApiResource";
import {
  Button,
  EmptyState,
  ErrorNotice,
  formatDate,
  formatMetric,
  LoadingState,
  MetricCard,
  PageHeader,
  StatusPill,
} from "../components/ui";

export function EvaluationsPage() {
  const { data, loading, error, refresh } = useApiResource<{
    runs: EvaluationRun[];
    datasetVersion: string;
    caseCount: number;
  }>(async () => {
    const [runPage, dataset] = await Promise.all([api.evaluations(), api.evaluationDataset()]);
    return {
      runs: runPage.items,
      datasetVersion: dataset.version,
      caseCount: dataset.cases.length,
    };
  });
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<EvaluationExport>();
  const [starting, setStarting] = useState(false);
  const [busyExport, setBusyExport] = useState(false);
  const [actionError, setActionError] = useState("");
  const [polls, setPolls] = useState(0);

  const selectedRun = data?.runs.find((item) => item.id === selectedId);
  const loadDetail = useCallback(async (id: string) => {
    setActionError("");
    try {
      setDetail(await api.evaluationExport(id));
    } catch (reason) {
      setActionError(errorMessage(reason));
    }
  }, []);

  useEffect(() => {
    if (!selectedId) {
      setDetail(undefined);
      return;
    }
    setDetail(undefined);
    void loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  const hasPending = data?.runs.some((run) => run.status === "pending" || run.status === "running") ?? false;
  useEffect(() => {
    if (!hasPending || polls >= 12) return;
    const timer = window.setTimeout(() => {
      setPolls((count) => count + 1);
      void refresh();
      if (selectedId) void loadDetail(selectedId);
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [hasPending, polls, refresh, selectedId, loadDetail]);

  const metrics = useMemo(() => {
    const results = detail?.results ?? [];
    const average = (value: keyof EvaluationExport["results"][number]) => {
      const observed = results
        .map((row) => row[value])
        .filter((item): item is number => typeof item === "number");
      return observed.length
        ? observed.reduce((sum, item) => sum + item, 0) / observed.length
        : null;
    };
    const citationRows = results.filter((row) => typeof row.citation_validity === "boolean");
    const citationRate = citationRows.length
      ? citationRows.filter((row) => row.citation_validity).length / citationRows.length
      : null;
    return {
      hitRate: average("hit_rate"),
      mrr: average("mrr"),
      answerF1: average("answer_token_f1"),
      citationRate,
    };
  }, [detail]);

  async function startRun() {
    setStarting(true);
    setActionError("");
    try {
      const run = await api.createEvaluation(`Synthetic evaluation · ${new Date().toLocaleString()}`);
      setSelectedId(run.id);
      setPolls(0);
      await refresh();
    } catch (reason) {
      setActionError(errorMessage(reason));
    } finally {
      setStarting(false);
    }
  }

  async function downloadCsv(run: EvaluationRun) {
    setBusyExport(true);
    setActionError("");
    try {
      const blob = await api.downloadEvaluationCsv(run.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `documind-evaluation-${run.id.slice(0, 8)}.csv`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (reason) {
      setActionError(errorMessage(reason));
    } finally {
      setBusyExport(false);
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="Quality checks"
        title="Evaluations"
        description="Run a repeatable check against the versioned synthetic question set."
        action={<Button onClick={startRun} disabled={starting}><Play size={15} /> {starting ? "Queueing…" : "Run evaluation"}</Button>}
      />
      {(error || actionError) && <div className="mb-5"><ErrorNotice message={actionError || error} onDismiss={() => setActionError("")} /></div>}
      <div className="mb-6 flex items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3.5 text-sm text-amber-900">
        <Info size={17} className="mt-0.5 shrink-0" />
        <p>
          <span className="font-semibold">Synthetic dataset · {data?.datasetVersion ?? "…"}</span>
          <span className="mt-1 block text-xs leading-5 text-amber-800">
            {data?.caseCount ?? "—"} cases. These checks show retrieval and lexical overlap metrics, not human-verified answer quality. Faithfulness and correctness are unavailable unless separately judged.
          </span>
        </p>
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(300px,0.78fr)_minmax(0,1.4fr)]">
        <section className="overflow-hidden rounded-2xl border border-neutral-200 bg-white shadow-sm shadow-neutral-100/60">
          <div className="flex items-center justify-between border-b border-neutral-100 px-5 py-4">
            <div>
              <h2 className="text-sm font-semibold">Run history</h2>
              <p className="mt-1 text-xs text-neutral-400">{data?.runs.length ?? 0} runs</p>
            </div>
            <Button variant="ghost" className="min-h-8 px-2" onClick={() => { setPolls(0); void refresh(); }} aria-label="Refresh evaluations"><RefreshCw size={15} /></Button>
          </div>
          {loading && !data ? (
            <div className="px-5"><LoadingState label="Loading evaluations" /></div>
          ) : data?.runs.length ? (
            <div className="divide-y divide-neutral-100">
              {data.runs.map((run) => (
                <button
                  key={run.id}
                  type="button"
                  onClick={() => setSelectedId(run.id)}
                  className={`w-full px-5 py-4 text-left transition hover:bg-neutral-50 ${
                    selectedId === run.id ? "bg-neutral-50" : ""
                  }`}
                >
                  <div className="flex items-center justify-between gap-3">
                    <span className="truncate text-sm font-medium text-neutral-800">{run.name}</span>
                    <StatusPill status={run.status} />
                  </div>
                  <span className="mt-1.5 block text-xs text-neutral-400">{formatDate(run.started_at)}</span>
                </button>
              ))}
            </div>
          ) : (
            <div className="p-4">
              <EmptyState
                icon={<BookOpenCheck size={19} />}
                title="No evaluations yet"
                description="Start a synthetic evaluation to record retrieval and answer metrics."
                action={<Button variant="secondary" onClick={startRun} disabled={starting}><Play size={14} /> Run first evaluation</Button>}
              />
            </div>
          )}
        </section>

        <section className="min-w-0">
          {selectedRun ? (
            <>
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-lg font-semibold text-neutral-950">{detail?.run.name ?? selectedRun.name}</h2>
                  <p className="mt-1 text-xs text-neutral-500">{detail?.run.completed_at ? `Completed ${formatDate(detail.run.completed_at)}` : "Results become available when the backend worker completes the run."}</p>
                </div>
                <div className="flex gap-2">
                  {selectedRun.status === "pending" || selectedRun.status === "running" ? (
                    <Button variant="secondary" onClick={() => void loadDetail(selectedRun.id)}><RefreshCw size={14} /> Check status</Button>
                  ) : (
                    <Button variant="secondary" disabled={busyExport || selectedRun.status !== "completed"} onClick={() => void downloadCsv(selectedRun)}>
                      <ArrowDownToLine size={14} /> CSV
                    </Button>
                  )}
                </div>
              </div>
              {selectedRun.status === "pending" || selectedRun.status === "running" ? (
                <div className="rounded-2xl border border-neutral-200 bg-white p-6 text-sm text-neutral-600">
                  <StatusPill status={selectedRun.status} />
                  <p className="mt-3">The run is queued for the PostgreSQL-backed worker. If it stays pending, start the backend worker process.</p>
                </div>
              ) : selectedRun.status === "failed" ? (
                <div className="rounded-2xl border border-red-200 bg-red-50 p-6 text-sm text-red-800">
                  This evaluation failed. Check the associated job for its error details before retrying.
                </div>
              ) : detail ? (
                <>
                  <div className="grid gap-3 sm:grid-cols-2 2xl:grid-cols-4">
                    <MetricCard label="Retrieval hit rate" value={metrics.hitRate == null ? "—" : `${formatMetric(metrics.hitRate * 100, 0)}%`} detail="Mean across cases with a labeled source" icon={<BookOpenCheck size={16} />} />
                    <MetricCard label="Mean reciprocal rank" value={formatMetric(metrics.mrr)} detail="Source rank quality" icon={<BookOpenCheck size={16} />} />
                    <MetricCard label="Answer token F1" value={formatMetric(metrics.answerF1)} detail="Lexical overlap only" icon={<BookOpenCheck size={16} />} />
                    <MetricCard label="Citation validity" value={metrics.citationRate == null ? "—" : `${formatMetric(metrics.citationRate * 100, 0)}%`} detail="Valid citations or supported abstentions" icon={<BookOpenCheck size={16} />} />
                  </div>
                  <div className="mt-5 overflow-hidden rounded-2xl border border-neutral-200 bg-white">
                    <div className="border-b border-neutral-100 px-5 py-4">
                      <h3 className="text-sm font-semibold">Case results</h3>
                    </div>
                    <div className="max-h-[55vh] overflow-auto">
                      <table className="w-full min-w-[700px] text-left text-xs">
                        <thead className="sticky top-0 bg-neutral-50 text-[10px] uppercase tracking-wider text-neutral-400">
                          <tr>
                            <th className="px-4 py-3">Question</th><th className="px-4 py-3">Retrieved source</th><th className="px-4 py-3">Hit rate</th><th className="px-4 py-3">F1</th><th className="px-4 py-3">Faithfulness / correctness</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-neutral-100">
                          {detail.results.map((row, index) => (
                            <tr key={`${row.question}-${index}`} className="align-top">
                              <td className="max-w-64 px-4 py-3 leading-5 text-neutral-700">{row.question}</td>
                              <td className="max-w-48 px-4 py-3 text-neutral-600">{row.retrieved_sources.length ? row.retrieved_sources.map((source) => typeof source === "string" ? source : JSON.stringify(source)).join(", ") : "No source retrieved"}</td>
                              <td className="px-4 py-3 text-neutral-700">{formatMetric(row.hit_rate)}</td>
                              <td className="px-4 py-3 text-neutral-700">{formatMetric(row.answer_token_f1)}</td>
                              <td className="px-4 py-3 text-neutral-400">{formatMetric(row.faithfulness_score)} / {formatMetric(row.correctness_score)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </>
              ) : (
                <LoadingState label="Loading evaluation results" />
              )}
            </>
          ) : (
            <EmptyState
              icon={<BookOpenCheck size={20} />}
              title="Select an evaluation"
              description="Choose a completed run to inspect its measured metrics and per-question results."
            />
          )}
        </section>
      </div>
    </>
  );
}
