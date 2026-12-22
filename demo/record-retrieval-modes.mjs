import { chromium } from "./playwright-runtime.mjs";
import { mkdir, rename } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const demo = path.dirname(fileURLToPath(import.meta.url));
const runtime = path.join(demo, ".runtime");
await mkdir(runtime, { recursive: true });

const results = [];
for (const retrieval_mode of ["vector", "bm25", "hybrid"]) {
  const response = await fetch("http://127.0.0.1:8000/api/v1/query", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      question: "How long are records retained?",
      retrieval_mode,
      top_k: 5,
    }),
  });
  if (!response.ok) throw new Error(`${retrieval_mode} returned HTTP ${response.status}`);
  const body = await response.json();
  results.push({
    mode: body.retrieval_mode,
    answer: body.answer,
    cited_sources: body.citations.map((citation) => citation.filename),
    retrieved_sources: body.retrieved_sources.slice(0, 3).map((source) => source.filename),
    insufficient_evidence: body.insufficient_evidence,
    total_request_ms: body.timings_ms.total_request,
  });
}
const evaluationResponse = await fetch("http://127.0.0.1:8000/api/v1/evaluations/ee1d30ba-d7c9-468b-9612-33024dee10b0/export?format=json");
if (!evaluationResponse.ok) throw new Error(`evaluation export returned HTTP ${evaluationResponse.status}`);
const evaluationExport = await evaluationResponse.json();
const average = (field) => {
  const values = evaluationExport.results.map((row) => row[field]).filter((value) => typeof value === "number");
  return values.length ? Number((values.reduce((total, value) => total + value, 0) / values.length).toFixed(4)) : null;
};
const unsupported = evaluationExport.results.find((row) => row.expected_answer === null);
const evaluation = {
  status: evaluationExport.run.status,
  dataset_version: evaluationExport.run.configuration.dataset_version,
  cases: evaluationExport.results.length,
  hit_rate: average("hit_rate"),
  precision_at_k: average("precision_at_k"),
  recall_at_k: average("recall_at_k"),
  mrr: average("mrr"),
  ndcg_at_k: average("ndcg_at_k"),
  mean_answer_token_f1_on_scored_cases: average("answer_token_f1"),
  citation_validity_cases: `${evaluationExport.results.filter((row) => row.citation_validity === true).length}/${evaluationExport.results.length}`,
  unsupported_case: {
    question: unsupported.question,
    answer: unsupported.actual_answer,
    citation_validity: unsupported.citation_validity,
  },
};

const esc = (value) => String(value).replace(/[&<>]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[character]);
const panels = results.map((result) => `
  <section class="panel">
    <div class="command"><span class="prompt">$</span> curl -X POST 127.0.0.1:8000/api/v1/query<br>
      <span class="indent">-d '{"question":"How long are records retained?","retrieval_mode":"${esc(result.mode)}","top_k":5}'</span>
    </div>
    <pre>${esc(JSON.stringify(result, null, 2))}</pre>
  </section>`).join("") + `
  <section class="panel">
    <div class="command"><span class="prompt">$</span> curl 127.0.0.1:8000/api/v1/evaluations/.../export?format=json</div>
    <pre>${esc(JSON.stringify(evaluation, null, 2))}</pre>
  </section>`;

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  recordVideo: { dir: runtime, size: { width: 1440, height: 900 } },
});
const page = await context.newPage();
await page.setContent(`<!doctype html><html><head><meta charset="utf-8"><style>
*{box-sizing:border-box}body{margin:0;background:#f5f5f4;color:#171717;font:15px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace}
main{width:1180px;margin:64px auto}.bar{background:#111827;color:#fff;border-radius:12px;padding:23px 28px;margin-bottom:22px}
.eyebrow{font:12px system-ui,sans-serif;letter-spacing:.12em;text-transform:uppercase;color:#a5b4fc}.bar h1{font:600 25px system-ui,sans-serif;margin:8px 0 3px}.bar p{font:14px system-ui,sans-serif;color:#d1d5db;margin:0}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}.panel{border:1px solid #d6d3d1;border-radius:12px;background:#fff;padding:18px 20px;min-height:220px}.panel:last-child{grid-column:1/-1;min-height:190px}
.command{font-size:13px;line-height:1.65;color:#404040}.prompt{color:#059669;font-weight:bold}.indent{padding-left:16px;color:#525252}pre{white-space:pre-wrap;margin:13px 0 0;color:#171717;font-size:14px}.foot{margin-top:18px;font:12px system-ui,sans-serif;color:#737373}
</style></head><body><main><header class="bar"><div class="eyebrow">Private local API · real model calls</div><h1>Retrieval modes and evaluation</h1><p>Live API responses and the completed synthetic-v1 run; no generated demo metrics.</p></header><div class="grid">${panels}</div><div class="foot">Sentence Transformers: all-MiniLM-L6-v2 · LLM: qwen2.5:1.5b · Cross-encoder reranking: disabled</div></main></body></html>`);
await page.screenshot({ path: path.join(demo, "screenshots", "retrieval-modes-and-evaluation.png"), fullPage: true });
await page.waitForTimeout(35000);
const video = page.video();
await context.close();
await rename(await video.path(), path.join(runtime, "retrieval-modes.webm"));
await browser.close();
