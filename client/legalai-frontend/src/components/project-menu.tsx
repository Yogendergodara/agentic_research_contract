import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "@tanstack/react-router";
import { listProjects, type Project } from "@/lib/api/projects";
import {
  Check, ChevronDown, Folder, FolderPlus, Search, X, ArrowRight,
  Quote, ListChecks, FileText, BookOpen, Network, Sparkles,
} from "lucide-react";
import { cn } from "@/lib/utils";

export type ContextItem = { icon: typeof Folder; label: string; detail?: string };

type Props = {
  value: string | null;
  onChange: (projectId: string | null) => void;
  /** "compose" = small chip for composer; "header" = inline pill with "Move to" wording */
  variant?: "compose" | "header";
  /** Icon-only trigger for tight toolbars */
  compact?: boolean;
  className?: string;
  /** When true, opens a preview dialog before committing the move. */
  confirm?: boolean;
  /** Items shown in the preview dialog. Defaults to a generic thread context list. */
  contextItems?: ContextItem[];
  /** Optional short name of the thing being moved, e.g. thread title. */
  itemLabel?: string;
};

const DEFAULT_CONTEXT: ContextItem[] = [
  { icon: Quote, label: "Citations & authorities", detail: "Re-indexed into project sources" },
  { icon: ListChecks, label: "Obligations & risks", detail: "Merged into project tracker" },
  { icon: FileText, label: "Attached documents", detail: "Linked under Project · Documents" },
  { icon: BookOpen, label: "Knowledge base hits", detail: "Scoped to project KB on next reply" },
  { icon: Network, label: "Related contracts & matters", detail: "Cross-linked in Activity" },
];

