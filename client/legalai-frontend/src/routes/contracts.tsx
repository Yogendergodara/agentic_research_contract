import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useRef, useState, useCallback } from "react";
import {
  FileText, Upload, CheckSquare, GitCompare, ListChecks,
  Loader2, Sparkles, AlertCircle, CloudUpload, ExternalLink, Trash2, Filter,
} from "lucide-react";
import { uploadDocument, getDocumentStatus, getDocumentMetadata, deleteDocument } from "@/lib/api/documents";
import { DeleteConfirmDialog } from "@/components/delete-confirm-dialog";
import { PageFrame } from "./history";
import { cn } from "@/lib/utils";
import { useRole, can, LockedFeature } from "@/lib/rbac";

export const Route = createFileRoute("/contracts")({
  head: () => ({ meta: [{ title: "Contracts — Nyaya AI" }] }),
  component: Contracts,
});

function loadStored(): StoredDoc[] {
  try { return JSON.parse(localStorage.getItem("lx_contracts") ?? "[]") as StoredDoc[]; } catch { return []; }
}
function saveStored(docs: StoredDoc[]) {
  localStorage.setItem("lx_contracts", JSON.stringify(docs));
}

interface StoredDoc {
  id: string;
  name: string;
  uploadedAt: string;
  status: "PROCESSING" | "READY" | "ERROR";
  effectiveDate?: string;
  expiryDate?: string;
}

// "Status" shows READY docs only; the rest filter by filename substring.
const FILTERS = ["Status", "NDA", "MSA", "SOW", "Employment"];

