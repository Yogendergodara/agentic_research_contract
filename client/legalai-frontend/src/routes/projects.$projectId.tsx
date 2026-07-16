import { createFileRoute, Link, notFound } from "@tanstack/react-router";
import {
  Folder, ArrowLeft, Edit2, Check, X, MessageSquare,
  FileText, StickyNote, Plus, Clock, BookOpen, ChevronRight,
} from "lucide-react";
import { useState } from "react";
import { getProject, updateProject, type Project } from "@/lib/api/projects";
import { toast } from "sonner";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/projects/$projectId")({
  loader: async ({ params }) => {
    try {
      const project = await getProject(params.projectId);
      return { project };
    } catch {
      throw notFound();
    }
  },
  head: ({ loaderData }) => ({
    meta: [{ title: `${loaderData?.project?.name ?? "Project"} — Nyaya AI` }],
  }),
  notFoundComponent: () => (
    <div className="flex flex-col items-center justify-center p-16 text-center">
      <div className="grid h-12 w-12 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
        <Folder className="h-6 w-6 text-gold" />
      </div>
      <p className="mt-4 text-sm text-muted-foreground">Project not found.</p>
      <Link to="/projects" className="mt-3 text-sm text-gold hover:underline">
        ← Back to projects
      </Link>
    </div>
  ),
  component: ProjectDetail,
});

type TabId = "overview" | "research" | "documents" | "notes";

function ProjectDetail() {
  const { project: initial } = Route.useLoaderData();
  const [project, setProject] = useState<Project>(initial);
  const [tab, setTab] = useState<TabId>("overview");
  const [editing, setEditing] = useState(false);
  const [editName, setEditName] = useState(project.name);
  const [editDesc, setEditDesc] = useState(project.description ?? "");
  const [saving, setSaving] = useState(false);

  const created = new Date(project.createdAt).toLocaleDateString("en-IN", {
    day: "numeric", month: "long", year: "numeric",
  });

  async function handleSave() {
    if (!editName.trim()) return;
    setSaving(true);
    try {
      const updated = await updateProject(project.id, {
        name: editName.trim(),
        description: editDesc.trim() || undefined,
      });
      setProject(updated);
      setEditing(false);
      toast.success("Project updated.");
    } catch {
      toast.error("Failed to save changes.");
    } finally {
      setSaving(false);
    }
  }

  function handleCancel() {
    setEditName(project.name);
    setEditDesc(project.description ?? "");
    setEditing(false);
  }

  const tabs: { id: TabId; label: string; icon: typeof Folder }[] = [
    { id: "overview",   label: "Overview",   icon: Folder        },
    { id: "research",   label: "Research",   icon: MessageSquare },
    { id: "documents",  label: "Documents",  icon: FileText      },
    { id: "notes",      label: "Notes",      icon: StickyNote    },
  ];

  return (
    <div className="mx-auto max-w-4xl px-4 py-6 sm:px-6">
      {/* Back */}
      <Link
        to="/projects"
        className="mb-5 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors"
      >
        <ArrowLeft className="h-3.5 w-3.5" /> All projects
      </Link>

      {/* Project header */}
      <div className="mb-6 flex items-start gap-4">
        <div className="grid h-12 w-12 shrink-0 place-items-center rounded-xl bg-gold/10 ring-1 ring-gold/20">
          <Folder className="h-6 w-6 text-gold" />
        </div>

        {editing ? (
          <div className="flex-1 space-y-2">
            <input
              autoFocus
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-lg font-semibold focus:border-gold focus:outline-none"
            />
            <textarea
              rows={2}
              value={editDesc}
              onChange={(e) => setEditDesc(e.target.value)}
              placeholder="Add a description…"
              className="w-full resize-none rounded-md border border-input bg-background px-3 py-1.5 text-sm focus:border-gold focus:outline-none"
            />
            <div className="flex items-center gap-2">
              <button
                onClick={() => void handleSave()}
                disabled={saving || !editName.trim()}
                className="flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
              >
                <Check className="h-3.5 w-3.5" /> {saving ? "Saving…" : "Save"}
              </button>
              <button
                onClick={handleCancel}
                className="flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-xs hover:bg-accent"
              >
                <X className="h-3.5 w-3.5" /> Cancel
              </button>
            </div>
          </div>
        ) : (
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="font-display text-2xl font-semibold text-foreground truncate">
                {project.name}
              </h1>
              <button
                onClick={() => setEditing(true)}
                className="shrink-0 rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground transition-colors"
                title="Edit project"
              >
                <Edit2 className="h-3.5 w-3.5" />
              </button>
            </div>
            {project.description ? (
              <p className="mt-1 text-sm text-muted-foreground">{project.description}</p>
            ) : (
              <button
                onClick={() => setEditing(true)}
                className="mt-1 text-sm text-muted-foreground/60 hover:text-muted-foreground italic"
              >
                Add a description…
              </button>
            )}
            <p className="mt-2 flex items-center gap-1.5 text-[11px] text-muted-foreground">
              <Clock className="h-3 w-3" /> Created {created}
            </p>
          </div>
        )}
      </div>

      {/* Tabs */}
      <div className="mb-6 flex gap-1 rounded-lg border border-border bg-muted/40 p-1 w-fit">
        {tabs.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={cn(
              "flex items-center gap-2 rounded-md px-4 py-1.5 text-sm font-medium transition-colors",
              tab === id
                ? "bg-background text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            <Icon className="h-3.5 w-3.5" />
            {label}
          </button>
        ))}
      </div>

      {/* Tab content */}
      {tab === "overview"  && <OverviewTab project={project} onNavigate={setTab} />}
      {tab === "research"  && <ResearchTab />}
      {tab === "documents" && <DocumentsTab />}
      {tab === "notes"     && <NotesTab projectId={project.id} />}
    </div>
  );
}

