import path from "node:path";
import { pathToFileURL } from "node:url";

const configuredModule = process.env.DOCUMIND_PLAYWRIGHT_MODULE;
const specifier = configuredModule
  ? path.isAbsolute(configuredModule)
    ? pathToFileURL(configuredModule).href
    : configuredModule
  : "playwright";

let playwright;
try {
  playwright = await import(specifier);
} catch (cause) {
  throw new Error(
    "Playwright is required for demo recording. Make it resolvable as the `playwright` package, " +
      "or set DOCUMIND_PLAYWRIGHT_MODULE to its absolute index.mjs path.",
    { cause },
  );
}

if (!playwright.chromium) {
  throw new Error(`The configured Playwright module does not export chromium: ${specifier}`);
}

export const { chromium } = playwright;
