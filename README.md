# DocuMind AI

[**Try the live demo**](https://documind-ai-eta-mocha.vercel.app) · [Architecture](docs/architecture.md) · [Validation report](docs/runtime-validation-report.md)

Upload documents, index them in the background and ask questions across sources. Open a citation beside the answer to check the exact passage DocuMind retrieved. The app combines lexical and vector search with retrieval-augmented generation (RAG).

> **Public portfolio demo.** Use only non-sensitive documents. External AI services process text. The first request can be slow while the free backend wakes up. This demo has no commercial service or availability guarantee.

To try it, upload the synthetic [archive guide](demo/sample-documents/evaluation/archive-guide.md) as a Markdown file in **Documents**. Start indexing and wait for **Indexed** before opening **Chat**. Ask “Where is the cobalt archive stored?” and compare the citation with the guide.

## Public limits

| Limit | Hosted demo |
|---|---|
| Active documents | 3 per workspace, including saved failed extractions |
| File size and PDF length | 5 MiB per file, up to 30 PDF pages |
| Questions | 5 per workspace per UTC day. An insufficient-evidence response can use a question. |
| Document access | 72 hours from upload. Physical deletion runs separately on a best-effort schedule. |

Shared upload and inference budgets can temporarily stop requests even when your workspace has capacity. Clearing browser data or switching browsers can leave you unable to recover an anonymous workspace. Expiration applies to documents. Anonymous identities, workspace metadata and saved chat history can outlive them.

## Demonstrations

The original **v1.0.0** release and videos show the single-user local application. The newer hosted demo adds anonymous authentication, private cloud storage and server-enforced quotas.

- [DocuMind AI — Showcase (1m 22s)](https://github.com/Ashutosh759/DocuMind-AI/releases/download/v1.0.0/documind-showcase.mp4)
- [DocuMind AI — Technical Walkthrough (2m 58s)](https://github.com/Ashutosh759/DocuMind-AI/releases/download/v1.0.0/documind-technical-walkthrough.mp4)

Both videos are attached to the [v1.0.0 release](https://github.com/Ashutosh759/DocuMind-AI/releases/tag/v1.0.0).

## What it demonstrates

- PDF, DOCX, HTML and Markdown upload and text extraction, with source metadata for citations.
- PostgreSQL-backed background indexing with leases, retries and status reporting. Evaluation jobs are available locally.
- Workspace-scoped document and collection operations, persisted conversations, POST-based SSE streaming, and citation evidence views.
- Vector retrieval with pgvector, an in-process Okapi BM25 implementation, Reciprocal Rank Fusion (RRF), and optional cross-encoder reranking.
- Usage reporting and request IDs, plus a local synthetic evaluation dataset and optional observability integrations.

## Architecture

```mermaid
flowchart LR
  UI[React + TypeScript on Vercel] -->|Anonymous sign-in| Auth[Supabase Auth + Turnstile]
  UI -->|Bearer token, REST and SSE| API[FastAPI on Render]
  API --> Store[Private Supabase Storage]
  API --> DB[(Supabase PostgreSQL + pgvector)]
  Worker[Worker inside Render service] -->|Claim jobs| DB
  Worker --> Store
  Worker -->|Embeddings| AI[Cloudflare Workers AI]
  API -->|Query embeddings and generation| AI
  Cron[Vercel daily cleanup] -->|Protected request| API
```

FastAPI verifies the browser session and derives the workspace on the server. The browser has no direct access to application tables. The worker indexes documents using 384-dimensional BGE embeddings. Hybrid retrieval combines pgvector cosine search and Okapi BM25 with Reciprocal Rank Fusion. Gemma generates an answer from bounded evidence. The backend checks citation IDs before accepting the answer.

The Vite frontend uses React Router and Tailwind CSS. SQLAlchemy and Alembic manage database access and migrations. The [architecture guide](docs/architecture.md) covers job leases, rollback, retention, authentication and deployment settings.

Local mode uses a separate worker, filesystem storage and a fixed workspace. The recorded demo used MiniLM for embeddings and Qwen through Ollama for generation. Redis caching and cross-encoder reranking are optional locally and disabled on the hosted service.

## Screenshots

Selected genuine captures from the local application:

| Workspace | Cited answer and evidence |
|---|---|
| ![DocuMind workspace overview](frontend/public/demo/screenshots/overview.png) | ![Actual multi-document response with citations](frontend/public/demo/screenshots/chat-real-response.png) |
| ![Opened supporting citation passage](frontend/public/demo/screenshots/chat-citation-supporting-evidence.png) | ![Background indexing jobs](frontend/public/demo/screenshots/jobs.png) |
| ![Collection document membership](frontend/public/demo/screenshots/collection-document-managed.png) | ![Synthetic evaluation page](frontend/public/demo/screenshots/evaluations.png) |
| ![Recorded retrieval modes and evaluation output](frontend/public/demo/screenshots/retrieval-modes-and-evaluation.png) | ![Mobile workspace overview](frontend/public/demo/screenshots/mobile-overview.png) |

These selected assets under `frontend/public/demo/screenshots/` are the canonical public copies. Keep additional local captures out of commits.

## Run locally

Use a fresh checkout with Python 3.11+, `uv`, Node.js 24, npm, Docker and Ollama. Keep the unauthenticated local API on loopback. The local script binds services to loopback and keeps data under ignored `demo/local-data/`. The hosted demo runs independently of this setup.

```sh
cd backend
uv sync --extra local-models --group test
cd ../frontend
npm ci
cd ..
./demo/run-demo.sh
```

On first run, the demo script may download `qwen2.5:1.5b` through Ollama and the MiniLM embedding weights. Open `http://127.0.0.1:5173`. Stop the processes with:

```sh
./demo/stop-demo.sh
```

The database data is preserved when the demo stops. See [demo/DEMO.md](demo/DEMO.md) for workflow details and prerequisites. Do not expose the unauthenticated API or use real confidential documents with this demo.

## Tests and validation

From the repository root after installing dependencies, run these checks in separate subshells.

```sh
(cd backend && uv run --group test python -m pytest)
(cd frontend && npm run typecheck && npm run build)
```

On 28 December 2026 the backend suite had **124 passes and 2 skips**. The skipped integrations require an isolated PostgreSQL migration database and disposable Redis. Frontend typechecking and the production build passed.

The public demo returned a cited answer for the indexed Project Orchid memo and abstained on an unsupported Project Zephyr question. A second anonymous workspace could not read the original chat. See the [dated results and open checks](docs/runtime-validation-report.md) for evidence and provider usage.

## Evaluation and limitations

`synthetic-v1` contains four cases: three supported questions and one unsupported question. In the recorded run, the three supported cases had hit rate, recall@5, MRR and nDCG@5 of 1.0, precision@5 of 0.2, mean answer-token F1 of about 0.857, and valid citations. These are tiny synthetic-data results; token F1 is lexical overlap, not semantic correctness. The unsupported case in that original evaluation returned an unrelated date and had invalid citation status. A later targeted regression covered a conservative unmatched-name abstention guard, but this is not general semantic entailment or a broad abstention guarantee.

OCR is unavailable. Citation validation checks references, but cannot guarantee accuracy or that a passage supports every claim. Free-tier capacity and provider policies can change. Permanent free hosting is not guaranteed.

## Documentation

- [Architecture and data-flow notes](docs/architecture.md)
- [Recorded validation scope and limitations](docs/runtime-validation-report.md)
- [Demo workflow](demo/DEMO.md)

## License

DocuMind's own code is licensed under the [MIT License](LICENSE). Third-party dependencies and model assets retain their respective licenses; model weights are not bundled with this repository.
