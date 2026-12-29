# DocuMind AI architecture

[Try the public demo](https://documind-ai-eta-mocha.vercel.app) or [run the local demo](../demo/DEMO.md). Both modes use React, TypeScript and Vite in the browser, FastAPI and SQLAlchemy on the server, and PostgreSQL with pgvector for retrieval. The key differences are who can access a workspace and where processing happens.

| Component | Hosted portfolio demo | Local workflow shown in v1.0.0 |
|---|---|---|
| Browser and API | Vercel and Render | Vite and Uvicorn on loopback |
| Identity | Supabase anonymous Auth with Cloudflare Turnstile | Fixed single workspace, no caller authentication |
| Database | Supabase PostgreSQL with pgvector | Docker PostgreSQL with pgvector |
| Files | Private Supabase Storage | Local filesystem |
| Job runner | Worker thread inside the Render web service | Separate worker process |
| Embeddings | Workers AI BGE Small EN v1.5, 384 dimensions | Sentence Transformers MiniLM L6 v2, 384 dimensions |
| Generation | Workers AI Gemma 4 26B A4B via the OpenAI-compatible adapter | Qwen 2.5 1.5B via Ollama |
| Optional components | Redis and cross-encoder reranking disabled | Optional Redis query-embedding cache, reranking and OTLP export |

## Hosted request path

```mermaid
flowchart TD
  UI[Vercel browser app] -->|Turnstile challenge| Auth[Supabase anonymous Auth]
  Auth -->|Session| UI
  UI -->|REST and POST SSE| API[Render FastAPI]
  API --> Scope[Verify bearer token and resolve workspace]
  Scope --> Files[Private objects]
  Scope --> DB[(PostgreSQL and pgvector)]
  Worker[Render worker thread] -->|Lease indexing job| DB
  Worker -->|Read extraction| Files
  Worker -->|Embed chunks| CF[Cloudflare Workers AI]
  Scope --> Search[Vector and BM25 retrieval]
  Search --> DB
  Search -->|Embed query| CF
  Search --> Context[Rank fusion and bounded context]
  Context -->|Generate| CF
  CF --> Validate[Check citation IDs against selected evidence]
  Validate -->|Save chat turn| DB
  Validate --> API
  Cron[Vercel Cron] --> Function[Protected Vercel function]
  Function -->|Authenticated cleanup| API
```

### Identity and data access

The browser uses Supabase for sign-in. FastAPI validates the bearer token and resolves the workspace from the verified identity. Losing the anonymous session can prevent access to that workspace. CORS restricts browser requests to the configured frontend origin. Authorization still applies to requests made outside a browser.

Repositories scope queries to the workspace. Composite keys and foreign keys constrain relationships across documents, collections, chunks, conversations, citations and jobs. The hosted database uses a TLS-verified session pooler. Alembic revision `public_demo_0003` enables row-level security on application tables and revokes direct table and sequence privileges from the browser roles. Storage credentials remain on the server.

### Ingestion, jobs and deletion

1. FastAPI validates file size, extension and media type. It extracts PDF, DOCX, HTML or Markdown text synchronously, without OCR. An extraction failure can leave a saved original that still counts toward the workspace limit.
2. Indexing creates a PostgreSQL job. The worker claims jobs with `FOR UPDATE SKIP LOCKED`, retains the owner's workspace, renews leases and retries eligible failures. A sleeping free instance pauses processing. Durable job rows allow recovery after it wakes.
3. The worker builds stable chunks with source offsets and computes embeddings outside write transactions. It publishes replacement chunks atomically. Hosted mode limits a document to 500 chunks and an embedding batch to 16.
4. Deletion locks the document and stages files before committing the database change. A rollback attempts to restore staged objects. If Supabase rejects a move with HTTP 400 for optional extraction output, the adapter checks the workspace directory for that filename. Only a successful empty listing permits skipping it. A rejected original move, permission failure, invalid listing or network failure propagates. After commit, the service removes staged objects.

### Retrieval and answers

Vector search uses pgvector cosine distance. Okapi BM25 runs over a bounded corpus within the same workspace and document or collection filters. Both paths exclude expired documents. Reciprocal Rank Fusion combines ranked candidates. Local deployments may enable cross-encoder reranking. Equal vector dimensions do not make different embedding models interchangeable. Reindex if changing models.

The service deduplicates passages, limits context and rechecks sources before generation. Hosted context is capped at 2,000 estimated tokens and output at 512 tokens. Answers can abstain when evidence is insufficient. Citation IDs must refer to the selected sources, but this cannot prove that a passage entails an answer. Open the citation and check the text.

A conversation lease serializes turns. POST-based Server-Sent Events carry progress and completion. Treat interim text as provisional. The completed answer and saved citations are the durable result.

### Budgets and retention

The [public limits](../README.md#public-limits) are enforced on the server. Usage reservations use UTC dates. The UI fetches server values after document requests and chat streams settle, including failure paths. A question can consume quota even if no supported answer is found.

The [configuration template](../.env.example) sets shared defaults of 5 uploads and 25 MiB uploaded per UTC day, 500 MiB of tracked original file sizes and 50,000 estimated daily inference units. These internal units differ from Cloudflare neurons. The default maximum question length is 2,000 characters. Provider limits and shared budgets can block requests before an individual workspace reaches its limit.

After 72 hours, document access and retrieval expire. Vercel schedules [the cleanup function](../frontend/api/cleanup-expired.ts) daily at 04:20 UTC. It checks the cron bearer credential and uses a separate server credential to call the backend over HTTPS. Each invocation requests at most five expired documents. Delays, failures and backlogs can extend physical retention. This process does not guarantee removal of chat history, anonymous identities or workspace metadata.

## Deployment and maintenance

- **Frontend.** Build the `frontend/` project on Vercel. Use [the browser configuration template](../frontend/.env.example) and set the runtime to `hosted_demo`. Only public values belong in `VITE_` variables. Keep cleanup credentials in the function environment. [Vercel configuration](../frontend/vercel.json) defines the daily schedule and browser route fallback.
- **Backend.** Use the hosted settings in [the backend template](../.env.example) with the [web start command](../backend/Procfile). Enable the in-process worker. Keep Supabase credentials and the Workers AI token server-side. Use a dedicated database and review migrations before applying them, especially revocations in the public schema.
- **Availability.** Check [liveness](https://documind-ai-api-jq4x.onrender.com/health/live) and [readiness](https://documind-ai-api-jq4x.onrender.com/health/ready) after allowing for a Render cold start. If only readiness fails, check database availability, TLS and the migration head. For sign-in failures, check the Turnstile hostname, Supabase Auth and allowed frontend origin. For queued work, inspect job leases and worker logs.
- **Free-tier operation.** Review dashboard usage, Supabase inactivity and storage notices, Workers AI allowance and cleanup results. Check for growing anonymous identities and metadata. Rotate a credential if compromised or overprivileged, update affected server settings and verify the deployment. Never publish secrets or paste raw logs into issues.

See [runtime validation](runtime-validation-report.md) for measured results, reporting windows and unverified behavior.
