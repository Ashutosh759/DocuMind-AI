export type RuntimeMode = "local" | "hosted_demo";

function parseHttpsUrl(value: string | undefined, label: string): string | null {
  if (!value?.trim()) return null;
  try {
    const url = new URL(value.trim());
    if (url.protocol !== "https:" || url.username || url.password) {
      throw new Error(`${label} must be an HTTPS URL without embedded credentials.`);
    }
    return `${url.origin}${url.pathname.replace(/\/+$/, "")}`;
  } catch (error) {
    if (error instanceof Error && error.message.startsWith(label)) throw error;
    throw new Error(`${label} must be a valid HTTPS URL.`);
  }
}

function parseApiBase(value: string | undefined, requireHttps: boolean): string | null {
  if (!value?.trim()) return null;
  const input = value.trim();
  let url: URL;
  try {
    url = new URL(input, window.location.origin);
  } catch {
    throw new Error("VITE_API_BASE_URL must be a valid HTTP(S) URL.");
  }
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) {
    throw new Error("VITE_API_BASE_URL must be an HTTP(S) URL without credentials.");
  }
  if (requireHttps && url.protocol !== "https:") {
    throw new Error("Hosted API requests must use HTTPS.");
  }
  return `${url.origin}${url.pathname.replace(/\/+$/, "")}`;
}

const modeValue = import.meta.env.VITE_RUNTIME_MODE?.trim() || "local";
const mode = modeValue === "hosted_demo" ? "hosted_demo" : "local";
const publicKey =
  import.meta.env.VITE_SUPABASE_ANON_KEY?.trim() ||
  import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY?.trim() ||
  "";

let error: string | null = null;
let apiBaseUrl: string | null = null;
let supabaseUrl: string | null = null;
try {
  if (modeValue !== "hosted_demo" && modeValue !== "local") {
    throw new Error("VITE_RUNTIME_MODE must be local or hosted_demo.");
  }
  apiBaseUrl = parseApiBase(
    import.meta.env.VITE_API_BASE_URL,
    mode === "hosted_demo" || import.meta.env.PROD,
  ) ??
    (mode === "local" ? "http://127.0.0.1:8000" : null);
  if (mode === "hosted_demo") {
    if (!apiBaseUrl) throw new Error("Set VITE_API_BASE_URL to the hosted HTTPS backend.");
    supabaseUrl = parseHttpsUrl(import.meta.env.VITE_SUPABASE_URL, "VITE_SUPABASE_URL");
    if (!supabaseUrl) throw new Error("Set VITE_SUPABASE_URL for hosted authentication.");
    if (!publicKey) {
      throw new Error("Set VITE_SUPABASE_ANON_KEY or VITE_SUPABASE_PUBLISHABLE_KEY.");
    }
    if (!import.meta.env.VITE_TURNSTILE_SITE_KEY?.trim()) {
      throw new Error("Set VITE_TURNSTILE_SITE_KEY for anonymous sign-in protection.");
    }
  }
} catch (reason) {
  error = reason instanceof Error ? reason.message : "Hosted configuration is invalid.";
}

export const runtimeConfig = {
  mode,
  apiBaseUrl,
  supabaseUrl,
  supabasePublicKey: publicKey,
  turnstileSiteKey: import.meta.env.VITE_TURNSTILE_SITE_KEY?.trim() ?? "",
  error,
  hosted: mode === "hosted_demo",
} as const;
