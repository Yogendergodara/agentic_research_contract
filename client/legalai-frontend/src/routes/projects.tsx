import { createFileRoute, Link, Outlet, useRouterState } from "@tanstack/react-router";
import { Folder, Plus, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { PageFrame } from "./history";
import { useRole, can, LockedFeature } from "@/lib/rbac";
import { listProjects, createProject, deleteProject, type Project } from "@/lib/api/projects";
import { DeleteConfirmDialog } from "@/components/delete-confirm-dialog";

export const Route = createFileRoute("/projects")({
  head: () => ({ meta: [{ title: "Projects — Nyaya AI" }] }),
  component: ProjectsLayout,
});

function ProjectsLayout() {
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const { role } = useRole();

  if (!can(role, "projects"))
    return (
      <LockedFeature
        feature="projects"
        title="Projects"
        description="Group research threads, documents, contracts and matters into long-lived legal projects with shared context and memory."
      />
    );

  if (pathname !== "/projects") return <Outlet />;

  return <ProjectsPage />;
}

function ProjectsPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [showModal, setShowModal] = useState(false);

  useEffect(() => {
    listProjects()
      .then(setProjects)
      .finally(() => setLoading(false));
  }, []);

  function onCreated(p: Project) {
    setProjects((prev) => [p, ...prev]);
    setShowModal(false);
  }

  function onDeleted(id: string) {
    setProjects((prev) => prev.filter((p) => p.id !== id));
  }

  return (
    <>
      <PageFrame
        title="Projects"
        subtitle="Long-lived containers for research, contracts, matters and AI memory — one per engagement, matter, or compliance program."
        action={
          <button
            onClick={() => setShowModal(true)}
            className="flex items-center gap-1.5 rounded-md bg-primary px-3.5 py-2 text-sm text-primary-foreground hover:opacity-90"
          >
            <Plus className="h-4 w-4" /> New project
          </button>
        }
      >
        {loading ? (
          <div className="flex items-center justify-center py-20 text-sm text-muted-foreground">
            Loading…
          </div>
        ) : projects.length === 0 ? (
          <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-20 text-center">
            <div className="grid h-12 w-12 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
              <Folder className="h-6 w-6 text-gold" />
            </div>
            <p className="mt-4 font-display text-lg text-foreground">No projects yet</p>
            <p className="mt-1 text-sm text-muted-foreground">
              Create a project to organise research threads, documents, contracts and matters.
            </p>
            <button
              onClick={() => setShowModal(true)}
              className="mt-5 flex items-center gap-1.5 rounded-md bg-primary px-4 py-2 text-sm text-primary-foreground hover:opacity-90"
            >
              <Plus className="h-4 w-4" /> New project
            </button>
          </div>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {projects.map((p) => (
              <ProjectCard key={p.id} project={p} onDelete={onDeleted} />
            ))}
          </div>
        )}
      </PageFrame>

      {showModal && (
        <NewProjectModal onClose={() => setShowModal(false)} onCreated={onCreated} />
      )}
    </>
  );
}

function ProjectCard({ project, onDelete }: { project: Project; onDelete: (id: string) => void }) {
  const [dialogOpen, setDialogOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const created = new Date(project.createdAt).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });

  async function handleDelete() {
    setDeleting(true);
    try {
      await deleteProject(project.id);
      onDelete(project.id);
    } catch {
      setDeleting(false);
    }
  }

  return (
    <>
      <div className="group relative flex items-start gap-2 rounded-xl border border-border bg-card p-4 hover:border-gold/40 transition-colors">
        <Link
          to="/projects/$projectId"
          params={{ projectId: project.id }}
          className="flex items-start gap-3 flex-1 min-w-0 no-underline"
        >
          <div className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-gold/10 ring-1 ring-gold/20">
            <Folder className="h-4 w-4 text-gold" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium text-sm text-foreground group-hover:underline">{project.name}</p>
            {project.description && (
              <p className="mt-0.5 line-clamp-2 text-[12px] text-muted-foreground no-underline">
                {project.description}
              </p>
            )}
            <p className="mt-1 text-[11px] text-muted-foreground no-underline">Created {created}</p>
          </div>
        </Link>
        <button
          onClick={() => setDialogOpen(true)}
          aria-label="Delete project"
          className="shrink-0 rounded-md p-1 text-muted-foreground opacity-0 group-hover:opacity-100 hover:bg-destructive/10 hover:text-destructive transition-opacity"
        >
          <Trash2 className="h-3.5 w-3.5" />
        </button>
      </div>

      <DeleteConfirmDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        itemName={project.name}
        onConfirm={handleDelete}
        loading={deleting}
      />
    </>
  );
}

function NewProjectModal({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (p: Project) => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) { setError("Project name is required."); return; }
    setSaving(true);
    setError("");
    try {
      const project = await createProject({ name: name.trim(), description: description.trim() || undefined });
      onCreated(project);
    } catch {
      setError("Failed to create project. Please try again.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-background/70 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md overflow-hidden rounded-xl border border-border bg-card shadow-elegant"
      >
        <div className="flex items-center justify-between border-b border-border px-5 py-4">
          <h3 className="font-display text-lg">New project</h3>
          <button
            onClick={onClose}
            aria-label="Close"
            className="rounded-md p-1 text-muted-foreground hover:bg-accent"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <div className="px-5 py-4 space-y-4">
            <div className="space-y-1.5">
              <label className="text-[12px] font-medium text-foreground">
                Project name <span className="text-destructive">*</span>
              </label>
              <input
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Sharma v. Singh — IP Dispute"
                className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm focus:border-gold/60 focus:outline-none focus:ring-1 focus:ring-gold/30"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-[12px] font-medium text-foreground">Description</label>
              <textarea
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                rows={3}
                placeholder="Optional — describe the matter, client, or scope."
                className="w-full resize-none rounded-md border border-border bg-background px-3 py-2 text-sm focus:border-gold/60 focus:outline-none focus:ring-1 focus:ring-gold/30"
              />
            </div>
            {error && <p className="text-[12px] text-destructive">{error}</p>}
          </div>

          <div className="flex items-center justify-end gap-2 border-t border-border bg-background/40 px-5 py-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-border bg-card px-3 py-1.5 text-xs hover:bg-accent"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-md bg-primary px-4 py-1.5 text-xs text-primary-foreground hover:opacity-90 disabled:opacity-60"
            >
              {saving ? "Creating…" : "Create project"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
