import {
  ArrowDownRight,
  BrainCircuit,
  Database,
  FileStack,
  Network,
  Workflow,
} from "lucide-react";

const screenshots = [
  {
    src: "/demo/screenshots/overview.png",
    alt: "DocuMind AI overview dashboard",
    title: "Workspace overview",
  },
  {
    src: "/demo/screenshots/chat-real-response.png",
    alt: "Actual answer from a persisted multi-document conversation with citations",
    title: "Grounded answer with citations",
  },
  {
    src: "/demo/screenshots/chat-citation-supporting-evidence.png",
    alt: "Supporting passage opened from a document citation",
    title: "Citation evidence",
  },
  {
    src: "/demo/screenshots/jobs.png",
    alt: "Background document indexing jobs and their recorded statuses",
    title: "Background indexing jobs",
  },
  {
    src: "/demo/screenshots/collection-document-managed.png",
    alt: "Documents and membership controls for a collection",
    title: "Collection membership",
  },
  {
    src: "/demo/screenshots/evaluations.png",
    alt: "Synthetic evaluation page and recorded run status",
    title: "Evaluation",
  },
  {
    src: "/demo/screenshots/retrieval-modes-and-evaluation.png",
    alt: "Recorded vector, BM25 and hybrid retrieval API responses and evaluation output",
    title: "Retrieval modes and evaluation",
  },
  {
    src: "/demo/screenshots/mobile-overview.png",
    alt: "DocuMind workspace overview in a mobile viewport",
    title: "Responsive workspace",
  },
];

const features = [
  "PDF, DOCX, Markdown and HTML extraction",
  "384-dimensional all-MiniLM-L6-v2 embeddings",
  "BM25, vector and reciprocal-rank hybrid retrieval",
  "OpenAI-compatible streaming generation with citations",
  "Durable indexing jobs, collections and conversations",
  "Retrieval evaluation, usage reporting and optional reranking",
];

