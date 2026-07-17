import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "@tanstack/react-router";
import {
  Search,
  Scale,
  FileSignature,
  FileText,
  GitCompare,
  Shield,
  BookOpen,
  Briefcase,
  Bot,
  Sparkles,
  Activity,
  Workflow,
  MessageSquare,
  ArrowRight,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { listSessions, type SessionSummary } from "@/lib/api/sessions";

type Action = {
  id: string;
  label: string;
  hint?: string;
  group: "Chats" | "Research" | "Draft" | "Review" | "Matters" | "Tools";
  icon: typeof Search;
  run: (nav: ReturnType<typeof useNavigate>) => void;
};

const ACTIONS: Action[] = [
  // Research
  { id: "judg", label: "Search cases & judgments", hint: "Supreme Court · High Courts · Tribunals", group: "Research", icon: Scale, run: (n) => n({ to: "/research", search: { q: "Find recent Supreme Court judgments on the right to privacy" } as never }) },
  { id: "stat", label: "Search statutes & sections", hint: "DPDP · IT Act · Companies Act", group: "Research", icon: BookOpen, run: (n) => n({ to: "/research", search: { q: "Pull DPDP Act Section 16 and related rules" } as never }) },
  { id: "dpdp", label: "Analyze DPDP compliance", hint: "Map obligations", group: "Research", icon: Shield, run: (n) => n({ to: "/research", search: { q: "Analyze our processing activities for DPDP Act compliance" } as never }) },
  { id: "kb", label: "Search knowledge base", group: "Research", icon: BookOpen, run: (n) => n({ to: "/knowledge" }) },
  // Draft
  { id: "draft-nda", label: "Draft NDA", hint: "Mutual · India seat", group: "Draft", icon: FileSignature, run: (n) => n({ to: "/research", search: { q: "Draft a mutual NDA for a healthcare SaaS company" } as never }) },
  { id: "tpl", label: "Browse templates", group: "Draft", icon: FileSignature, run: (n) => n({ to: "/templates" }) },
  // Review
  { id: "review", label: "Review contract", hint: "Risk score + redlines", group: "Review", icon: FileText, run: (n) => n({ to: "/research", search: { q: "Review this agreement and surface indemnity and termination risks" } as never }) },
  { id: "compare", label: "Compare contracts", group: "Review", icon: GitCompare, run: (n) => n({ to: "/research", search: { q: "Compare two contracts and highlight clause-level differences" } as never }) },
  { id: "dd", label: "Run due diligence", hint: "Data-room red flags", group: "Review", icon: FileText, run: (n) => n({ to: "/research", search: { q: "Run a data-room diligence and produce a red-flag report" } as never }) },
  // Matters & Contracts
  { id: "matter", label: "Open matters", group: "Matters", icon: Briefcase, run: (n) => n({ to: "/matters" }) },
  { id: "contracts", label: "Open contracts", group: "Matters", icon: FileText, run: (n) => n({ to: "/contracts" }) },
  { id: "history", label: "Open research history", group: "Matters", icon: Search, run: (n) => n({ to: "/history" }) },
  // Tools
  { id: "agent", label: "Launch AI Agent", group: "Tools", icon: Bot, run: (n) => n({ to: "/agents" }) },
  { id: "reg", label: "Regulatory Watch", group: "Tools", icon: Activity, run: (n) => n({ to: "/regulatory" }) },
  { id: "wf", label: "Workflow Builder", group: "Tools", icon: Workflow, run: (n) => n({ to: "/workflows" }) },
  { id: "deep", label: "Deep Research mode", group: "Tools", icon: Sparkles, run: (n) => n({ to: "/research", search: { q: "Run a deep research brief on cross-border data transfer obligations", deep: 1 } as never }) },
];

function formatChatDate(iso: string | null): string | undefined {
  if (!iso) return undefined;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return undefined;
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const navigate = useNavigate();

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((o) => !o);
        setQ("");
        setActive(0);
      }
      if (e.key === "Escape") setOpen(false);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Refresh the searchable chat list each time the palette opens.
  useEffect(() => {
    if (!open) return;
    void listSessions(0, 100).then(setSessions);
  }, [open]);

  const chatActions = useMemo<Action[]>(
    () =>
      sessions.map((s) => ({
        id: `chat:${s.id}`,
        label: s.title,
        hint: formatChatDate(s.createdAt),
        group: "Chats",
        icon: MessageSquare,
        run: (n) => n({ to: "/research", search: { sessionId: s.id } as never }),
      })),
    [sessions],
  );

  const filtered = useMemo(() => {
    const s = q.trim().toLowerCase();
    // No query: quick actions plus a few recent chats for discoverability.
    if (!s) return [...chatActions.slice(0, 5), ...ACTIONS];
    const match = (a: Action) =>
      a.label.toLowerCase().includes(s) ||
      a.group.toLowerCase().includes(s) ||
      (a.hint ?? "").toLowerCase().includes(s);
    return [...chatActions.filter(match), ...ACTIONS.filter(match)];
  }, [q, chatActions]);

  const grouped = useMemo(() => {
    const map = new Map<string, Action[]>();
    for (const a of filtered) {
      if (!map.has(a.group)) map.set(a.group, []);
      map.get(a.group)!.push(a);
    }
    return Array.from(map.entries());
  }, [filtered]);

  function move(delta: number) {
    setActive((i) => {
      const next = i + delta;
      if (next < 0) return filtered.length - 1;
      if (next >= filtered.length) return 0;
      return next;
    });
  }

  function execute(a?: Action) {
    const action = a ?? filtered[active];
    if (!action) return;
    setOpen(false);
    action.run(navigate);
  }

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-[100] flex items-start justify-center bg-black/40 px-4 pt-[14vh] backdrop-blur-sm" onClick={() => setOpen(false)}>
      <div
        className="w-full max-w-xl overflow-hidden rounded-xl border border-border bg-card shadow-2xl ring-1 ring-gold/10"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3 border-b border-border px-4">
          <Search className="h-4 w-4 text-muted-foreground" />
          <input
            autoFocus
            value={q}
            onChange={(e) => { setQ(e.target.value); setActive(0); }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); move(1); }
              else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
              else if (e.key === "Enter") { e.preventDefault(); execute(); }
            }}
            placeholder="Search chats or type a command… (research, draft, review)"
            className="flex-1 bg-transparent py-3.5 text-[14px] text-foreground placeholder:text-muted-foreground/70 focus:outline-none"
          />
          <kbd className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">ESC</kbd>
        </div>

        <div className="max-h-[52vh] overflow-y-auto py-1.5">
          {grouped.length === 0 && (
            <div className="px-4 py-10 text-center text-sm text-muted-foreground">No commands match "{q}"</div>
          )}
          {grouped.map(([group, items]) => (
            <div key={group} className="px-1.5 py-1">
              <div className="px-3 pt-2 pb-1 text-[10px] font-semibold uppercase tracking-[0.18em] text-muted-foreground">{group}</div>
              {items.map((a) => {
                const idx = filtered.indexOf(a);
                const isActive = idx === active;
                const Icon = a.icon;
                return (
                  <button
                    key={a.id}
                    onMouseEnter={() => setActive(idx)}
                    onClick={() => execute(a)}
                    className={cn(
                      "group flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-sm",
                      isActive ? "bg-accent text-accent-foreground" : "text-foreground/85 hover:bg-accent/50",
                    )}
                  >
                    <Icon className={cn("h-4 w-4", isActive ? "text-gold" : "text-muted-foreground")} />
                    <span className="flex-1">
                      {a.label}
                      {a.hint && <span className="ml-2 text-[11px] text-muted-foreground">· {a.hint}</span>}
                    </span>
                    <ArrowRight className={cn("h-3.5 w-3.5 transition", isActive ? "text-gold opacity-100" : "opacity-0")} />
                  </button>
                );
              })}
            </div>
          ))}
        </div>

        <div className="flex items-center justify-between border-t border-border bg-muted/40 px-4 py-2 text-[10px] uppercase tracking-[0.18em] text-muted-foreground">
          <span>Nyaya AI · Command Palette</span>
          <span className="flex items-center gap-2">
            <kbd className="rounded border border-border bg-card px-1 py-0.5 font-mono">↑↓</kbd> navigate
            <kbd className="rounded border border-border bg-card px-1 py-0.5 font-mono">↵</kbd> open
          </span>
        </div>
      </div>
    </div>
  );
}
