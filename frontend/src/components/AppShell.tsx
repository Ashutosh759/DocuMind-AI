import {
  Activity,
  BookOpenCheck,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  Command,
  FileStack,
  FolderOpen,
  Layers3,
  Menu,
  MessageSquareText,
  Plus,
  Settings2,
  X,
  Zap,
} from "lucide-react";
import { useEffect, useReducer, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import type { PublicUsageLimits } from "../api/types";
import { runtimeConfig } from "../runtime-config";
import { Button, IconButton } from "./ui";

const links = [
  { to: "/", label: "Overview", icon: Layers3, end: true },
  { to: "/documents", label: "Documents", icon: FileStack },
  { to: "/collections", label: "Collections", icon: FolderOpen },
  { to: "/chat", label: "Chat", icon: MessageSquareText },
  { to: "/jobs", label: "Processing jobs", icon: Activity },
  { to: "/evaluations", label: "Evaluations", icon: BookOpenCheck },
  { to: "/settings", label: "Usage & settings", icon: Settings2 },
];

export function AppShell() {
  const [collapsed, setCollapsed] = useState(
    () => localStorage.getItem("documind-sidebar-collapsed") === "true",
  );
  const [mobileOpen, setMobileOpen] = useState(false);
  const [connection, setConnection] = useState<"checking" | "ready" | "offline">(
    "checking",
  );
  const [error, setError] = useState("");
  const [limitsRevision, refreshLimits] = useReducer((revision: number) => revision + 1, 0);
  const [limits, setLimits] = useState<PublicUsageLimits>();
  const [limitsUnavailable, setLimitsUnavailable] = useState(false);
  const [creating, setCreating] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    let active = true;
    const check = () => {
      void api.health().then(
        () => active && setConnection("ready"),
        () => active && setConnection("offline"),
      );
    };
    check();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!runtimeConfig.hosted) return;
    let active = true;
    void api.usageLimits().then(
      (value) => {
        if (!active) return;
        setLimits(value);
        setLimitsUnavailable(false);
      },
      () => {
        if (!active) return;
        setLimits(undefined);
        setLimitsUnavailable(true);
      },
    );
    return () => {
      active = false;
    };
  }, [limitsRevision]);

  function toggleCollapsed() {
    setCollapsed((value) => {
      localStorage.setItem("documind-sidebar-collapsed", String(!value));
      return !value;
    });
  }

  async function startChat() {
    setCreating(true);
    setError("");
    try {
      const conversation = await api.createConversation();
      navigate(`/chat/${conversation.id}`);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setCreating(false);
    }
  }

  const sidebar = (
    <aside
      className={`flex h-full flex-col border-r border-neutral-200 bg-white transition-[width] duration-200 ${
        collapsed ? "w-[76px]" : "w-[252px]"
      }`}
    >
      <div className={`flex h-[72px] items-center ${collapsed ? "justify-center" : "justify-between px-5"}`}>
        <NavLink to="/" className="flex items-center gap-3" aria-label="DocuMind overview">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-neutral-950 text-white">
            <Command size={18} strokeWidth={2.2} />
          </span>
          {!collapsed && (
            <span className="text-[15px] font-semibold tracking-tight text-neutral-950">
              DocuMind<span className="text-neutral-400">.</span>
            </span>
          )}
        </NavLink>
        <div className="hidden lg:block">
          <IconButton
            label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={toggleCollapsed}
            className={collapsed ? "hidden" : ""}
          >
            <ChevronLeft size={17} />
          </IconButton>
        </div>
      </div>

      <div className={`px-3 ${collapsed ? "px-2" : ""}`}>
        <Button
          variant="secondary"
          className={`w-full ${collapsed ? "px-0" : "justify-start"}`}
          onClick={startChat}
          disabled={creating}
          title={collapsed ? "New chat" : undefined}
        >
          <Plus size={17} />
          {!collapsed && <span>{creating ? "Starting…" : "New chat"}</span>}
        </Button>
      </div>

      <nav className="mt-7 flex-1 space-y-1 px-3" aria-label="Main navigation">
        {!collapsed && (
          <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.16em] text-neutral-400">
            Workspace
          </p>
        )}
        {links.filter((item) => !runtimeConfig.hosted || item.to !== "/evaluations").map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            title={collapsed ? label : undefined}
            className={({ isActive }) =>
              `flex min-h-10 items-center gap-3 rounded-xl px-3 text-sm transition-colors ${
                isActive
                  ? "bg-neutral-100 font-semibold text-neutral-950"
                  : "text-neutral-500 hover:bg-neutral-50 hover:text-neutral-900"
              } ${collapsed ? "justify-center px-0" : ""}`
            }
          >
            <Icon size={17} strokeWidth={1.8} />
            {!collapsed && <span>{label}</span>}
          </NavLink>
        ))}
      </nav>

      <div className={`border-t border-neutral-100 p-3 ${collapsed ? "px-2" : ""}`}>
        <div
          className={`mb-3 flex items-center gap-2 rounded-xl bg-neutral-50 px-3 py-2.5 text-xs ${
            collapsed ? "justify-center px-0" : ""
          }`}
          title={collapsed ? `Backend ${connection}` : undefined}
        >
          <span
            className={`h-2 w-2 rounded-full ${
              connection === "ready"
                ? "bg-emerald-500"
                : connection === "offline"
                  ? "bg-red-500"
                  : "animate-pulse bg-neutral-400"
            }`}
          />
          {!collapsed && (
            <span className="text-neutral-500">
              Backend{" "}
              <span className="font-medium text-neutral-800">
                {connection === "ready" ? "connected" : connection === "offline" ? "offline" : "checking"}
              </span>
            </span>
          )}
        </div>
        {!collapsed ? (
          <div className="flex items-center gap-2 px-2 py-1 text-[11px] text-neutral-400">
            <CircleHelp size={14} />
          {runtimeConfig.hosted ? "Anonymous workspace · private" : "Local workspace · private"}
          </div>
        ) : (
          <div className="flex justify-center">
            <IconButton label="Expand sidebar" onClick={toggleCollapsed}>
              <ChevronRight size={17} />
            </IconButton>
          </div>
        )}
      </div>
    </aside>
  );

  return (
    <div className="min-h-screen bg-[#fafafa] text-neutral-900">
      <div className="fixed inset-y-0 left-0 z-30 hidden lg:block">{sidebar}</div>
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="w-[min(84vw,300px)]">{sidebar}</div>
          <button
            type="button"
            aria-label="Close navigation"
            className="flex-1 bg-neutral-950/30"
            onClick={() => setMobileOpen(false)}
          />
        </div>
      )}
      <div className={`min-h-screen transition-[padding] ${collapsed ? "lg:pl-[76px]" : "lg:pl-[252px]"}`}>
        <header className="sticky top-0 z-20 flex h-[68px] items-center justify-between border-b border-neutral-200/80 bg-white/90 px-4 backdrop-blur-md sm:px-7">
          <div className="flex items-center gap-3">
            <IconButton
              label="Open navigation"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden"
            >
              <Menu size={20} />
            </IconButton>
            <div className="hidden items-center gap-2 text-xs text-neutral-400 sm:flex">
              <Zap size={14} />
              Document intelligence
            </div>
            <span className="text-xs text-neutral-400 sm:hidden">{runtimeConfig.hosted ? "Private workspace" : "Local workspace"}</span>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden rounded-full border border-neutral-200 px-3 py-1.5 text-xs text-neutral-500 sm:inline-flex">
              {runtimeConfig.hosted ? "Anonymous workspace" : "Single-user workspace"}
            </span>
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-neutral-950 text-xs font-semibold text-white">
              D
            </span>
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1500px] px-4 py-6 sm:px-7 sm:py-9 lg:px-10">
          {runtimeConfig.hosted && (
            <section aria-label="Public demo information and limits" className="mb-6 rounded-2xl border border-neutral-200 bg-white px-4 py-4 shadow-sm sm:px-5">
              <div className="flex items-start gap-3">
                <CircleHelp size={17} className="mt-0.5 shrink-0 text-neutral-500" />
                <div className="min-w-0">
                  <h1 className="text-sm font-semibold text-neutral-950">Public portfolio demo · free infrastructure</h1>
                  <p className="mt-1 text-xs leading-5 text-neutral-600">
                    Upload only non-sensitive documents. Files are processed by external hosted AI services. Documents become inaccessible after 72 hours and are physically deleted by best-effort scheduled cleanup; deletion is not guaranteed exactly at expiry. Your anonymous workspace is tied to this browser session, so clearing browser data or changing devices may lose access. Cold starts and temporary free-usage restrictions can occur.
                  </p>
                  <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-neutral-500">
                    <span>{limits?.active_documents ?? "—"}/{limits?.max_active_documents ?? 3} active documents</span>
                    <span>Up to {limits?.max_upload_size_mb ?? 5} MB per file</span>
                    <span>Up to {limits?.max_pdf_pages ?? 30} PDF pages</span>
                    <span>{limits ? Math.max(0, limits.max_questions_per_day - limits.questions_used_today) : "—"}/{limits?.max_questions_per_day ?? 5} questions left today</span>
                  </div>
                  {limitsUnavailable && <p className="mt-2 text-xs text-neutral-500">Current usage could not be loaded. The backend still enforces the limits.</p>}
                </div>
              </div>
            </section>
          )}
          {error && (
            <div className="mb-5 flex items-center justify-between rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
              {error}
              <IconButton label="Dismiss" onClick={() => setError("")}>
                <X size={15} />
              </IconButton>
            </div>
          )}
          <Outlet context={refreshLimits} />
        </main>
      </div>
    </div>
  );
}