function Contracts() {
  const navigate = useNavigate();
  const { role } = useRole();
  const [docs, setDocs] = useState<StoredDoc[]>(loadStored);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [activeFilter, setActiveFilter] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [drag, setDrag] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<{ id: string; name: string } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  if (!can(role, "contracts")) {
    return <LockedFeature feature="contracts" title="Contracts" description="AI-powered contract review, redlines and risk scoring." />;
  }

  const allSelected = selected.size > 0 && selected.size === docs.length;
  const someSelected = selected.size > 0;

  function toggle(id: string) {
    setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  }
  function toggleAll() {
    setSelected(allSelected ? new Set() : new Set(docs.map((d) => d.id)));
  }

  function updateDoc(id: string, patch: Partial<StoredDoc>) {
    setDocs((prev) => {
      const next = prev.map((d) => (d.id === id ? { ...d, ...patch } : d));
      saveStored(next);
      return next;
    });
  }

  async function handleDelete(id: string) {
    try { await deleteDocument(id); } catch { /* remove from UI regardless */ }
    setDocs((prev) => { const next = prev.filter((d) => d.id !== id); saveStored(next); return next; });
    setSelected((s) => { const n = new Set(s); n.delete(id); return n; });
  }

  async function pollStatus(id: string) {
    for (let i = 0; i < 30; i++) {
      if (i > 0) await new Promise((r) => setTimeout(r, 3000));
      try {
        const { status } = await getDocumentStatus(id);
        if (status === "READY") {
          try {
            const meta = await getDocumentMetadata(id);
            updateDoc(id, { status: "READY", effectiveDate: meta.metadata?.effectiveDate });
          } catch {
            updateDoc(id, { status: "READY" });
          }
          return;
        }
        if (status === "ERROR") { updateDoc(id, { status: "ERROR" }); return; }
      } catch {
        // Transient network/auth blip — keep polling; only mark ERROR after all attempts.
      }
    }
    updateDoc(id, { status: "ERROR" });
  }

  const handleFiles = useCallback(async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setUploadError(null);
    try {
      for (const file of Array.from(files)) {
        const { id } = await uploadDocument(file);
        const newDoc: StoredDoc = { id, name: file.name, uploadedAt: new Date().toISOString(), status: "PROCESSING" };
        setDocs((prev) => { const next = [newDoc, ...prev]; saveStored(next); return next; });
        void pollStatus(id);
      }
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Upload failed. Please try again.");
    } finally {
      setUploading(false);
    }
  }, []);

  function onDrop(e: React.DragEvent) {
    e.preventDefault();
    setDrag(false);
    void handleFiles(e.dataTransfer.files);
  }

  const isEmpty = docs.length === 0;

  const filteredDocs = docs.filter((d) => {
    if (!activeFilter) return true;
    if (activeFilter === "Status") return d.status === "READY";
    return d.name.toLowerCase().includes(activeFilter.toLowerCase());
  });

  function handleBulkReview() {
    const ready = docs.filter((d) => selected.has(d.id) && d.status === "READY");
    const target = ready[0] ?? docs.find((d) => selected.has(d.id));
    if (target) navigate({ to: "/contracts/$contractId", params: { contractId: target.id } });
  }

  function handleBulkCompare() {
    const names = docs.filter((d) => selected.has(d.id)).map((d) => d.name).join(", ");
    navigate({
      to: "/research",
      search: { q: `Compare these contracts and highlight clause-level differences: ${names}` } as never,
    });
  }

  function handleBulkRedlines() {
    const target = docs.find((d) => selected.has(d.id) && d.status === "READY");
    if (target) navigate({ to: "/contracts/$contractId", params: { contractId: target.id } });
  }

  return (
    <PageFrame
      title="Contracts"
      subtitle="Upload contracts for AI risk scoring, redlines and obligations extraction."
      action={
        <button
          onClick={() => fileRef.current?.click()}
          disabled={uploading}
          className="flex items-center gap-1.5 rounded-md bg-primary px-3.5 py-2 text-sm text-primary-foreground hover:opacity-90 disabled:opacity-50"
        >
          {uploading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
          Upload contract
        </button>
      }
    >
      <input
        ref={fileRef}
        type="file"
        className="hidden"
        accept=".pdf,.doc,.docx,.txt"
        multiple
        onChange={(e) => void handleFiles(e.target.files)}
      />

      {uploadError && (
        <div className="mb-4 flex items-start gap-2 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2.5 text-[12.5px] text-red-600">
          <AlertCircle className="mt-px h-4 w-4 shrink-0" />
          {uploadError}
        </div>
      )}

      {isEmpty ? (
        <div
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={onDrop}
          onClick={() => fileRef.current?.click()}
          className={cn(
            "flex cursor-pointer flex-col items-center justify-center gap-4 rounded-xl border-2 border-dashed px-8 py-20 text-center transition",
            drag ? "border-gold/60 bg-gold/5" : "border-border bg-card/40 hover:border-gold/40 hover:bg-card/60",
          )}
        >
          <div className="grid h-14 w-14 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
            <CloudUpload className="h-7 w-7 text-gold" />
          </div>
          <div>
            <p className="font-display text-lg text-foreground">Upload your first contract</p>
            <p className="mt-1 text-sm text-muted-foreground">
              Drag &amp; drop PDF, DOCX, or DOC files, or click to browse
            </p>
          </div>
          <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
            <Sparkles className="h-3 w-3 text-gold" />
            Metadata will be extracted automatically after upload
          </div>
        </div>
      ) : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-1.5">
            <span className="mr-1 flex items-center gap-1 text-[11px] uppercase tracking-wider text-muted-foreground">
              <Filter className="h-3 w-3" /> Filter
            </span>
            {FILTERS.map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setActiveFilter((prev) => (prev === f ? null : f))}
                className={cn(
                  "rounded-full border px-3 py-1 text-xs transition",
                  activeFilter === f
                    ? "border-gold/60 bg-gold/10 text-foreground"
                    : "border-border bg-card text-foreground/80 hover:border-gold/50",
                )}
              >
                {f}
              </button>
            ))}
          </div>

          {someSelected && (
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-md border border-gold/40 bg-gold/5 px-4 py-2 text-sm">
              <span className="text-[12px] text-foreground">{selected.size} selected</span>
              <div className="flex flex-wrap items-center gap-1.5">
                <BulkBtn icon={ListChecks} label="Review all" onClick={handleBulkReview} />
                <BulkBtn icon={GitCompare} label="Compare versions" onClick={handleBulkCompare} />
                <BulkBtn icon={FileText} label="Generate redlines" onClick={handleBulkRedlines} />
              </div>
            </div>
          )}

          <div
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
            onDragLeave={() => setDrag(false)}
            onDrop={onDrop}
            className={cn("overflow-x-auto rounded-lg border border-border bg-card transition", drag && "border-gold/60")}
          >
            <table className="w-full min-w-[860px] text-sm">
              <thead className="bg-secondary text-[11px] uppercase tracking-wider text-muted-foreground">
                <tr>
                  <th className="w-9 px-4 py-3">
                    <input type="checkbox" checked={allSelected} onChange={toggleAll} className="h-3.5 w-3.5 accent-gold" />
                  </th>
                  <th className="px-4 py-3 text-left font-medium">Contract</th>
                  <th className="px-4 py-3 text-left font-medium">Risk Score</th>
                  <th className="px-4 py-3 text-left font-medium">Effective Date</th>
                  <th className="px-4 py-3 text-left font-medium">Expiry Date</th>
                  <th className="px-4 py-3 text-left font-medium">Status</th>
                  <th className="px-4 py-3 text-right font-medium">Uploaded</th>
                  <th className="px-4 py-3 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {filteredDocs.map((d, idx) => {
                  const isSel = selected.has(d.id);
                  return (
                    <tr key={d.id ?? idx} className={cn("hover:bg-accent/40", isSel && "bg-gold/5")}>
                      <td className="px-4 py-3">
                        <input type="checkbox" checked={isSel} onChange={() => toggle(d.id)} className="h-3.5 w-3.5 accent-gold" />
                      </td>
                      <td className="px-4 py-3">
                        {d.status === "READY" ? (
                          <Link to="/contracts/$contractId" params={{ contractId: d.id }} className="flex items-center gap-2 hover:text-gold">
                            <FileText className="h-4 w-4 shrink-0 text-gold" />
                            <span className="max-w-[180px] truncate font-medium text-foreground" title={d.name}>{d.name}</span>
                          </Link>
                        ) : (
                          <div className="flex items-center gap-2 text-muted-foreground">
                            <FileText className="h-4 w-4 shrink-0" />
                            <span className="max-w-[180px] truncate" title={d.name}>{d.name}</span>
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <MetaCell value={undefined} loading={d.status === "PROCESSING"} />
                      </td>
                      <td className="px-4 py-3">
                        <MetaCell value={d.effectiveDate} loading={d.status === "PROCESSING"} />
                      </td>
                      <td className="px-4 py-3">
                        <MetaCell value={d.expiryDate} loading={d.status === "PROCESSING"} />
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={d.status} />
                      </td>
                      <td className="px-4 py-3 text-right text-[12px] text-muted-foreground">
                        {new Date(d.uploadedAt).toLocaleDateString()}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1">
                          <ActionBtn
                            icon={<Sparkles className="h-3.5 w-3.5" />}
                            label="Analyse"
                            href={`/contracts/${d.id}`}
                            className="text-gold hover:bg-gold/10"
                          />
                          <ActionBtn
                            icon={<ExternalLink className="h-3.5 w-3.5" />}
                            label="View"
                            href={`/contracts/${d.id}`}
                            className="text-muted-foreground hover:bg-accent hover:text-foreground"
                          />
                          <button
                            onClick={() => setPendingDelete({ id: d.id, name: d.name })}
                            className="rounded p-1.5 text-muted-foreground hover:bg-red-500/10 hover:text-red-500"
                            title="Delete"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}

      <DeleteConfirmDialog
        open={pendingDelete !== null}
        onOpenChange={(open) => { if (!open) setPendingDelete(null); }}
        itemName={pendingDelete?.name ?? ""}
        onConfirm={() => handleDelete(pendingDelete!.id)}
      />
    </PageFrame>
  );
}

