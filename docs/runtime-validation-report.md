# Runtime validation report

This report separates the **historical Phase 5 test checkpoint** from the later **local real-model demonstration**. The recorded tests and demo were run before this publication-preparation task; this document does not claim they were rerun here.

## Historical Phase 5 backend checkpoint

**Recorded:** 2026-12-21 (Asia/Kolkata)  
**Target:** `backend/` in this repository  
**Scope:** backend Phase 5 APIs, migrations, worker and optional Redis cache; not production deployment.

| Check | Recorded result |
|---|---|
| API startup and health | Passed; loopback API liveness/readiness returned HTTP 200 |
| Backend integration suite | 86 passed, 0 failed, 0 skipped |
| Pyright | 0 errors, 0 warnings, 0 information |
| Python compileall | Passed |
| `uv lock --check` | Passed |
| Alembic metadata check | No new upgrade operations detected |
| PostgreSQL API/worker flows | Collection membership, persisted conversation/SSE, job cancellation, evaluation worker/export, usage/dashboard passed |
| Redis integration | Embedding cache miss, round trip, TTL and delete passed |

The run used isolated temporary PostgreSQL 15.20 with pgvector 1.0.0 and Redis 7.4.12. PostgreSQL used a temporary `pgvector/pgvector:pg15` container and isolated `_test` databases; container storage was tmpfs-backed. No development or production database was used. The migration integration test exercised schema upgrade/downgrade/re-upgrade, legacy message sequence backfill, vector/index properties and workspace constraints.

The live API smoke used a fresh isolated database and default workspace. It created a collection and uploaded Markdown, exercised collection membership, persisted a chat turn and SSE completion, queued/cancelled an indexing job, rejected a client-supplied workspace ID, and ran/exported an evaluation from the worker. The uploaded smoke document was not indexed. This model-free checkpoint validated persistence and API behavior, not answer quality or real inference.

## Later local real-model demo

A subsequent local demo is documented in [demo/DEMO.md](../demo/DEMO.md). It used Qwen 2.5 1.5B through local Ollama and `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions), with cross-encoder reranking disabled. The captured workflow exercised PDF/DOCX/HTML/Markdown uploads, indexing jobs, collection views, persisted multi-document chat with citations, a live follow-up response, unsupported-question handling, evaluation, usage and mobile layout. Separate live API calls exercised vector, BM25 and hybrid retrieval.

The recorded `synthetic-v1` run had three supported questions and one unsupported question. On the three supported cases, hit rate, recall@5, MRR and nDCG@5 were 1.0, precision@5 was 0.2, mean answer-token F1 was about 0.857, and citation validity was true on all three. These are measurements on a tiny synthetic dataset, not an independent quality benchmark. Answer-token F1 is lexical overlap rather than semantic correctness. In the original evaluation, the unsupported Project Zephyr question received an unrelated date and invalid citation status. A later targeted unmatched-name guard regression covers that specific pattern; it does not establish general entailment or reliable abstention.

The demo confirms that real local embeddings and generation were exercised. It does not establish production behavior, general answer quality, hosted inference, or optional Redis/OTLP/reranking behavior.

## Publication-preparation frontend check

On 2026-12-22, with the already installed frontend dependencies, `npm run typecheck` and `npm run build` both passed from `frontend/`. Vite transformed 2,500 modules and wrote the static output to the ignored `frontend/dist/` directory, including all eight selected portfolio screenshot assets. No backend test suite was rerun and no application service or database was started for this check.

## Limitations and safety boundary

- The application is unauthenticated and single-user. Keep the API private and loopback-bound.
- No production host, public API, durable hosted file storage or authenticated multi-user deployment was verified.
- External OTLP export, process-kill recovery over long runs and production-scale load were not tested.
- Small synthetic metrics should not be presented as a general benchmark or as real-world document findings.
- The source recordings preserve the original unsupported-evaluation failure; later targeted tests are separate from that footage.
