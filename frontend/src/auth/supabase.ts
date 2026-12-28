import type { Session, SupabaseClient } from "@supabase/supabase-js";
import { runtimeConfig } from "../runtime-config";

interface TurnstileApi {
  render(
    container: HTMLElement,
    options: {
      sitekey: string;
      callback: (token: string) => void;
      "error-callback": () => void;
      "expired-callback": () => void;
      theme: "light";
    },
  ): string;
  remove(widgetId: string): void;
}

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

let client: SupabaseClient | null = null;
let clientLoading: Promise<SupabaseClient> | null = null;
let initialization: Promise<Session> | null = null;
let turnstileScript: Promise<TurnstileApi> | null = null;

export class HostedAuthenticationError extends Error {
  constructor(message: string, readonly newWorkspaceNeeded = false) {
    super(message);
    this.name = "HostedAuthenticationError";
  }
}

export async function getSupabaseClient(): Promise<SupabaseClient> {
  if (!runtimeConfig.hosted || !runtimeConfig.supabaseUrl || !runtimeConfig.supabasePublicKey) {
    throw new HostedAuthenticationError("Hosted authentication is not configured.");
  }
  if (client) return client;
  clientLoading ??= import("@supabase/supabase-js").then(({ createClient }) => {
    client = createClient(runtimeConfig.supabaseUrl!, runtimeConfig.supabasePublicKey, {
      auth: {
        autoRefreshToken: true,
        persistSession: true,
        detectSessionInUrl: false,
      },
    });
    return client;
  }).catch((error: unknown) => {
    clientLoading = null;
    throw error;
  });
  return clientLoading;
}

export async function initializeAnonymousSession(
  onChallenge: () => void,
): Promise<Session> {
  if (initialization) return initialization;
  const pending = createAnonymousSession(onChallenge);
  initialization = pending;
  try {
    return await pending;
  } finally {
    if (initialization === pending) initialization = null;
  }
}

async function createAnonymousSession(onChallenge: () => void): Promise<Session> {
  const supabase = await getSupabaseClient();
  const existing = await supabase.auth.getSession();
  if (existing.error) {
    throw new HostedAuthenticationError("Could not restore the saved browser session.");
  }
  if (existing.data.session?.access_token) return existing.data.session;

  onChallenge();
  const captchaToken = await requestTurnstileToken();
  const result = await supabase.auth.signInAnonymously({
    options: { captchaToken },
  });
  if (result.error || !result.data.session?.access_token) {
    throw new HostedAuthenticationError(
      "Anonymous sign-in failed. Complete the security check and try again.",
    );
  }
  return result.data.session;
}

export async function getAccessToken(): Promise<string> {
  const supabase = await getSupabaseClient();
  const current = await supabase.auth.getSession();
  if (current.error) {
    throw new HostedAuthenticationError("Your browser session could not be refreshed.");
  }
  let session = current.data.session;
  if (!session) {
    throw new HostedAuthenticationError(
      "Your anonymous session has ended. Reconnect to create a new workspace.",
      true,
    );
  }
  if (session.expires_at && session.expires_at * 1000 < Date.now() + 30_000) {
    const refreshed = await supabase.auth.refreshSession();
    if (refreshed.error || !refreshed.data.session) {
      throw new HostedAuthenticationError(
        "Your anonymous session expired. Reconnect to create a new workspace.",
        true,
      );
    }
    session = refreshed.data.session;
  }
  return session.access_token;
}

async function loadTurnstile(): Promise<TurnstileApi> {
  if (window.turnstile) return window.turnstile;
  if (turnstileScript) return turnstileScript;

  turnstileScript = new Promise<TurnstileApi>((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>(
      'script[src^="https://challenges.cloudflare.com/turnstile/v0/api.js"]',
    );
    const script = existing ?? document.createElement("script");
    const timeout = window.setTimeout(() => reject(new Error("Security check timed out.")), 15_000);
    const ready = () => {
      window.clearTimeout(timeout);
      if (window.turnstile) resolve(window.turnstile);
      else reject(new Error("Security check could not start."));
    };
    script.addEventListener("load", ready, { once: true });
    script.addEventListener("error", () => {
      window.clearTimeout(timeout);
      reject(new Error("Security check could not load."));
    }, { once: true });
    if (!existing) {
      script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
      script.async = true;
      script.defer = true;
      document.head.appendChild(script);
    } else if (window.turnstile) {
      ready();
    }
  }).catch((reason: unknown) => {
    if (!window.turnstile) {
      document.querySelector<HTMLScriptElement>(
        'script[src^="https://challenges.cloudflare.com/turnstile/v0/api.js"]',
      )?.remove();
    }
    turnstileScript = null;
    throw reason;
  });
  return turnstileScript;
}

async function requestTurnstileToken(): Promise<string> {
  const siteKey = runtimeConfig.turnstileSiteKey;
  if (!siteKey) throw new HostedAuthenticationError("The anonymous sign-in security check is not configured.");
  const turnstile = await loadTurnstile();
  const host = document.createElement("div");
  host.className = "documind-turnstile-host";
  host.setAttribute("aria-label", "Anonymous sign-in security check");
  document.body.appendChild(host);

  let widgetId = "";
  try {
    return await new Promise<string>((resolve, reject) => {
      widgetId = turnstile.render(host, {
        sitekey: siteKey,
        theme: "light",
        callback: resolve,
        "error-callback": () => reject(new Error("Security check failed. Try again.")),
        "expired-callback": () => reject(new Error("Security check expired. Try again.")),
      });
    });
  } catch (reason) {
    const message = reason instanceof Error ? reason.message : "Security check failed.";
    throw new HostedAuthenticationError(message);
  } finally {
    if (widgetId) turnstile.remove(widgetId);
    host.remove();
  }
}
