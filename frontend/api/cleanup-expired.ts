declare const process: { env: Record<string, string | undefined> };

export const config = {
  runtime: "nodejs",
  maxDuration: 300,
};

function equalSecret(supplied: string, expected: string): boolean {
  const left = new TextEncoder().encode(supplied);
  const right = new TextEncoder().encode(expected);
  if (left.length !== right.length) return false;
  let difference = 0;
  for (let index = 0; index < left.length; index += 1) {
    difference |= left[index] ^ right[index];
  }
  return difference === 0;
}

export async function GET(request: Request): Promise<Response> {
  const cronSecret = process.env.CRON_SECRET;
  const cleanupSecret = process.env.DOCUMIND_CLEANUP_SECRET;
  const backendBase = process.env.BACKEND_API_BASE_URL;
  if (!cronSecret || !cleanupSecret || !backendBase) {
    return Response.json({ detail: "Cleanup is not configured" }, { status: 503 });
  }
  if (!equalSecret(request.headers.get("authorization") ?? "", `Bearer ${cronSecret}`)) {
    return Response.json({ detail: "Unauthorized" }, { status: 401 });
  }

  let endpoint: URL;
  try {
    endpoint = new URL("/internal/cleanup/expired?limit=5", backendBase);
  } catch {
    return Response.json({ detail: "Cleanup backend URL is invalid" }, { status: 503 });
  }
  if (endpoint.protocol !== "https:") {
    return Response.json({ detail: "Cleanup backend must use HTTPS" }, { status: 503 });
  }

  try {
    const upstream = await fetch(endpoint, {
      method: "POST",
      headers: { "X-Cleanup-Secret": cleanupSecret },
      redirect: "error",
      signal: AbortSignal.timeout(240_000),
      cache: "no-store",
    });
    if (!upstream.ok) {
      console.error("Document cleanup backend returned status", upstream.status);
      return Response.json({ detail: "Document cleanup did not complete" }, { status: 502 });
    }
    const result: unknown = await upstream.json().catch(() => null);
    const deleted =
      typeof result === "object" && result !== null && "deleted" in result &&
      typeof (result as { deleted: unknown }).deleted === "number"
        ? (result as { deleted: number }).deleted
        : null;
    if (deleted === null) {
      return Response.json({ detail: "Cleanup returned an invalid response" }, { status: 502 });
    }
    return Response.json({ ok: true, deleted }, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    console.error("Document cleanup request failed", error instanceof Error ? error.name : "unknown");
    return Response.json({ detail: "Document cleanup request failed or timed out" }, { status: 502 });
  }
}
