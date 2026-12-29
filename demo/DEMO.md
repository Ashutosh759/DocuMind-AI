# DocuMind AI local demo

[Open the hosted demo](https://documind-ai-eta-mocha.vercel.app) without installing anything. Use only non-sensitive files. The [public limits](../README.md#public-limits) apply there.

This guide reproduces the local workflow shown in the v1.0.0 recordings. Local mode uses a single workspace and an unauthenticated loopback API. The hosted service has a separate database, storage and identity boundary.

## Prerequisites and startup

Start Docker first. Use a fresh checkout with local defaults and no hosted credentials. If a moved checkout reports a bad interpreter for Alembic or Uvicorn, its virtual environment may contain absolute paths to the previous location. Run the setup below in a fresh checkout to keep existing data intact.

The full demo uses Python 3.11+, `uv`, Node.js 24 with npm, Docker and Ollama. The startup script runs PostgreSQL/pgvector in Docker on loopback, downloads `qwen2.5:1.5b` through Ollama when absent, checks/loads MiniLM embeddings, applies migrations, provisions the default workspace, and starts the worker, API and Vite frontend. First-time model downloads can be large and require network access.

```sh
cd backend
uv sync --extra local-models --group test
cd ../frontend
npm ci
cd ..
./demo/run-demo.sh
```

Open `http://127.0.0.1:5173` and check readiness at `http://127.0.0.1:8000/health/ready`. Stop the demo with the following command.

```sh
./demo/stop-demo.sh
```

The database and uploads under ignored `demo/local-data/` are preserved when the app stops. Logs and the local database password are under ignored `demo/.runtime/`. Do not publish either directory.

## Recorded workflow

The original local browser capture demonstrates the workspace overview; PDF, DOCX, HTML and Markdown uploads; synchronous extraction and background indexing; collection management; persisted multi-document answers and citations; an opened evidence passage; a live follow-up; an unsupported question; evaluation and usage pages; and a mobile viewport. The recordings show genuine application responses and actual evaluation outcomes. They were not recreated for publication preparation.

The recordings under `demo/.runtime/` are source material. `documind-full-demo.mp4` is the earlier combined export and `documind-short-demo.mp4` is its older 75-second cut. The newer edits are:

- `documind-showcase.mp4` — approximately 82 seconds for a concise overview.
- `documind-technical-walkthrough.mp4` — approximately 178 seconds for the broader technical workflow.

All MP4 files remain Git-ignored and are not part of Git history. The two edited recordings are published as assets on the [v1.0.0 release](https://github.com/Ashutosh759/DocuMind-AI/releases/tag/v1.0.0):

- [DocuMind AI — Showcase (1m 22s)](https://github.com/Ashutosh759/DocuMind-AI/releases/download/v1.0.0/documind-showcase.mp4)
- [DocuMind AI — Technical Walkthrough (2m 58s)](https://github.com/Ashutosh759/DocuMind-AI/releases/download/v1.0.0/documind-technical-walkthrough.mp4)

Both recordings show the locally running application.

## Real-model and evaluation scope

The captured local run used Ollama `qwen2.5:1.5b` for generation and `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions) for embeddings; cross-encoder reranking was disabled. It exercised live document ingestion/indexing, persisted cited chat, a live follow-up, vector/BM25/hybrid query requests, an evaluation run, usage reporting and mobile layout.

The bundled `synthetic-v1` run contains three supported cases and one unsupported case. On the three supported questions, hit rate, recall@5, MRR and nDCG@5 were 1.0; precision@5 was 0.2; mean answer-token F1 was about 0.857; and citations were valid. These tiny synthetic results are not a human-reviewed or independent quality benchmark. Token F1 measures lexical overlap, not semantic correctness. The original unsupported Project Zephyr evaluation case returned an unrelated date with invalid citation status. A later targeted regression covers a conservative unmatched-name guard for that pattern only; it does not establish general entailment or reliable abstention. The recorded footage preserves the earlier evaluation result.

## Screenshots and source documents

The eight selected genuine screenshots used by the README and portfolio page are committed from `frontend/public/demo/screenshots/`. Keep extra captures in `demo/screenshots/` out of commits. The recording scripts write screenshot outputs to that local directory.

`demo/sample-documents/` contains fictional restoration-trial and policy/archive examples in PDF, DOCX, HTML and Markdown. These are synthetic and must not be represented as real research or policy.

## Optional recording scripts

The scripts `record-demo.mjs`, `record-collection-flow.mjs` and `record-retrieval-modes.mjs` create new screenshots/recordings or call the live local API; they are not needed to run the app or view the preserved footage. They require Playwright and a compatible Chromium installation already available. They first resolve the `playwright` package through Node; for an external install, set `DOCUMIND_PLAYWRIGHT_MODULE` to that installation's absolute `index.mjs` file. No Playwright dependency was added to the frontend or backend manifests.

The recorded scripts can alter local demo state when run: collection and upload flows create records, and retrieval mode recording makes live model/API requests. Review the script and local database state before running them again.

## Safety and limitations

Keep the local API private. Do not expose it through a public tunnel. Neither mode performs OCR. The hosted demo uses Supabase anonymous authentication and private storage, Cloudflare inference and a worker inside the Render service. It disables local evaluation controls, Redis and reranking. See [architecture](../docs/architecture.md) and the [validation report](../docs/runtime-validation-report.md) for details.