export function PortfolioPage() {
  return (
    <main className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-white/10">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
          <a className="font-semibold tracking-tight" href="#top">DocuMind AI</a>
          <a className="text-sm text-slate-300 hover:text-white" href="#local">
            Run locally <ArrowDownRight aria-hidden="true" className="ml-1 inline size-4" />
          </a>
        </div>
      </header>

      <section id="top" className="mx-auto grid max-w-6xl gap-12 px-6 py-20 md:grid-cols-[1.2fr_0.8fr] md:py-28">
        <div>
          <p className="mb-5 text-sm font-medium uppercase tracking-[0.2em] text-cyan-300">
            Retrieval-augmented generation · portfolio project
          </p>
          <h1 className="max-w-3xl text-4xl font-semibold leading-tight tracking-tight md:text-6xl">
            Ask your documents. Get answers you can trace.
          </h1>
          <p className="mt-6 max-w-2xl text-lg leading-8 text-slate-300">
            DocuMind AI is a local-first document research workspace built around
            hybrid retrieval, persistent indexing jobs, streaming answers and
            source-level citations.
          </p>
          <div className="mt-8 rounded-xl border border-amber-300/30 bg-amber-300/10 p-4 text-sm leading-6 text-amber-100">
            Static portfolio preview only. This page does not connect to a live AI
            backend; the functional application runs locally.
          </div>
          <a
            className="mt-8 inline-flex items-center gap-2 rounded-lg bg-cyan-300 px-5 py-3 font-semibold text-slate-950 transition hover:bg-cyan-200"
            href="#screenshots"
          >
            Explore the application <ArrowDownRight aria-hidden="true" className="size-4" />
          </a>
        </div>
        <div className="flex items-center justify-center">
          <div className="grid w-full max-w-sm grid-cols-2 gap-3">
            {[
              { icon: FileStack, label: "Documents" },
              { icon: Database, label: "PostgreSQL + pgvector" },
              { icon: Network, label: "Hybrid retrieval" },
              { icon: BrainCircuit, label: "Local or hosted models" },
            ].map(({ icon: Icon, label }) => (
              <div key={label} className="flex min-h-32 flex-col justify-between rounded-xl border border-white/10 bg-white/[0.04] p-4">
                <Icon aria-hidden="true" className="size-6 text-cyan-300" />
                <span className="text-sm text-slate-200">{label}</span>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section id="screenshots" className="border-y border-white/10 bg-slate-900/60">
        <div className="mx-auto max-w-6xl px-6 py-16">
          <div className="mb-8">
            <p className="text-sm font-medium uppercase tracking-[0.2em] text-cyan-300">Application preview</p>
            <h2 className="mt-3 text-3xl font-semibold">A look inside DocuMind</h2>
          </div>
          <div className="grid gap-6 md:grid-cols-2">
            {screenshots.map((screenshot) => (
              <figure key={screenshot.src} className="overflow-hidden rounded-xl border border-white/10 bg-slate-950">
                <img
                  src={screenshot.src}
                  alt={screenshot.alt}
                  loading="lazy"
                  className="max-h-[520px] w-full bg-slate-900 object-contain object-top"
                />
                <figcaption className="px-4 py-3 text-sm text-slate-300">{screenshot.title}</figcaption>
              </figure>
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto grid max-w-6xl gap-12 px-6 py-16 md:grid-cols-2">
        <div>
          <p className="text-sm font-medium uppercase tracking-[0.2em] text-cyan-300">Implemented capabilities</p>
          <h2 className="mt-3 text-3xl font-semibold">A complete RAG workflow</h2>
          <ul className="mt-6 space-y-3 text-slate-300">
            {features.map((feature) => (
              <li key={feature} className="flex gap-3">
                <span aria-hidden="true" className="mt-2 size-1.5 shrink-0 rounded-full bg-cyan-300" />
                {feature}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <p className="text-sm font-medium uppercase tracking-[0.2em] text-cyan-300">Architecture</p>
          <h2 className="mt-3 text-3xl font-semibold">Local-first by design</h2>
          <div className="mt-6 space-y-3">
            {[
              ["React + Vite", "Local UI or static portfolio preview"],
              ["FastAPI + worker", "Extraction, indexing, retrieval and SSE"],
              ["PostgreSQL + pgvector", "Documents, vectors, jobs and conversations"],
              ["Model adapters", "MiniLM embeddings and OpenAI-compatible LLMs"],
            ].map(([name, description]) => (
              <div key={name} className="rounded-lg border border-white/10 bg-white/[0.04] p-4">
                <p className="font-medium">{name}</p>
                <p className="mt-1 text-sm text-slate-400">{description}</p>
              </div>
            ))}
            <div className="flex items-center gap-2 pt-1 text-sm text-slate-400">
              <Workflow aria-hidden="true" className="size-4 text-cyan-300" />
              Browser → API → durable worker → database and model providers
            </div>
          </div>
        </div>
      </section>

      <section id="local" className="border-t border-white/10 bg-slate-900/60">
        <div className="mx-auto max-w-6xl px-6 py-16">
          <p className="text-sm font-medium uppercase tracking-[0.2em] text-cyan-300">Try the functional app</p>
          <h2 className="mt-3 text-3xl font-semibold">Run the backend on your machine</h2>
          <p className="mt-4 max-w-3xl leading-7 text-slate-300">
            The Vercel deployment is a static portfolio only. PostgreSQL, the API,
            worker, model inference and uploaded documents are intentionally kept
            local; no public backend or paid inference service is required.
          </p>
          <pre className="mt-6 overflow-x-auto rounded-xl border border-white/10 bg-slate-950 p-5 text-sm leading-7 text-cyan-100">
            <code>{`./demo/run-demo.sh
# Open http://127.0.0.1:5173`}</code>
          </pre>
          <p className="mt-4 text-sm text-slate-400">
            Setup prerequisites, synthetic sample corpus, and verified workflow notes are in{" "}
            <code className="text-slate-200">demo/DEMO.md</code>.
          </p>
        </div>
      </section>
      <footer className="mx-auto max-w-6xl px-6 py-8 text-sm text-slate-500">
        DocuMind AI · static portfolio preview · no live backend connection
      </footer>
    </main>
  );
}