export function ProjectMenu({
  value, onChange, variant = "compose", compact = false, className,
  confirm = false, contextItems, itemLabel,
}: Props) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [pending, setPending] = useState<{ next: string | null } | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const ref = useRef<HTMLDivElement>(null);
  const items = contextItems ?? DEFAULT_CONTEXT;

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);

  useEffect(() => {
    if (open && projects.length === 0) {
      listProjects().then(setProjects).catch(() => {});
    }
  }, [open]);

  const current = projects.find((p) => p.id === value) ?? null;

  const filtered = useMemo(
    () =>
      projects.filter((p) =>
        p.name.toLowerCase().includes(q.toLowerCase()),
      ),
    [projects, q],
  );

  function pick(next: string | null) {
    setOpen(false);
    if (next === value) return;
    if (confirm) setPending({ next });
    else onChange(next);
  }

  function commit() {
    if (pending) onChange(pending.next);
    setPending(null);
  }

  const label = current ? current.name : "Independent";
  const triggerClass = compact
    ? cn(
        "grid h-7 w-7 place-items-center rounded-md text-muted-foreground transition hover:bg-accent hover:text-foreground",
        current && "text-gold",
      )
    : variant === "header"
      ? "flex items-center gap-1 rounded-md px-2 py-1 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground"
      : "flex items-center gap-1.5 rounded-md border border-border bg-background px-2 py-1 text-xs text-foreground hover:border-gold/50";

  const nextProject = pending?.next ? (projects.find((p) => p.id === pending.next) ?? null) : null;

  return (
    <>
      <div ref={ref} className={cn("relative", className)}>
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className={triggerClass}
          title={compact ? (current ? `Project: ${label}` : "Move to project") : undefined}
          aria-label={compact ? (current ? `Project: ${label}` : "Move to project") : undefined}
        >
          <Folder className={cn(compact ? "h-3.5 w-3.5" : "h-3 w-3", current ? "text-gold" : "text-muted-foreground")} />
          {!compact && (
            <>
              <span className="max-w-[100px] truncate">
                {variant === "header" && current ? label : label}
              </span>
              <ChevronDown className="h-3 w-3 opacity-60" />
            </>
          )}
        </button>

        {open && (
          <div className="absolute bottom-full left-0 z-30 mb-2 w-72 overflow-hidden rounded-lg border border-border bg-card shadow-elegant">
            <div className="flex items-center gap-2 border-b border-border px-2.5 py-1.5">
              <Search className="h-3 w-3 text-muted-foreground" />
              <input
                autoFocus
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Search projects…"
                className="flex-1 bg-transparent text-[12px] focus:outline-none"
              />
            </div>
            <button
              type="button"
              onClick={() => pick(null)}
              className={cn(
                "flex w-full items-center justify-between px-3 py-2 text-left text-[12px] hover:bg-accent/60",
                value === null && "bg-accent/50",
              )}
            >
              <span className="flex items-center gap-2">
                <Folder className="h-3.5 w-3.5 text-muted-foreground" />
                <span>Independent chat</span>
              </span>
              {value === null && <Check className="h-3.5 w-3.5 text-gold" />}
            </button>
            <div className="max-h-60 overflow-y-auto border-t border-border">
              {filtered.length === 0 ? (
                <div className="px-3 py-3 text-[11px] text-muted-foreground">No projects match.</div>
              ) : (
                filtered.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => pick(p.id)}
                    className={cn(
                      "flex w-full items-center justify-between gap-2 px-3 py-2 text-left hover:bg-accent/60",
                      value === p.id && "bg-accent/50",
                    )}
                  >
                    <span className="min-w-0">
                      <span className="block truncate text-[12px] font-medium">{p.name}</span>
                      {p.description && (
                        <span className="block truncate text-[10px] text-muted-foreground">{p.description}</span>
                      )}
                    </span>
                    {value === p.id && <Check className="h-3.5 w-3.5 shrink-0 text-gold" />}
                  </button>
                ))
              )}
            </div>
            <Link
              to="/projects"
              onClick={() => setOpen(false)}
              className="flex items-center gap-2 border-t border-border px-3 py-2 text-[12px] text-gold hover:bg-accent/60"
            >
              <FolderPlus className="h-3.5 w-3.5" /> Create new project
            </Link>
          </div>
        )}
      </div>

      {pending && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-background/70 p-4 backdrop-blur-sm" onClick={() => setPending(null)}>
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg overflow-hidden rounded-xl border border-border bg-card shadow-elegant"
          >
            <div className="flex items-start justify-between border-b border-border px-5 py-4">
              <div>
                <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-gold">
                  <Sparkles className="h-3 w-3" /> Confirm move
                </div>
                <h3 className="mt-1 font-display text-lg">Re-link thread context</h3>
                {itemLabel && (
                  <p className="mt-0.5 truncate text-[12px] text-muted-foreground">“{itemLabel}”</p>
                )}
              </div>
              <button onClick={() => setPending(null)} aria-label="Close" className="rounded-md p-1 text-muted-foreground hover:bg-accent">
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="px-5 py-4">
              <div className="flex items-center gap-2 rounded-md border border-border bg-background px-3 py-2 text-[12px]">
                <Pill name={current?.name ?? "Independent"} muted={!current} />
                <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" />
                <Pill name={nextProject?.name ?? "Independent"} muted={!nextProject} highlight />
              </div>

              <p className="mt-4 text-[11px] uppercase tracking-[0.18em] text-muted-foreground">
                {nextProject ? "What will be re-linked" : "What will be detached"}
              </p>
              <ul className="mt-2 divide-y divide-border rounded-md border border-border bg-background">
                {items.map((it, i) => {
                  const Icon = it.icon;
                  return (
                    <li key={i} className="flex items-start gap-3 px-3 py-2.5">
                      <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gold" />
                      <div className="min-w-0">
                        <p className="text-[12.5px] font-medium">{it.label}</p>
                        {it.detail && <p className="text-[11px] text-muted-foreground">{it.detail}</p>}
                      </div>
                    </li>
                  );
                })}
              </ul>

              <p className="mt-3 text-[11px] text-muted-foreground">
                Existing messages stay intact. Future replies will use {nextProject ? "this project's" : "no project"} memory and KB scope. You can move it again at any time.
              </p>
            </div>

            <div className="flex items-center justify-end gap-2 border-t border-border bg-background/40 px-5 py-3">
              <button onClick={() => setPending(null)} className="rounded-md border border-border bg-card px-3 py-1.5 text-xs hover:bg-accent">
                Cancel
              </button>
              <button onClick={commit} className="rounded-md bg-primary px-3 py-1.5 text-xs text-primary-foreground hover:opacity-90">
                Confirm & re-link
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

function Pill({ name, muted, highlight }: { name: string; muted?: boolean; highlight?: boolean }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[12px]",
        highlight ? "border-gold/50 bg-gold/10 text-foreground" : "border-border bg-card",
        muted && !highlight && "text-muted-foreground",
      )}
    >
      <Folder className={cn("h-3 w-3", highlight ? "text-gold" : muted ? "text-muted-foreground" : "text-foreground/70")} />
      {name}
    </span>
  );
}