function ActionBtn({
  icon, label, disabled, href, className,
}: {
  icon: React.ReactNode;
  label: string;
  disabled?: boolean;
  href?: string;
  className?: string;
}) {
  const base = cn("rounded p-1.5 transition", className, disabled && "pointer-events-none opacity-30");
  if (href && !disabled) {
    return (
      <Link to={href as "/contracts/$contractId"} params={{ contractId: href.split("/").pop()! }} className={base} title={label}>
        {icon}
      </Link>
    );
  }
  return (
    <button className={base} title={label} disabled={disabled}>
      {icon}
    </button>
  );
}

function MetaCell({ value, loading }: { value?: string; loading: boolean }) {
  if (loading) return <span className="text-[11px] text-muted-foreground/40">—</span>;
  if (!value) return <span className="text-[11px] text-muted-foreground/30">—</span>;
  return (
    <span className="block max-w-[140px] truncate text-[12px] text-foreground/80" title={value}>
      {value}
    </span>
  );
}

function StatusBadge({ status }: { status: StoredDoc["status"] }) {
  if (status === "READY") return <span className="rounded-sm bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider text-emerald-700">Ready</span>;
  if (status === "ERROR") return <span className="rounded-sm bg-red-500/15 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider text-red-700">Error</span>;
  return (
    <span className="inline-flex items-center gap-1 rounded-sm bg-gold/15 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider text-gold">
      <Loader2 className="h-3 w-3 animate-spin" /> Processing
    </span>
  );
}

function BulkBtn({ icon: Icon, label, onClick }: { icon: typeof CheckSquare; label: string; onClick?: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex items-center gap-1.5 rounded-md border border-border bg-background px-2.5 py-1.5 text-xs hover:border-gold/40"
    >
      <Icon className="h-3 w-3" /> {label}
    </button>
  );
}
