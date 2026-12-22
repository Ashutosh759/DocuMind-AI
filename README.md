# DocuMind AI

DocuMind AI is a locally validated, production-oriented RAG document intelligence application implemented as a single-user local MVP. Upload a small corpus, index it asynchronously, ask questions across sources, and inspect the passages behind generated citations.

> **Scope:** This is a portfolio MVP, not a production multi-user service. The API has no authentication or authorization and must stay private and loopback-bound. The real-model demo used synthetic documents; its evaluation is a small reproducibility check, not a quality benchmark.

## What it demonstrates

- PDF, DOCX, HTML and Markdown upload and text extraction, with source metadata for citations.
- PostgreSQL-backed background indexing and evaluation jobs, with leases, retries and status reporting.
- Workspace-scoped document and collection operations, persisted conversations, POST-based SSE streaming, and citation evidence views.
- Vector retrieval with pgvector, an in-process Okapi BM25 implementation, Reciprocal Rank Fusion (RRF), and optional cross-encoder reranking.
- A versioned synthetic evaluation dataset, usage reporting, request IDs and optional Redis/OTel integrations.

## Architecture

```mermaid
flowchart LR
  UI[React + TypeScript UI] -->|REST + SSE| API[FastAPI]
  API --> Upload[Validate and extract documents]
  Upload --> Store[Private local originals and text]
  API --> Jobs[PostgreSQL job queue]
  Jobs --> Worker[Background worker]
  Worker --> Chunk[Chunk and embed]
  Chunk --> DB[(PostgreSQL + pgvector)]
  API --> Query[RAG query service]
  Query --> Vector[Vector search]
  Query --> BM25[Okapi BM25]
  Vector --> RRF[Reciprocal Rank Fusion]
  BM25 --> RRF
  RRF --> Context[Bounded evidence context]
  Context --> Model[OpenAI-compatible LLM endpoint]
  Model --> Validate[Validate citation IDs]
  Validate --> API
```

The browser talks to a FastAPI backend. Upload parsing is synchronous; indexing and evaluation are durable PostgreSQL jobs claimed by a separate worker. Originals, extracted text and source spans use local filesystem storage. The functional app is not hosted publicly.

## Retrieval and backend details

For hybrid search, PostgreSQL returns workspace- and filter-scoped vector candidates while the backend calculates Okapi BM25 over a bounded scoped corpus (default cap: 10,000 chunks). RRF combines the ranked lists. A cross-encoder can rerank a bounded candidate set, but is disabled by default. The service deduplicates and token-budgets evidence, rechecks source records before generation, then validates returned citation IDs against the selected evidence. Unsupported or invalid evidence produces a safe insufficient-evidence response, though the current named-entity guard is not a general entailment verifier.

Other backend engineering includes SQLAlchemy models and Alembic migrations, workspace-aware composite constraints, stable chunk IDs and source offsets, atomic re-indexing, per-document locks, PostgreSQL `SKIP LOCKED` job claims, expiring leases, retries, persisted chat turns, and provider-reported token counts. Redis embedding cache and OpenTelemetry export are optional.

## Stack

- **Frontend:** React, TypeScript, Vite, React Router, Tailwind CSS.
- **Backend:** Python, FastAPI, Pydantic Settings, SQLAlchemy, Alembic, Uvicorn.
- **Data and work:** PostgreSQL 15+ with pgvector; PostgreSQL-backed worker queue; optional Redis.
- **Models:** `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions) and an OpenAI-compatible generation adapter. The local demo used Qwen 2.5 1.5B through Ollama.
- **Tests:** pytest, SQLite API/component tests, and opt-in isolated PostgreSQL/Redis integration coverage.

## Screenshots

Selected genuine captures from the local application:

| Workspace | Cited answer and evidence |
|---|---|
| ![DocuMind workspace overview](frontend/public/demo/screenshots/overview.png) | ![Actual multi-document response with citations](frontend/public/demo/screenshots/chat-real-response.png) |
| ![Opened supporting citation passage](frontend/public/demo/screenshots/chat-citation-supporting-evidence.png) | ![Background indexing jobs](frontend/public/demo/screenshots/jobs.png) |
| ![Collection document membership](frontend/public/demo/screenshots/collection-document-managed.png) | ![Synthetic evaluation page](frontend/public/demo/screenshots/evaluations.png) |
| ![Recorded retrieval modes and evaluation output](frontend/public/demo/screenshots/retrieval-modes-and-evaluation.png) | ![Mobile workspace overview](frontend/public/demo/screenshots/mobile-overview.png) |

These selected assets under `frontend/public/demo/screenshots/` are the canonical public copies. Local originals and other captures remain in `demo/screenshots/` but are excluded from ordinary commits.

## Demo videos

Two edited local recordings are available in the working tree and are ignored by Git for now:

- `demo/documind-showcase.mp4` — approximately **82 seconds**.
- `demo/documind-technical-walkthrough.mp4` — approximately **178 seconds**.

They preserve actual application responses, citations and recorded evaluation results. Publication links can be added after the videos are hosted; no external URL is claimed here. The earlier combined export and raw browser captures are preserved locally as source material.

## Run locally

The demo startup script uses Docker for PostgreSQL/pgvector, Ollama for local generation, Python/`uv`, and Node/npm. It binds services to loopback and keeps database/uploads under ignored `demo/local-data/`.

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

Run the regular backend suite from `backend/`:

```sh
uv run --group test pytest
```

PostgreSQL migration and Redis integration tests require explicitly configured disposable test resources; read their safeguards and the report before enabling them. Frontend checks:

```sh
cd frontend
npm run typecheck
npm run build
```

A **historical Phase 5 checkpoint** recorded 86 passing backend tests, isolated PostgreSQL 15.20/pgvector 1.0.0 and Redis 7.4.12 integration checks, migration lifecycle checks, and API/worker flows. This is not a fresh backend test result from the current publication preparation. During this preparation, `npm run typecheck` and `npm run build` both passed with the existing frontend dependencies. See the validation report for historical backend scope and this frontend check.

The later local-model demo exercised document upload/indexing, persisted multi-document chat with citations, a live follow-up response, vector/BM25/hybrid API requests, an evaluation run, usage reporting and the mobile layout. It used local Qwen and MiniLM models with reranking disabled. Feature implementation and real-model exercise are distinct: optional Redis/OTel/reranking and production hosting were not demonstrated by that run.

## Evaluation and limitations

`synthetic-v1` contains four cases: three supported questions and one unsupported question. In the recorded run, the three supported cases had hit rate, recall@5, MRR and nDCG@5 of 1.0, precision@5 of 0.2, mean answer-token F1 of about 0.857, and valid citations. These are tiny synthetic-data results; token F1 is lexical overlap, not semantic correctness. The unsupported case in that original evaluation returned an unrelated date and had invalid citation status. A later targeted regression covered a conservative unmatched-name abstention guard, but this is not general semantic entailment or a broad abstention guarantee.

Other limits: no authentication or authorization, one local workspace, local filesystem storage, no OCR, and no verified production deployment. Provider-reported token usage is stored when available; costs remain unset without a verified rate card. Do not interpret synthetic sample content or metrics as real research or policy findings.

## Documentation

- [Architecture and data-flow notes](docs/architecture.md)
- [Recorded validation scope and limitations](docs/runtime-validation-report.md)
- [Demo workflow](demo/DEMO.md)

## License

DocuMind's own code is licensed under the [MIT License](LICENSE). Third-party dependencies and model assets retain their respective licenses; model weights are not bundled with this repository.
