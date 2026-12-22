# DocuMind AI architecture

DocuMind is a local, single-user document-research MVP. Its API has no authentication or authorization; workspace scoping protects data relationships inside the application but does not identify callers. Keep the services on loopback and do not expose the backend publicly.

## System diagram

```mermaid
flowchart LR
  Browser[React + TypeScript] -->|REST / POST SSE| API[FastAPI API]
  API --> Resolve[Fixed local workspace resolver]
  API --> Upload[Document API]
  Upload --> Validate[Size, extension, MIME and parser checks]
  Validate --> Extract[PDF / DOCX / HTML / Markdown extraction]
  Extract --> LocalFiles[(Private local original, text, source-span files)]
  API --> JobAPI[Job and evaluation APIs]
  JobAPI --> Queue[(PostgreSQL job rows)]
  Worker[Separate worker] -->|SKIP LOCKED, leases, retries| Queue
  Worker --> Index[Indexing service]
  Index --> Chunk[Stable chunks + source offsets]
  LocalFiles --> Chunk
  Chunk --> Embed[Sentence Transformers adapter]
  Embed --> DB[(PostgreSQL + pgvector)]
  API --> RAG[RAG service]
  RAG --> DB
  RAG --> Vector[Cosine vector retrieval]
  RAG --> BM25[Bounded Okapi BM25]
  Vector --> RRF[Reciprocal Rank Fusion]
  BM25 --> RRF
  RRF --> Rerank[Optional cross-encoder]
  Rerank --> Context[Deduplicated token-budgeted context]
  Context --> Precheck[Revalidate selected sources]
  Precheck --> LLM[OpenAI-compatible generation adapter]
  LLM --> Citations[Validate returned citation IDs]
  Citations --> API
  API --> ChatDB[(Persisted messages, citations, usage)]
  RAG -. optional .-> Redis[(Redis query-embedding cache)]
```

The static portfolio route is a frontend preview; it does not connect to an online backend. The functional application is run locally with the scripts in `demo/`.

## Components and data flow

### Ingestion and indexing

1. The document API validates size, extension, declared MIME type and parsed content. The configured default maximum upload size is 20 MiB. OCR is not implemented.
2. PDF, DOCX, HTML and Markdown are converted to text. The original, extracted text and source spans are stored as private local files; upload extraction is synchronous.
3. Indexing is queued as a PostgreSQL-backed job. A separate worker claims work with `FOR UPDATE SKIP LOCKED`, leases, heartbeats and retries.
4. The indexing service chunks text with stable IDs and source metadata, computes embeddings outside write transactions, then atomically replaces chunks and marks the document ready. A per-document lock is shared with deletion. Failed indexing retains the original and extraction for retry.

### Retrieval and generation

- Vector retrieval uses PostgreSQL pgvector cosine search. Lexical retrieval is an application-side Okapi BM25 implementation over the bounded workspace/filter-scoped corpus; its default cap is 10,000 chunks and an over-cap request fails rather than silently truncating the corpus.
- Hybrid mode fuses vector and BM25 ranks with Reciprocal Rank Fusion (default constant 60). A bounded cross-encoder may rerank the fused candidates; it is disabled by default.
- The context builder deduplicates passages and respects a token budget. Selected sources are reloaded through scoped repositories before generation. Returned citation IDs are checked against those sources before a response is accepted.
- The local demo used `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions) for embeddings and Qwen 2.5 1.5B through Ollama for generation. An OpenAI-compatible adapter supports configured endpoints; hosted inference was not used in the recorded demo.

### Persistence and boundaries

SQLAlchemy models and Alembic migrations define workspaces, collections, documents, collection membership, chunks/vectors, jobs, conversations/messages, citations, usage events and evaluation runs/results. Composite keys and foreign keys enforce same-workspace relationships. Repository queries apply workspace scope; the scope resolver uses the fixed local workspace and accepts no client-provided workspace ID.

Conversations persist messages, validated citations and provider-reported token usage. Chat uses POST-based Server-Sent Events; interim token events are provisional and the final completion is canonical. A database lease serializes turns per conversation. Estimated cost remains null when no verified pricing is configured.

Redis query-embedding caching and OpenTelemetry export are optional and disabled by default. They are implemented integration points, not requirements for the local run described below.

## Technology

| Area | Technology |
|---|---|
| Frontend | React, TypeScript, Vite, React Router, Tailwind CSS |
| API and worker | Python, FastAPI, Pydantic Settings, SQLAlchemy, Alembic, Uvicorn |
| Database and queue | PostgreSQL 15+ with pgvector; durable job rows and leases |
| Embeddings | Sentence Transformers; 384-dimensional MiniLM in the recorded demo |
| Generation | OpenAI-compatible adapter; local Ollama/Qwen in the recorded demo |
| Optional integrations | Redis embedding cache, OpenTelemetry/OTLP, cross-encoder reranking |
| Tests | pytest, SQLite-based tests, opt-in isolated PostgreSQL/Redis integration tests |

## Validation checkpoints

The detailed Phase 5 validation report records a historical run of 86 passing tests against disposable PostgreSQL 15.20/pgvector 1.0.0 and Redis 7.4.12, plus migration, API and worker checks. The Phase 6 frontend typecheck/build and route smoke were also recorded as passed. These are dated checkpoints, not claims that those commands were rerun during the current publication-preparation work.

A later local demo exercised upload and indexing, persisted multi-document chat with citations, a live follow-up response, vector/BM25/hybrid API calls, a synthetic evaluation, usage reporting and the mobile overview. It used real local MiniLM embeddings and Qwen generation with reranking disabled. The supported synthetic evaluation cases scored hit rate, recall@5, MRR and nDCG@5 of 1.0, precision@5 of 0.2 and mean answer-token F1 around 0.857. The dataset has three supported cases and one unsupported case; the original unsupported evaluation response was incorrect. These small synthetic results do not measure general answer quality. A targeted unmatched-name regression was later added, but it is not a semantic entailment verifier.

## Limitations and deployment boundary

- No caller authentication or authorization; local workspace isolation is not identity verification.
- One local workspace, local filesystem storage, no OCR and no production object-storage adapter.
- No verified public backend deployment, authentication, durable hosted storage or production worker setup.
- The recorded small-model output was variable. Citation-ID validation does not prove that evidence entails an answer.
- Faithfulness/correctness are not scored by the synthetic evaluation. Answer-token F1 is lexical overlap, not semantic correctness.
- The local demo does not demonstrate optional Redis, OTLP or reranking paths.

See [README.md](../README.md) for setup and the current project overview, and [runtime-validation-report.md](runtime-validation-report.md) for historical test details.
