# Runtime validation report

## Hosted portfolio demo · 28 December 2026

[Public application](https://documind-ai-eta-mocha.vercel.app) · [API liveness](https://documind-ai-api-jq4x.onrender.com/health/live) · [API readiness](https://documind-ai-api-jq4x.onrender.com/health/ready)

The hosted checks used synthetic documents and real anonymous browser sessions. The final Render revision was `3dfb34d` on `deploy/public-demo`. The Vercel production deployment was built from `a48e5b5`. Frontend source was unchanged between those revisions. The original [v1.0.0 release](https://github.com/Ashutosh759/DocuMind-AI/releases/tag/v1.0.0) documents the earlier local workflow.

### Observed behavior

| Check | Evidence |
|---|---|
| Service health and persistence | Both health routes returned HTTP 200. Two starts outside deployments were followed by successful readiness checks. Stored documents and conversations remained available. Cold-start latency was not benchmarked. |
| Anonymous access | Turnstile and Supabase anonymous sign-in worked. A separate browser session had an empty library and history. Opening the original conversation URL there returned a missing-item response. |
| Access controls | An unauthenticated usage request returned 401. CORS preflight returned 200 for the demo origin and 400 for an unrelated origin. Database browser-role restrictions and private storage were reviewed separately from CORS. |
| Indexing | A hosted job completed. PostgreSQL recorded 4,332 then 4,356 claim queries across two observations, with no expired running leases at either check. |
| Grounded answer | The Project Orchid answer gave Harbor Room 17, 14 March 2027 at 10 AM. The citation opened the supporting memo. The answer and reference persisted. An unsupported Project Zephyr question produced an insufficient-evidence response. |
| Quotas | Successful upload changed the active count from 1 to 2. Deleting a saved Markdown file changed it from 3 to 2. A completed question changed the remaining allowance from 2 to 1 without a reload. Reload agreed with the database's four reservations out of five. |
| Failed extraction and deletion | The failed PDF had one database row and one object. After the storage correction, deletion left zero matching rows or objects. The active count fell from 2 to 1 automatically. The unrelated indexed memo retained its row and three objects, and its extracted text remained readable. |
| Protected cleanup | Both the public cron function and internal cleanup route rejected unauthenticated requests with 401. A manual Vercel run reached the protected backend with HTTP 200. No records were due for deletion. |
| Inference permissions | The Cloudflare dashboard showed only Workers AI read access within one account. No administration or unrelated resource permissions were listed. |

### Regression checks

The final backend suite at `3dfb34d` recorded **124 passed and 2 skipped**. The skipped tests require an isolated PostgreSQL migration database and a disposable Redis instance. Tests covered quota enforcement, workspace isolation, lease recovery, cleanup idempotence and deletion compensation. Storage regressions included HTTP 400 with missing or present optional files, malformed listings, denied access, server failures and timeouts. These failures were simulated without interrupting the hosted service.

An indexed document in an isolated test disappeared from lexical retrieval after expiry. The compiled PostgreSQL semantic query included workspace and expiry filters. The hosted document had a 72-hour lifetime. The Alembic head was `public_demo_0003`.

The final frontend TypeScript check and Vite production build passed. The Python lock check and offline npm install dry run passed. The local startup and stop scripts passed shell syntax checks. The full local model demo was not rerun for this audit.

### Provider observations on 28 December 2026

These dashboard snapshots have different scopes and reporting windows. They are not per-query costs or forecasts of future free capacity.

| Provider and plan | Observed consumption and billing |
|---|---|
| Render Hobby, Free instance | 2.18 of 750 instance hours, 4 MB of 5 GB bandwidth and 1 of 500 pipeline minutes. Projected December total was USD 0.00. |
| Supabase Free | 26.83 MB database size against 0.5 GB per project. Egress and storage each displayed 0.00 GB after rounding. Invoices shown were USD 0.00. |
| Cloudflare Workers Free | 40.54 of 10,000 daily Workers AI neurons used across the account. |
| Vercel Hobby | The team dashboard reported 2.55 MB fast data transfer and two function invocations in its rolling 30-day window. These totals can lag recent requests. |

No recurring paid plan was required at the time of review. Free services can sleep, pause or deny requests at quota limits. Hosting terms can change. See [deployment and maintenance](architecture.md#deployment-and-maintenance).

### Limits of the evidence

- Vercel showed an active daily 04:20 UTC schedule. Automatic execution has not been observed. The successful manual run did not exercise physical removal of naturally expired production objects.
- Natural expiration in production remains unobserved. Document expiry does not imply immediate physical erasure or deletion of anonymous accounts, workspace metadata and conversations.
- Recovery of an expired job lease passed regression tests. No production process was deliberately killed during an active job.
- The public interface displayed search progress and completed responses. Incremental answer text delivery was not independently verified.
- Refresh on failed upload is deployed. A fresh failed upload was not repeated after the correction. Deletion used the existing failed record.
- A correct citation ID does not establish factual accuracy or entailment. The small synthetic checks do not measure general retrieval quality, large-corpus performance or commercial readiness.

## Historical local backend checkpoint

**Recorded:** 2026-12-21 (Asia/Kolkata)  
**Target:** `backend/` in this repository  
**Scope:** local APIs, migrations, worker and optional Redis cache.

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

## Earlier frontend check

On 2026-12-22, with the already installed frontend dependencies, `npm run typecheck` and `npm run build` both passed from `frontend/`. Vite transformed 2,500 modules and wrote the static output to the ignored `frontend/dist/` directory, including all eight selected portfolio screenshot assets. No backend test suite was rerun and no application service or database was started for this check.
