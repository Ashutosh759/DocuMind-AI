import { chromium } from "./playwright-runtime.mjs";
import { mkdir, rename } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const demo = path.dirname(fileURLToPath(import.meta.url));
const runtime = path.join(demo, ".runtime");
const screenshots = path.join(demo, "screenshots");
await mkdir(runtime, { recursive: true });
await mkdir(screenshots, { recursive: true });

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  recordVideo: { dir: runtime, size: { width: 1440, height: 900 } },
});
const page = await context.newPage();
page.setDefaultTimeout(20000);
const collectionName = `Demo walkthrough collection · ${new Date().toISOString().slice(0, 19).replace("T", " ")}`;
const caption = async (title, detail) => page.evaluate(({ title, detail }) => {
  let box = document.getElementById("demo-caption");
  if (!box) {
    box = document.createElement("aside");
    box.id = "demo-caption";
    Object.assign(box.style, { position: "fixed", zIndex: "99999", left: "28px", top: "18px", maxWidth: "510px", padding: "13px 18px", borderRadius: "12px", background: "rgba(17,24,39,.92)", color: "white", font: "600 16px/1.35 system-ui,sans-serif", boxShadow: "0 8px 30px #0004", pointerEvents: "none" });
    document.body.appendChild(box);
  }
  box.innerHTML = `${title}<div style="font-size:12px;font-weight:400;opacity:.82;margin-top:3px">${detail}</div>`;
}, { title, detail });

try {
  await page.goto("http://127.0.0.1:5173/collections", { waitUntil: "networkidle" });
  await caption("Collections · Create a workspace group", "This action uses the real collections API and persists in PostgreSQL.");
  await page.getByRole("button", { name: /New collection/i }).click();
  await page.getByLabel("Name").fill(collectionName);
  await page.getByLabel(/Description/).fill("Synthetic local demo sources for document-grounded chat.");
  await page.getByRole("button", { name: "Create collection" }).last().click();
  await page.getByRole("button", { name: new RegExp(collectionName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")) }).waitFor({ state: "visible" });
  await page.waitForTimeout(4000);
  await page.screenshot({ path: path.join(screenshots, "collection-created.png"), fullPage: true });

  await page.getByRole("button", { name: new RegExp(collectionName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")) }).click();
  await page.getByText("0 added", { exact: true }).waitFor({ state: "visible" });
  await caption("Document management · Collection membership", "The collection detail view lists source files and their membership controls.");
  await page.waitForTimeout(12000);
  await page.screenshot({ path: path.join(screenshots, "collection-document-managed.png"), fullPage: true });
} finally {
  const video = page.video();
  await context.close();
  await rename(await video.path(), path.join(runtime, "collection-flow.webm"));
  await browser.close();
}
