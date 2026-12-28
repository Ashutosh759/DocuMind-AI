import { useEffect, useState, type ReactNode } from "react";
import { Button, LoadingState } from "../components/ui";
import { HostedAuthenticationError, getSupabaseClient, initializeAnonymousSession } from "./supabase";
import { runtimeConfig } from "../runtime-config";

type GateState =
  | { kind: "checking" }
  | { kind: "challenge" }
  | { kind: "ready" }
  | { kind: "error"; message: string; newWorkspaceNeeded: boolean };

export function RuntimeGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<GateState>({ kind: "checking" });

  useEffect(() => {
    if (!runtimeConfig.hosted) {
      setState({ kind: "ready" });
      return;
    }

    let active = true;
    let unsubscribe: () => void = () => undefined;
    void getSupabaseClient().then((supabase) => {
      if (!active) return;
      const { data } = supabase.auth.onAuthStateChange((event, session) => {
        if (session?.access_token) {
          setState({ kind: "ready" });
        } else if (event === "SIGNED_OUT") {
          setState({
            kind: "error",
            message: "This anonymous session ended. Reconnect to create a new workspace.",
            newWorkspaceNeeded: true,
          });
        }
      });
      unsubscribe = () => data.subscription.unsubscribe();
    }).catch(() => undefined);
    void initializeAnonymousSession(() => setState({ kind: "challenge" })).then(
      () => setState({ kind: "ready" }),
      (reason: unknown) => {
        setState({
          kind: "error",
          message: reason instanceof Error ? reason.message : "Anonymous sign-in failed.",
          newWorkspaceNeeded:
            reason instanceof HostedAuthenticationError && reason.newWorkspaceNeeded,
        });
      },
    );
    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  async function reconnect() {
    setState({ kind: "checking" });
    try {
      await (await getSupabaseClient()).auth.signOut({ scope: "local" });
      await initializeAnonymousSession(() => setState({ kind: "challenge" }));
      setState({ kind: "ready" });
    } catch (reason) {
      setState({
        kind: "error",
        message: reason instanceof Error ? reason.message : "Anonymous sign-in failed.",
        newWorkspaceNeeded:
          reason instanceof HostedAuthenticationError && reason.newWorkspaceNeeded,
      });
    }
  }

  if (!runtimeConfig.hosted || state.kind === "ready") return children;

  return (
    <main className="flex min-h-screen items-center justify-center bg-neutral-50 px-5 py-10">
      <section className="w-full max-w-md rounded-2xl border border-neutral-200 bg-white p-6 shadow-sm">
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-neutral-400">DocuMind public demo</p>
        <h1 className="mt-3 text-xl font-semibold tracking-tight text-neutral-950">
          {state.kind === "error" ? "Workspace unavailable" : "Preparing your workspace"}
        </h1>
        {state.kind === "checking" && (
          <div className="mt-4"><LoadingState label="Restoring your anonymous browser session" /></div>
        )}
        {state.kind === "challenge" && (
          <>
            <p className="mt-3 text-sm leading-6 text-neutral-600">
              Complete the security check to create your private anonymous workspace.
            </p>
            <p className="mt-4 text-xs text-neutral-500">Cloudflare Turnstile protects anonymous sign-in.</p>
          </>
        )}
        {state.kind === "error" && (
          <>
            <p className="mt-3 text-sm leading-6 text-neutral-600">{state.message}</p>
            {state.newWorkspaceNeeded && (
              <p className="mt-2 text-xs leading-5 text-neutral-500">
                A new session has a new workspace. Data from the previous browser session may no longer be available.
              </p>
            )}
            <Button className="mt-5" onClick={() => void reconnect()}>Reconnect</Button>
          </>
        )}
      </section>
    </main>
  );
}
