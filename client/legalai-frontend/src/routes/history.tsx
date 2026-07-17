import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { Clock, Search, MessageSquare, Trash2, FileDown, Loader2, Pin, Archive, ArchiveRestore } from "lucide-react";
import { listSessions, deleteSession, clearAllSessions, exportSession, setSessionArchived, type SessionSummary } from "@/lib/api/sessions";
import { useAuth } from "@/lib/auth";

export const Route = createFileRoute("/history")({
  head: () => ({ meta: [{ title: "History — Nyaya AI" }] }),
  component: History,
});

function History() {
  const [query, setQuery] = useState("");
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [exportingId, setExportingId] = useState<string | null>(null);
  const [clearingAll, setClearingAll] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [showArchived, setShowArchived] = useState(false);
  const [archivingId, setArchivingId] = useState<string | null>(null);
  const confirmTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const { isAuthenticated } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    if (!isAuthenticated) {
      setLoading(false);
      return;
    }
    setLoading(true);
    listSessions(0, 100, showArchived).then((data) => {
      setSessions(data);
      setLoading(false);
    });
  }, [isAuthenticated, showArchived]);

  const filtered = sessions.filter((s) =>
    s.title.toLowerCase().includes(query.toLowerCase()) ||
    s.mode.toLowerCase().includes(query.toLowerCase()),
  );

  function openSession(s: SessionSummary) {
    navigate({ to: "/research", search: { sessionId: s.id } });
  }

  async function handleDelete(e: React.MouseEvent, id: string) {
    e.stopPropagation();
    setDeletingId(id);
    await deleteSession(id);
    setSessions((prev) => prev.filter((s) => s.id !== id));
    setDeletingId(null);
  }

  async function handleExport(e: React.MouseEvent, session: SessionSummary) {
    e.stopPropagation();
    if (exportingId) return;
    setExportingId(session.id);
    try {
      await exportSession(session.id, session.title);
    } finally {
      setExportingId(null);
    }
  }

  async function handleArchiveToggle(e: React.MouseEvent, session: SessionSummary) {
    e.stopPropagation();
    if (archivingId) return;
    setArchivingId(session.id);
    const ok = await setSessionArchived(session.id, !session.archived);
    if (ok) setSessions((prev) => prev.filter((s) => s.id !== session.id));
    setArchivingId(null);
  }

  async function handleClearAll() {
    if (!confirmClear) {
      setConfirmClear(true);
      confirmTimer.current = setTimeout(() => setConfirmClear(false), 3000);
      return;
    }
    if (confirmTimer.current) clearTimeout(confirmTimer.current);
    setConfirmClear(false);
    setClearingAll(true);
    await clearAllSessions();
    setSessions([]);
    setClearingAll(false);
  }

  function formatDate(iso: string | null) {
    if (!iso) return "";
    const d = new Date(iso);
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  }

  const clearAction = sessions.length > 0 && !showArchived ? (
    <button
      onClick={handleClearAll}
      disabled={clearingAll}
      className={`flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs transition disabled:opacity-50 ${
        confirmClear
          ? "border-destructive/60 bg-destructive/10 text-destructive hover:bg-destructive/20"
          : "border-border text-muted-foreground hover:border-destructive/50 hover:text-destructive"
      }`}
    >
      <Trash2 className="h-3.5 w-3.5" />
      {clearingAll ? "Clearing…" : confirmClear ? "Confirm clear all?" : "Clear history"}
    </button>
  ) : undefined;

  return (
    <PageFrame title="History" subtitle="All your research threads, contracts in review, and drafts." action={clearAction}>
      <div className="mb-5 flex items-center gap-2">
        <div className="flex flex-1 items-center gap-2 rounded-md border border-border bg-card px-3 py-2">
          <Search className="h-4 w-4 text-muted-foreground" />
          <input
            className="flex-1 bg-transparent text-sm focus:outline-none"
            placeholder="Filter by title, tag, or counterparty…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <button
          onClick={() => setShowArchived((v) => !v)}
          className={`flex shrink-0 items-center gap-1.5 rounded-md border px-3 py-2 text-xs transition ${
            showArchived
              ? "border-gold/50 bg-gold/10 text-gold"
              : "border-border text-muted-foreground hover:text-foreground"
          }`}
          title={showArchived ? "Back to active chats" : "Show archived chats"}
        >
          <Archive className="h-3.5 w-3.5" />
          Archived
        </button>
      </div>

      {loading ? (
        <div className="flex flex-col gap-2">
          {[...Array(5)].map((_, i) => (
            <div key={i} className="h-12 animate-pulse rounded-lg bg-muted" />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-20 text-center">
          <div className="grid h-12 w-12 place-items-center rounded-full bg-muted ring-1 ring-border">
            <MessageSquare className="h-6 w-6 text-muted-foreground" />
          </div>
          <p className="mt-4 font-display text-lg text-foreground">
            {sessions.length === 0 ? (showArchived ? "No archived chats" : "No history yet") : "No results"}
          </p>
          <p className="mt-1 text-sm text-muted-foreground">
            {sessions.length === 0
              ? (showArchived
                  ? "Chats you archive will appear here."
                  : "Start a research thread and it will appear here.")
              : "Try a different search term."}
          </p>
        </div>
      ) : (
        <div className="flex flex-col divide-y divide-border overflow-hidden rounded-lg border border-border bg-card">
          {filtered.map((s) => (
            <div
              key={s.id}
              className="group flex items-center gap-3 px-4 py-3 transition hover:bg-accent/40"
            >
              <button
                onClick={() => openSession(s)}
                className="flex min-w-0 flex-1 items-center gap-3 text-left"
              >
                <Clock className="h-4 w-4 shrink-0 text-muted-foreground/60 group-hover:text-gold/70" />
                <span className="min-w-0 flex-1 truncate text-[13.5px] text-foreground/85 group-hover:text-foreground">
                  {s.title}
                </span>
                {s.pinned && <Pin className="h-3 w-3 shrink-0 fill-gold/80 text-gold" />}
              </button>
              {s.createdAt && (
                <span className="hidden text-[11px] text-muted-foreground sm:block">
                  {formatDate(s.createdAt)}
                </span>
              )}
              <span className="rounded-sm border border-border px-1.5 py-px text-[9px] uppercase tracking-wider text-muted-foreground">
                {s.mode}
              </span>
              <button
                onClick={(e) => handleArchiveToggle(e, s)}
                disabled={archivingId === s.id}
                className="ml-1 hidden h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground/50 opacity-0 transition hover:bg-accent hover:text-foreground disabled:opacity-30 group-hover:opacity-100 sm:flex"
                title={s.archived ? "Restore chat" : "Archive chat"}
              >
                {archivingId === s.id ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : s.archived ? (
                  <ArchiveRestore className="h-3.5 w-3.5" />
                ) : (
                  <Archive className="h-3.5 w-3.5" />
                )}
              </button>
              <button
                onClick={(e) => handleExport(e, s)}
                disabled={exportingId === s.id}
                className="ml-1 hidden h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground/50 opacity-0 transition hover:bg-accent hover:text-foreground disabled:opacity-30 group-hover:opacity-100 sm:flex"
                title="Download chat without opening"
              >
                {exportingId === s.id ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FileDown className="h-3.5 w-3.5" />
                )}
              </button>
              <button
                onClick={(e) => handleDelete(e, s.id)}
                disabled={deletingId === s.id}
                className="ml-1 hidden h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground/50 opacity-0 transition hover:bg-destructive/10 hover:text-destructive disabled:opacity-30 group-hover:opacity-100 sm:flex"
                title="Delete session"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}
    </PageFrame>
  );
}

export function PageFrame({
  title,
  subtitle,
  children,
  action,
}: {
  title: string;
  subtitle?: string;
  children: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <div className="min-h-screen px-8 py-8">
      <div className="mx-auto max-w-5xl">
        <div className="mb-7 flex items-end justify-between gap-4">
          <div>
            <div className="text-[10px] uppercase tracking-[0.28em] text-gold">Workspace</div>
            <h1 className="mt-1 font-display text-3xl text-foreground">{title}</h1>
            {subtitle && <p className="mt-1 text-sm text-muted-foreground">{subtitle}</p>}
          </div>
          {action}
        </div>
        <div className="gold-rule mb-7" />
        {children}
      </div>
    </div>
  );
}