// ── Overview ───────────────────────────────────────────────────────────────────

function OverviewTab({ project, onNavigate }: { project: Project; onNavigate: (t: TabId) => void }) {
  const actions: {
    icon: typeof Folder; title: string; desc: string;
    label: string; href?: string; tab?: TabId; color: string;
  }[] = [
    {
      icon: MessageSquare,
      title: "Start a research session",
      desc: "Ask Nyaya AI a legal question scoped to this project.",
      label: "New research",
      href: "/research",
      color: "text-blue-500 bg-blue-500/10",
    },
    {
      icon: FileText,
      title: "Upload a document",
      desc: "Add contracts, briefs, or case files to this project.",
      label: "Go to Documents",
      tab: "documents",
      color: "text-amber-500 bg-amber-500/10",
    },
    {
      icon: StickyNote,
      title: "Add a note",
      desc: "Capture strategy, key dates, or context for this matter.",
      label: "Open Notes",
      tab: "notes",
      color: "text-emerald-500 bg-emerald-500/10",
    },
    {
      icon: BookOpen,
      title: "Browse knowledge bases",
      desc: "Connect this project to your policy and precedent libraries.",
      label: "Knowledge Bases",
      href: "/knowledge",
      color: "text-violet-500 bg-violet-500/10",
    },
  ];

  return (
    <div className="space-y-6">
      {/* Stats strip */}
      <div className="grid grid-cols-3 gap-3">
        {[
          { label: "Research sessions", value: "0" },
          { label: "Documents",         value: "0" },
          { label: "Notes",             value: "0" },
        ].map(({ label, value }) => (
          <div key={label} className="rounded-lg border border-border bg-card px-4 py-3">
            <div className="text-xl font-semibold text-foreground">{value}</div>
            <div className="text-[11px] text-muted-foreground">{label}</div>
          </div>
        ))}
      </div>

      {/* Get started */}
      <div>
        <p className="mb-3 text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
          Get started
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          {actions.map(({ icon: Icon, title, desc, label, href, tab, color }) => (
            <div
              key={title}
              className="flex items-start gap-4 rounded-xl border border-border bg-card p-4 hover:border-border/80 transition-colors"
            >
              <div className={cn("grid h-9 w-9 shrink-0 place-items-center rounded-lg", color)}>
                <Icon className="h-4 w-4" />
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-foreground">{title}</p>
                <p className="mt-0.5 text-[12px] text-muted-foreground">{desc}</p>
                {href ? (
                  <Link
                    to={href as any}
                    className="mt-2 inline-flex items-center gap-1 text-[12px] font-medium text-gold hover:underline"
                  >
                    {label} <ChevronRight className="h-3 w-3" />
                  </Link>
                ) : (
                  <button
                    onClick={() => tab && onNavigate(tab)}
                    className="mt-2 inline-flex items-center gap-1 text-[12px] font-medium text-gold hover:underline"
                  >
                    {label} <ChevronRight className="h-3 w-3" />
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// ── Research ───────────────────────────────────────────────────────────────────

function ResearchTab() {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-20 text-center">
      <div className="grid h-12 w-12 place-items-center rounded-full bg-blue-500/10 ring-1 ring-blue-500/20">
        <MessageSquare className="h-6 w-6 text-blue-500" />
      </div>
      <p className="mt-4 text-sm font-medium text-foreground">No research sessions yet</p>
      <p className="mt-1 text-[12px] text-muted-foreground max-w-xs">
        Start a research session and it will appear here once project-scoped sessions are linked.
      </p>
      <Link
        to="/research"
        className="mt-5 flex items-center gap-1.5 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90"
      >
        <Plus className="h-4 w-4" /> New research session
      </Link>
    </div>
  );
}

// ── Documents ─────────────────────────────────────────────────────────────────

function DocumentsTab() {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-20 text-center">
      <div className="grid h-12 w-12 place-items-center rounded-full bg-amber-500/10 ring-1 ring-amber-500/20">
        <FileText className="h-6 w-6 text-amber-500" />
      </div>
      <p className="mt-4 text-sm font-medium text-foreground">No documents attached</p>
      <p className="mt-1 text-[12px] text-muted-foreground max-w-xs">
        Upload contracts, briefs, and case files to keep everything organized in one place.
      </p>
      <Link
        to="/contracts"
        className="mt-5 flex items-center gap-1.5 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90"
      >
        <Plus className="h-4 w-4" /> Upload document
      </Link>
    </div>
  );
}

// ── Notes ─────────────────────────────────────────────────────────────────────

function NotesTab({ projectId }: { projectId: string }) {
  const storageKey = `project_notes_${projectId}`;
  const [notes, setNotes] = useState(() => localStorage.getItem(storageKey) ?? "");
  const [saved, setSaved] = useState(true);

  function handleChange(v: string) {
    setNotes(v);
    setSaved(false);
  }

  function handleSave() {
    localStorage.setItem(storageKey, notes);
    setSaved(true);
    toast.success("Notes saved.");
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-xs text-muted-foreground">
          Notes are saved locally in your browser.
        </p>
        <button
          onClick={handleSave}
          disabled={saved}
          className="flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:opacity-90 disabled:opacity-40"
        >
          <Check className="h-3.5 w-3.5" />
          {saved ? "Saved" : "Save notes"}
        </button>
      </div>
      <textarea
        value={notes}
        onChange={(e) => handleChange(e.target.value)}
        placeholder="Capture strategy, key dates, parties, deadlines, or anything relevant to this project…"
        rows={20}
        className="w-full resize-none rounded-xl border border-border bg-card px-4 py-3 text-sm text-foreground placeholder:text-muted-foreground/50 focus:border-gold focus:outline-none leading-relaxed"
      />
    </div>
  );
}
