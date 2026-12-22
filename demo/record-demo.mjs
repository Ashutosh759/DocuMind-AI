import { chromium } from "./playwright-runtime.mjs";
import { mkdir, rename } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const demo = path.join(root, "demo");
const shots = path.join(demo, "screenshots");
await mkdir(shots, { recursive: true });

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  deviceScaleFactor: 1,
  recordVideo: { dir: path.join(demo, ".runtime", "recordings"), size: { width: 1440, height: 900 } },
});
const page = await context.newPage();
page.setDefaultTimeout(20000);
const pause = (ms = 6000) => page.waitForTimeout(ms);
const shot = async (name) => page.screenshot({ path: path.join(shots, `${name}.png`), fullPage: true });
const caption = async (title, detail) => page.evaluate(({ title, detail }) => {
  let box = document.getElementById("demo-caption");
  if (!box) {
    box = document.createElement("aside");
    box.id = "demo-caption";
    Object.assign(box.style, {
      position: "fixed", zIndex: "99999", left: "28px", top: "18px", maxWidth: "510px",
      padding: "13px 18px", borderRadius: "12px", background: "rgba(17,24,39,.92)",
      color: "white", font: "600 16px/1.35 system-ui, sans-serif", boxShadow: "0 8px 30px #0004",
      pointerEvents: "none",
    });
    document.body.appendChild(box);
  }
  box.innerHTML = `${title}<div style="font-size:12px;font-weight:400;opacity:.82;margin-top:3px">${detail}</div>`;
}, { title, detail });
const visit = async (route, title, detail, screenshot) => {
  await page.goto(`http://127.0.0.1:5173${route}`, { waitUntil: "networkidle" });
  await caption(title, detail);
  await pause(25000);
  if (screenshot) await shot(screenshot);
};

try {
  await visit("/", "DocuMind AI · Local document research", "A private workspace powered by PostgreSQL, real embeddings, and local Qwen inference.", "overview");

  await page.goto("http://127.0.0.1:5173/documents", { waitUntil: "networkidle" });
  await caption("Documents · Upload and index", "PDF, Word, HTML and Markdown extraction feeds durable background indexing jobs.");
  await pause(5000);
  await shot("documents-before-upload");
  const files = [
    path.join(demo, "sample-documents/trial_results.pdf"),
    path.join(demo, "sample-documents/trial_protocol.docx"),
    path.join(demo, "sample-documents/field_guide.html"),
    path.join(demo, "sample-documents/field_notes.md"),
  ];
  const input = page.locator('input[type="file"]').first();
  for (const file of files) {
    await input.setInputFiles(file);
    await pause(6500);
  }
  await shot("documents-uploaded");

  await visit("/jobs", "Background jobs · Observable work", "See queued and completed extraction, chunking, embedding and indexing jobs.", "jobs");
  await visit("/collections", "Collections · Organize sources", "Collections group related documents and scope later conversations.", "collections");
  await visit("/chat/77a82627-4101-4dbc-9bdd-88991badd508", "Persisted multi-document conversation", "A real local stream answered from the PDF and DOCX; its saved messages and source citations are loaded from PostgreSQL.", "chat-real-response");
  await page.getByRole("button", { name: "Evidence 2" }).waitFor({ state: "visible", timeout: 30000 });
  await page.getByRole("button", { name: "Evidence 2" }).click();
  await caption("Clickable citation · Supporting passage", "Selecting the second citation opens the DOCX protocol passage in the evidence panel.");
  await pause(6000);
  await shot("chat-citation-supporting-evidence");

  const composer = page.getByRole("textbox", { name: /Ask a question about your documents/i });
  await composer.fill("What percentage of seedlings survived in the compost-amended and control groups?");
  await caption("Live response · Local Qwen inference", "This follow-up is submitted through the frontend's POST-based streaming conversation API.");
  const supportedStream = page.waitForResponse((response) => response.url().includes("/messages/stream") && response.request().method() === "POST");
  await composer.press("Enter");
  await (await supportedStream).finished();
  await page.getByText(/92%/).last().waitFor({ state: "visible", timeout: 120000 });
  await pause(7000);
  await shot("chat-streamed-response");

  await composer.fill("What is the exact name of the researcher who won the 2023 Nobel Prize for inventing a cedar growth serum in Cedar Ridge?");
  await caption("Evidence boundary · Unsupported questions", "With no supporting passage, DocuMind should abstain instead of inventing a source-backed answer.");
  const unsupportedStream = page.waitForResponse((response) => response.url().includes("/messages/stream") && response.request().method() === "POST");
  await composer.press("Enter");
  await (await unsupportedStream).finished();
  await page.getByText(/insufficient evidence|not provided|couldn't verify/i).last().waitFor({ state: "visible", timeout: 120000 });
  await pause(12000);
  await shot("chat-insufficient-evidence");

  await visit("/evaluations", "Evaluation · Measured retrieval results", "Synthetic-v1 reports retrieval metrics and explicitly labelled lexical answer-token F1.", "evaluations");
  await visit("/settings", "Usage · Provider-reported activity", "Token counts come from the provider response; costs remain unestimated.", "usage-settings");

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("http://127.0.0.1:5173/", { waitUntil: "networkidle" });
  await caption("Responsive workspace", "The same local interface adapts to a 390-pixel mobile viewport.");
  await pause(10000);
  await shot("mobile-overview");
} finally {
  const video = page.video();
  await context.close();
  await rename(await video.path(), path.join(demo, ".runtime", "documind-full-demo.webm"));
  await browser.close();
}
