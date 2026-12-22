import { Activity, Cpu, Database, Info, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { API_BASE_URL, api, errorMessage } from "../api/client";
import type { UsageSummary } from "../api/types";
import {
  Button,
  ErrorNotice,
  formatMetric,
  LoadingState,
  MetricCard,
  PageHeader,
  StatusPill,
} from "../components/ui";

export function SettingsPage() {
  const [usage, setUsage] = useState<UsageSummary>();
  const [connection, setConnection] = useState<"checking" | "ready" | "offline">("checking");
  const [error, setError] = useState("");

  async function load() {
    setError("");
    try {
      const [health, summary] = await Promise.all([api.health(), api.usage()]);
      setConnection(health.status === "ready" ? "ready" : "offline");
      setUsage(summary);
    } catch (reason) {
      setConnection("offline");
      setError(errorMessage(reason));
    }
  }

  useEffect(() => {
    void load();
  }, []);

  const safeApiAddress = (() => {
    if (!API_BASE_URL) return "Not configured";
    try {
      const parsed = new URL(API_BASE_URL);
      return `${parsed.origin}${parsed.pathname.replace(/\/$/, "")}`;
    } catch {
      return "Configured API address";
    }
  })();

  return (
    <>
      <PageHeader
        eyebrow="Workspace"
        title="Usage & settings"
        description="Connection health, measured usage, and the current application boundaries."
        action={<Button variant="secondary" onClick={() => void load()}><Activity size={15} /> Check connection</Button>}
      />
      {error && <div className="mb-5"><ErrorNotice message={error} /></div>}
      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Requests · 24h" value={usage?.total_requests ?? "—"} detail="Persisted provider calls" icon={<Activity size={17} />} />
        <MetricCard label="Input tokens · 24h" value={usage?.input_tokens.toLocaleString() ?? "—"} detail="Reported by configured providers" icon={<Cpu size={17} />} />
        <MetricCard label="Output tokens · 24h" value={usage?.output_tokens.toLocaleString() ?? "—"} detail="Reported by configured providers" icon={<Cpu size={17} />} />
        <MetricCard label="Average latency" value={usage?.average_latency_ms == null ? "—" : `${formatMetric(usage.average_latency_ms, 0)} ms`} detail="Measured generation latency" icon={<Activity size={17} />} />
      </section>

      <div className="mt-7 grid gap-5 xl:grid-cols-2">
        <section className="rounded-2xl border border-neutral-200 bg-white p-5 shadow-sm shadow-neutral-100/60 sm:p-6">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="font-semibold text-neutral-950">Backend connection</h2>
              <p className="mt-1 text-sm text-neutral-500">Read-only readiness probe.</p>
            </div>
            <StatusPill status={connection === "checking" ? "pending" : connection === "ready" ? "ready" : "failed"} />
          </div>
          {connection === "checking" && <LoadingState label="Checking backend" />}
          <dl className="mt-5 space-y-3 text-sm">
            <div className="flex items-center justify-between gap-4 border-t border-neutral-100 pt-3">
              <dt className="text-neutral-500">API base</dt>
              <dd className="max-w-[65%] truncate font-mono text-xs text-neutral-700" title={safeApiAddress}>{safeApiAddress}</dd>
            </div>
            <div className="flex items-center justify-between border-t border-neutral-100 pt-3">
              <dt className="text-neutral-500">Usage cache hits · 24h</dt>
              <dd className="font-medium text-neutral-900">{usage?.cache_hits ?? "—"}</dd>
            </div>
            <div className="flex items-center justify-between border-t border-neutral-100 pt-3">
              <dt className="text-neutral-500">Estimated cost</dt>
              <dd className="font-medium text-neutral-900">{usage?.estimated_cost ?? "Not configured"}</dd>
            </div>
          </dl>
        </section>

        <section className="rounded-2xl border border-neutral-200 bg-white p-5 shadow-sm shadow-neutral-100/60 sm:p-6">
          <div className="flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-neutral-100 text-neutral-700"><Database size={18} /></span>
            <div>
              <h2 className="font-semibold text-neutral-950">Model configuration</h2>
              <p className="text-xs text-neutral-500">The API does not expose live provider configuration.</p>
            </div>
          </div>
          <dl className="mt-5 space-y-3 text-sm">
            <div className="border-t border-neutral-100 pt-3">
              <dt className="text-xs text-neutral-400">Embedding default</dt>
              <dd className="mt-1 break-all font-medium text-neutral-800">sentence-transformers/all-MiniLM-L6-v2 · 384 dimensions</dd>
            </div>
            <div className="border-t border-neutral-100 pt-3">
              <dt className="text-xs text-neutral-400">Generation provider/model</dt>
              <dd className="mt-1 text-neutral-500">Configured server-side; not exposed to the browser</dd>
            </div>
            <div className="border-t border-neutral-100 pt-3">
              <dt className="text-xs text-neutral-400">Cost tracking</dt>
              <dd className="mt-1 text-neutral-500">Unavailable until trusted provider pricing is configured</dd>
            </div>
          </dl>
        </section>
      </div>

      <section className="mt-5 rounded-2xl border border-neutral-200 bg-white p-5 sm:p-6">
        <div className="flex items-start gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-neutral-100 text-neutral-700"><ShieldCheck size={17} /></span>
          <div>
            <h2 className="font-semibold text-neutral-950">Privacy & limitations</h2>
            <div className="mt-3 grid gap-3 text-sm leading-6 text-neutral-600 sm:grid-cols-2">
              <p className="flex items-start gap-2"><Info size={15} className="mt-1 shrink-0 text-neutral-400" />This is a local single-user workspace. Authentication is not implemented; do not expose the backend publicly.</p>
              <p className="flex items-start gap-2"><Info size={15} className="mt-1 shrink-0 text-neutral-400" />Answers require indexed documents and must be checked against their cited evidence.</p>
              <p className="flex items-start gap-2"><Info size={15} className="mt-1 shrink-0 text-neutral-400" />Evaluation data is synthetic and does not represent human-reviewed answer quality.</p>
              <p className="flex items-start gap-2"><Info size={15} className="mt-1 shrink-0 text-neutral-400" />Local inference was verified with Qwen 2.5 1.5B; answer quality can vary, so check the cited evidence.</p>
            </div>
          </div>
        </div>
      </section>
    </>
  );
}
