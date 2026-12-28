import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";
import { LoadingState } from "./components/ui";
import { PortfolioPage } from "./pages/PortfolioPage";
import { RuntimeGate } from "./auth/RuntimeGate";
import { runtimeConfig } from "./runtime-config";

const OverviewPage = lazy(() =>
  import("./pages/OverviewPage").then((module) => ({ default: module.OverviewPage })),
);
const DocumentsPage = lazy(() =>
  import("./pages/DocumentsPage").then((module) => ({ default: module.DocumentsPage })),
);
const CollectionsPage = lazy(() =>
  import("./pages/CollectionsPage").then((module) => ({ default: module.CollectionsPage })),
);
const ChatPage = lazy(() =>
  import("./pages/ChatPage").then((module) => ({ default: module.ChatPage })),
);
const JobsPage = lazy(() =>
  import("./pages/JobsPage").then((module) => ({ default: module.JobsPage })),
);
const EvaluationsPage = lazy(() =>
  import("./pages/EvaluationsPage").then((module) => ({ default: module.EvaluationsPage })),
);
const SettingsPage = lazy(() =>
  import("./pages/SettingsPage").then((module) => ({ default: module.SettingsPage })),
);

export function App() {
  if (runtimeConfig.error) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-neutral-50 px-5">
        <section className="max-w-lg rounded-2xl border border-red-200 bg-white p-6 shadow-sm">
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-red-600">Configuration required</p>
          <h1 className="mt-3 text-xl font-semibold text-neutral-950">DocuMind could not start</h1>
          <p className="mt-3 text-sm leading-6 text-neutral-600">{runtimeConfig.error}</p>
        </section>
      </main>
    );
  }
  if (import.meta.env.PROD && !runtimeConfig.apiBaseUrl && !runtimeConfig.hosted) {
    return <PortfolioPage />;
  }

  return (
    <RuntimeGate>
      <Suspense fallback={<div className="p-8"><LoadingState label="Opening workspace" /></div>}>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<OverviewPage />} />
            <Route path="documents" element={<DocumentsPage />} />
            <Route path="collections" element={<CollectionsPage />} />
            <Route path="chat" element={<ChatPage />} />
            <Route path="chat/:conversationId" element={<ChatPage />} />
            <Route path="jobs" element={<JobsPage />} />
            {!runtimeConfig.hosted && <Route path="evaluations" element={<EvaluationsPage />} />}
            <Route path="settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </Suspense>
    </RuntimeGate>
  );
}
