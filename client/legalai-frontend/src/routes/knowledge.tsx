import { createFileRoute, useNavigate } from "@tanstack/react-router";
import {
  BookOpen,
  Plus,
  RefreshCw,
  Trash2,
  AlertCircle,
  CheckCircle2,
  Loader2,
  Clock,
  WifiOff,
  PlugZap,
  FolderOpen,
  Folder,
  Upload,
  FileText,
  X,
  ExternalLink,
  Download,
  Search,
  Settings2,
  Check,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { PageFrame } from "./history";
import { useRole, can, LockedFeature } from "@/lib/rbac";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { DeleteConfirmDialog } from "@/components/delete-confirm-dialog";
import {
  listSources,
  initiateConnect,
  disconnectSource,
  reconnectSource,
  deleteSource,
  triggerSync,
  listSpaces,
  updateSourceConfig,
  listFolders,
  createFolder,
  deleteFolder,
  listPolicyDocuments,
  uploadPolicyDocument,
  deletePolicyDocument,
  policyDocumentUrl,
  type ConnectorSource,
  type ConnectorType,
  type SourceStatus,
  type ConfluenceSpace,
  type PolicyFolder,
  type PolicyDocument,
  type IndexStatus,
} from "@/lib/api/knowledge";

export const Route = createFileRoute("/knowledge")({
  head: () => ({ meta: [{ title: "Knowledge Bases — Nyaya AI" }] }),
  validateSearch: (s: Record<string, unknown>) => ({
    connected: s.connected === "true" || s.connected === true,
    sourceId: typeof s.sourceId === "string" ? s.sourceId : undefined,
    tab: s.tab === "policies" ? ("policies" as const) : ("sources" as const),
  }),
  component: Knowledge,
});

type Tab = "sources" | "policies";

// ── Connector registry ─────────────────────────────────────────────────────────

const CONNECTORS: {
  type: ConnectorType;
  name: string;
  description: string;
  icon: string;
  isForm?: boolean;
}[] = [
  {
    type: "CONFLUENCE",
    name: "Confluence",
    description: "Sync pages and spaces from your Confluence workspace.",
    icon: "/icons/confluence.svg",
  },
  {
    type: "SHAREPOINT",
    name: "SharePoint",
    description: "Connect SharePoint sites and document libraries via Microsoft Graph.",
    icon: "/icons/sharepoint.svg",
  },
  {
    type: "GOOGLE_DRIVE",
    name: "Google Drive",
    description: "Index documents and shared drives from Google Drive.",
    icon: "/icons/googledrive.svg",
  },
  {
    type: "ONEDRIVE",
    name: "OneDrive",
    description: "Connect personal or organisational OneDrive storage.",
    icon: "/icons/onedrive.svg",
  },
  {
    type: "DMS",
    name: "Document Management System",
    description: "Connect an external DMS via REST or CMIS.",
    icon: "/icons/dms.svg",
    isForm: true,
  },
];

function connectorMeta(type: ConnectorType) {
  return CONNECTORS.find((c) => c.type === type);
}

function parseScopeConfig(json?: string): Record<string, unknown> {
  if (!json) return {};
  try { return JSON.parse(json) as Record<string, unknown>; } catch { return {}; }
}

// ── Helpers ────────────────────────────────────────────────────────────────────

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

// ── Status badges ──────────────────────────────────────────────────────────────

function SourceStatusBadge({ status }: { status: SourceStatus }) {
  const map: Record<SourceStatus, { label: string; cls: string; icon: React.ReactNode }> = {
    ACTIVE:       { label: "Connected",    cls: "bg-emerald-500/10 text-emerald-600", icon: <CheckCircle2 className="h-3 w-3" /> },
    PENDING:      { label: "Pending",      cls: "bg-amber-500/10 text-amber-500",     icon: <Clock className="h-3 w-3" /> },
    ERROR:        { label: "Error",        cls: "bg-red-500/10 text-red-500",          icon: <AlertCircle className="h-3 w-3" /> },
    DISCONNECTED: { label: "Disconnected", cls: "bg-muted text-muted-foreground",     icon: <WifiOff className="h-3 w-3" /> },
  };
  const { label, cls, icon } = map[status] ?? map.ERROR;
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${cls}`}>
      {icon} {label}
    </span>
  );
}

function DocStatusBadge({ status }: { status: IndexStatus }) {
  const map: Record<IndexStatus, { label: string; cls: string }> = {
    INDEXED:   { label: "Indexed",  cls: "bg-emerald-500/10 text-emerald-600" },
    PENDING:   { label: "Pending",  cls: "bg-amber-500/10 text-amber-500" },
    ERROR:     { label: "Error",    cls: "bg-red-500/10 text-red-500" },
    SKIPPED:   { label: "Skipped",  cls: "bg-muted text-muted-foreground" },
    DEINDEXED: { label: "Removed",  cls: "bg-muted text-muted-foreground" },
  };
  const { label, cls } = map[status] ?? map.ERROR;
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${cls}`}>
      {label}
    </span>
  );
}

// ── Connected Sources tab ──────────────────────────────────────────────────────

function SourceCard({
  source,
  onSync,
  onDisconnect,
  onReconnect,
  onDelete,
  onConfigure,
}: {
  source: ConnectorSource;
  onSync: () => Promise<void>;
  onDisconnect: () => Promise<void>;
  onReconnect: () => Promise<void>;
  onDelete: () => void;
  onConfigure: () => void;
}) {
  const [syncing, setSyncing] = useState(false);
  const [actioning, setActioning] = useState(false);
  const meta = connectorMeta(source.type);
  const syncedAt = source.lastSyncedAt ? new Date(source.lastSyncedAt).toLocaleString() : "Never";
  const isActive = source.status === "ACTIVE";
  const isDisconnected = source.status === "DISCONNECTED" || source.status === "ERROR";

  const scope = parseScopeConfig(source.scopeConfigJson);
  const spaceKeys = Array.isArray(scope.spaceKeys) ? (scope.spaceKeys as string[]) : [];

  async function handleSync() {
    setSyncing(true);
    try { await onSync(); } finally { setSyncing(false); }
  }

  async function handleDisconnect() {
    setActioning(true);
    try { await onDisconnect(); } finally { setActioning(false); }
  }

  async function handleReconnect() {
    setActioning(true);
    try { await onReconnect(); } finally { setActioning(false); }
  }

  return (
    <div className="flex items-start gap-4 rounded-xl border border-border bg-card p-5">
      <div className="mt-0.5 shrink-0 h-9 w-9 flex items-center justify-center">
        {meta ? (
          <img src={meta.icon} className="h-9 w-9 object-contain" alt={meta.name} />
        ) : (
          <BookOpen className="h-9 w-9 text-muted-foreground" />
        )}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium text-foreground">{source.name}</span>
          <SourceStatusBadge status={source.status} />
        </div>
        <p className="mt-0.5 text-xs text-muted-foreground">{meta?.name ?? source.type}</p>
        <div className="mt-2 flex flex-wrap gap-4 text-xs text-muted-foreground">
          <span>{source.docsIndexed.toLocaleString()} indexed</span>
          {source.docsPending > 0 && <span>{source.docsPending.toLocaleString()} pending</span>}
          {source.docsSkipped > 0 && <span>{source.docsSkipped.toLocaleString()} skipped</span>}
          {source.docsError > 0 && (
            <span className="text-red-500">{source.docsError.toLocaleString()} errors</span>
          )}
          <span>Last sync: {syncedAt}</span>
          <span>Authority: {Math.round(source.authorityScore * 100)}%</span>
        </div>
        {source.type === "CONFLUENCE" && (
          <div className="mt-1.5 flex items-center gap-1.5 text-xs text-muted-foreground">
            <span className="font-medium text-foreground/70">Spaces:</span>
            {spaceKeys.length === 0 ? (
              <span className="italic">All spaces</span>
            ) : spaceKeys.length <= 4 ? (
              spaceKeys.map((k) => (
                <span key={k} className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px]">
                  {k}
                </span>
              ))
            ) : (
              <>
                {spaceKeys.slice(0, 3).map((k) => (
                  <span key={k} className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px]">
                    {k}
                  </span>
                ))}
                <span className="text-muted-foreground">+{spaceKeys.length - 3} more</span>
              </>
            )}
          </div>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {/* Configure scope */}
        <button
          onClick={onConfigure}
          title="Configure spaces / scope"
          className="rounded-md border border-border p-1.5 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
        >
          <Settings2 className="h-4 w-4" />
        </button>
        {/* Sync — only when active */}
        {isActive && (
          <button
            onClick={handleSync}
            disabled={syncing || source.status === "PENDING"}
            title="Sync now"
            className="rounded-md border border-border p-1.5 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground disabled:opacity-40"
          >
            <RefreshCw className={`h-4 w-4 ${syncing ? "animate-spin" : ""}`} />
          </button>
        )}
        {/* Reconnect — only when disconnected / error */}
        {isDisconnected && (
          <button
            onClick={handleReconnect}
            disabled={actioning}
            title="Reconnect"
            className="flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1.5 text-xs font-medium text-muted-foreground transition-colors hover:bg-accent hover:text-foreground disabled:opacity-40"
          >
            {actioning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <PlugZap className="h-3.5 w-3.5" />}
            Reconnect
          </button>
        )}
        {/* Disconnect — only when active */}
        {isActive && (
          <button
            onClick={handleDisconnect}
            disabled={actioning}
            title="Disconnect"
            className="flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1.5 text-xs font-medium text-muted-foreground transition-colors hover:bg-accent hover:text-foreground disabled:opacity-40"
          >
            {actioning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <WifiOff className="h-3.5 w-3.5" />}
            Disconnect
          </button>
        )}
        {/* Delete — always visible */}
        <button
          onClick={onDelete}
          title="Delete source"
          className="rounded-md border border-border p-1.5 text-muted-foreground transition-colors hover:bg-red-500/10 hover:text-red-500"
        >
          <Trash2 className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}

// ── Source config dialog (configure scope / spaces) ───────────────────────────

function SourceConfigDialog({
  open,
  onOpenChange,
  source,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  source: ConnectorSource | null;
  onSaved: () => void;
}) {
  const [spaces, setSpaces] = useState<ConfluenceSpace[]>([]);
  const [selectedKeys, setSelectedKeys] = useState<Set<string>>(new Set());
  const [loadingSpaces, setLoadingSpaces] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open || !source) return;
    const scope = parseScopeConfig(source.scopeConfigJson);
    const keys = Array.isArray(scope.spaceKeys) ? (scope.spaceKeys as string[]) : [];
    setSelectedKeys(new Set(keys));

    if (source.type === "CONFLUENCE") {
      setLoadingSpaces(true);
      listSpaces(source.id)
        .then(setSpaces)
        .catch(() => setSpaces([]))
        .finally(() => setLoadingSpaces(false));
    }
  }, [open, source]);

  function toggleKey(key: string) {
    setSelectedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key); else next.add(key);
      return next;
    });
  }

  async function handleSave() {
    if (!source) return;
    setSaving(true);
    try {
      await updateSourceConfig(source.id, {
        spaceKeys: source.type === "CONFLUENCE" ? Array.from(selectedKeys) : undefined,
      });
      toast.success("Scope configuration saved.");
      onSaved();
      onOpenChange(false);
    } catch {
      toast.error("Failed to save configuration.");
    } finally {
      setSaving(false);
    }
  }

  if (!source) return null;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle className="font-display text-xl">Configure {source.name}</DialogTitle>
          <DialogDescription>
            {source.type === "CONFLUENCE"
              ? "Select which Confluence spaces to index. Leave all unselected to sync everything."
              : "Scope configuration for this connector."}
          </DialogDescription>
        </DialogHeader>

        {source.type === "CONFLUENCE" && (
          <div className="mt-1 space-y-2">
            {loadingSpaces ? (
              <div className="flex items-center gap-2 py-4 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading spaces…
              </div>
            ) : spaces.length === 0 ? (
              <p className="rounded-lg border border-border bg-muted/30 p-3 text-sm text-muted-foreground">
                No spaces could be fetched — the connector may be disconnected. You can still type space keys manually after reconnecting.
              </p>
            ) : (
              <div className="max-h-64 overflow-y-auto rounded-lg border border-border">
                {spaces.map((space, i) => (
                  <label
                    key={space.key}
                    className={`flex cursor-pointer items-center gap-3 px-3 py-2.5 hover:bg-accent transition-colors ${i < spaces.length - 1 ? "border-b border-border" : ""}`}
                  >
                    <div
                      className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors ${
                        selectedKeys.has(space.key)
                          ? "border-primary bg-primary"
                          : "border-border bg-background"
                      }`}
                    >
                      {selectedKeys.has(space.key) && (
                        <Check className="h-2.5 w-2.5 text-primary-foreground" />
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium text-foreground">{space.name}</p>
                      <p className="font-mono text-xs text-muted-foreground">{space.key}</p>
                    </div>
                    <input
                      type="checkbox"
                      className="sr-only"
                      checked={selectedKeys.has(space.key)}
                      onChange={() => toggleKey(space.key)}
                    />
                  </label>
                ))}
              </div>
            )}

            <p className="text-xs text-muted-foreground">
              {selectedKeys.size === 0
                ? "All spaces will be indexed (no filter applied)."
                : `${selectedKeys.size} space${selectedKeys.size > 1 ? "s" : ""} selected.`}
            </p>
          </div>
        )}

        <div className="flex items-center justify-end gap-2 pt-2">
          <button
            onClick={() => onOpenChange(false)}
            className="rounded-md border border-border px-3 py-1.5 text-xs hover:bg-accent"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={saving || loadingSpaces}
            className="flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-xs text-primary-foreground hover:opacity-90 disabled:opacity-60"
          >
            {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Save
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function ConnectSourceDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [loading, setLoading] = useState<ConnectorType | null>(null);
  const [dmsExpanded, setDmsExpanded] = useState(false);
  const [dmsName, setDmsName] = useState("");
  const [dmsBaseUrl, setDmsBaseUrl] = useState("");

  function handleClose() {
    setDmsExpanded(false);
    setDmsName("");
    setDmsBaseUrl("");
    onClose();
  }

  async function handleConnect(type: ConnectorType) {
    if (type === "DMS") { setDmsExpanded((v) => !v); return; }
    setLoading(type);
    try {
      const meta = connectorMeta(type);
      const resp = await initiateConnect({ type, name: meta?.name ?? type });
      if (resp.oauthUrl) window.location.href = resp.oauthUrl;
    } catch (e) {
      toast.error(`Could not start connection: ${e instanceof Error ? e.message : "Unknown error"}`);
      setLoading(null);
    }
  }

  async function handleDmsSave() {
    if (!dmsBaseUrl.trim()) return;
    setLoading("DMS");
    try {
      await initiateConnect({ type: "DMS", name: dmsName.trim() || "DMS", baseUrl: dmsBaseUrl.trim() });
      toast.success("DMS connected successfully.");
      handleClose();
    } catch (e) {
      toast.error(`Could not connect DMS: ${e instanceof Error ? e.message : "Unknown error"}`);
    } finally {
      setLoading(null);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) handleClose(); }}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle className="font-display text-xl">Connect a source</DialogTitle>
          <DialogDescription>Choose an integration to sync documents into your knowledge base.</DialogDescription>
        </DialogHeader>
        <div className="mt-2 flex flex-col gap-3">
          {CONNECTORS.map((src) => (
            <div key={src.type} className="flex flex-col gap-2">
              <div className="flex items-center gap-4 rounded-lg border border-border bg-card px-4 py-3">
                <img src={src.icon} className="h-8 w-8 shrink-0 object-contain" alt={src.name} />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-foreground">{src.name}</p>
                  <p className="text-xs text-muted-foreground">{src.description}</p>
                </div>
                <button
                  onClick={() => handleConnect(src.type)}
                  disabled={loading === src.type}
                  className="shrink-0 rounded-md bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:opacity-90 disabled:opacity-60"
                >
                  {loading === src.type ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : src.isForm ? "Configure" : "Connect"}
                </button>
              </div>
              {src.type === "DMS" && dmsExpanded && (
                <div className="ml-12 flex flex-col gap-2 rounded-lg border border-border bg-muted/30 p-3">
                  <input
                    type="text"
                    placeholder="Connection name (optional)"
                    value={dmsName}
                    onChange={(e) => setDmsName(e.target.value)}
                    className="rounded-md border border-border bg-background px-3 py-1.5 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                  />
                  <input
                    type="url"
                    placeholder="Base URL — e.g. https://dms.company.com"
                    value={dmsBaseUrl}
                    onChange={(e) => setDmsBaseUrl(e.target.value)}
                    className="rounded-md border border-border bg-background px-3 py-1.5 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                  />
                  <button
                    onClick={handleDmsSave}
                    disabled={!dmsBaseUrl.trim() || loading === "DMS"}
                    className="flex items-center justify-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
                  >
                    {loading === "DMS" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    Save
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}

function SourcesTab() {
  const navigate = useNavigate();
  const { connected, sourceId } = Route.useSearch();
  const queryClient = useQueryClient();
  const [connectOpen, setConnectOpen] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<{ id: string; name: string } | null>(null);
  const [configuringSource, setConfiguringSource] = useState<ConnectorSource | null>(null);

  const { data: sources = [], isLoading } = useQuery({
    queryKey: ["knowledge-sources"],
    queryFn: listSources,
    refetchOnWindowFocus: true,
    refetchInterval: (q) => (q.state.data?.some((s) => s.status === "PENDING") ? 5000 : false),
  });

  useEffect(() => {
    if (!connected) return;
    toast.success(sourceId ? "Source connected — sync starting shortly." : "Source connected successfully.");
    void navigate({ to: "/knowledge", search: { tab: "sources", connected: false }, replace: true });
    void queryClient.invalidateQueries({ queryKey: ["knowledge-sources"] });
  }, [connected, sourceId, navigate, queryClient]);

  async function handleSync(id: string) {
    try {
      await triggerSync(id);
      void queryClient.invalidateQueries({ queryKey: ["knowledge-sources"] });
      toast.success("Sync triggered.");
    } catch { toast.error("Failed to trigger sync."); }
  }

  async function handleDisconnect(id: string) {
    try {
      await disconnectSource(id);
      void queryClient.invalidateQueries({ queryKey: ["knowledge-sources"] });
      toast.success("Source disconnected.");
    } catch { toast.error("Failed to disconnect source."); }
  }

  async function handleReconnect(id: string) {
    try {
      await reconnectSource(id);
      void queryClient.invalidateQueries({ queryKey: ["knowledge-sources"] });
      toast.success("Reconnecting…");
    } catch { toast.error("Failed to reconnect source."); }
  }

  async function handleDelete(id: string) {
    try {
      await deleteSource(id);
      void queryClient.invalidateQueries({ queryKey: ["knowledge-sources"] });
      toast.success("Source deleted.");
    } catch { toast.error("Failed to delete source."); }
  }

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <>
      <div className="mb-4 flex justify-end">
        <button
          onClick={() => setConnectOpen(true)}
          className="flex items-center gap-1.5 rounded-md bg-primary px-3.5 py-2 text-sm text-primary-foreground hover:opacity-90"
        >
          <Plus className="h-4 w-4" /> Connect source
        </button>
      </div>

      {sources.length > 0 ? (
        <div className="flex flex-col gap-4">
          {sources.map((src) => (
            <SourceCard
              key={src.id}
              source={src}
              onSync={() => handleSync(src.id)}
              onDisconnect={() => handleDisconnect(src.id)}
              onReconnect={() => handleReconnect(src.id)}
              onDelete={() => setPendingDelete({ id: src.id, name: src.name })}
              onConfigure={() => setConfiguringSource(src)}
            />
          ))}
        </div>
      ) : (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-20 text-center">
          <div className="grid h-12 w-12 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
            <BookOpen className="h-6 w-6 text-gold" />
          </div>
          <p className="mt-4 font-display text-lg text-foreground">No sources connected</p>
          <p className="mt-1 text-sm text-muted-foreground">
            Connect SharePoint, Confluence, Google Drive or your DMS to get started.
          </p>
          <button
            onClick={() => setConnectOpen(true)}
            className="mt-5 flex items-center gap-1.5 rounded-md bg-primary px-4 py-2 text-sm text-primary-foreground hover:opacity-90"
          >
            <Plus className="h-4 w-4" /> Connect a source
          </button>
        </div>
      )}

      <ConnectSourceDialog open={connectOpen} onClose={() => setConnectOpen(false)} />

      <SourceConfigDialog
        open={configuringSource !== null}
        onOpenChange={(open) => { if (!open) setConfiguringSource(null); }}
        source={configuringSource}
        onSaved={() => void queryClient.invalidateQueries({ queryKey: ["knowledge-sources"] })}
      />

      <DeleteConfirmDialog
        open={pendingDelete !== null}
        onOpenChange={(open) => { if (!open) setPendingDelete(null); }}
        itemName={pendingDelete?.name ?? ""}
        description="All indexed documents from this connector will be permanently removed."
        onConfirm={() => handleDelete(pendingDelete!.id)}
      />
    </>
  );
}

// ── Policy Library tab ─────────────────────────────────────────────────────────

const ACCEPTED_TYPES = [
  "application/pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "application/msword",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "application/vnd.ms-excel",
  "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  "text/plain",
].join(",");

function PolicyDocRow({ doc, onDelete }: { doc: PolicyDocument; onDelete: () => void }) {
  async function handleDownload() {
    const res = await fetch(policyDocumentUrl(doc.id, "download"), { credentials: "include" });
    const blob = await res.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = doc.filename;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  return (
    <div className="flex items-center gap-3 py-3">
      <FileText className="h-5 w-5 shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-foreground">{doc.filename}</p>
        <div className="mt-0.5 flex flex-wrap items-center gap-3">
          <span className="text-xs text-muted-foreground">{formatBytes(doc.sizeBytes)}</span>
          {doc.lastIndexedAt && (
            <span className="text-xs text-muted-foreground">
              Indexed {new Date(doc.lastIndexedAt).toLocaleDateString()}
            </span>
          )}
          <DocStatusBadge status={doc.indexStatus} />
          {doc.skipReason && (
            <span className="text-xs text-red-500">{doc.skipReason.replace(/_/g, " ")}</span>
          )}
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-1">
        <a
          href={policyDocumentUrl(doc.id, "view")}
          target="_blank"
          rel="noopener noreferrer"
          title="View"
          className="rounded-md border border-border p-1.5 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
        >
          <ExternalLink className="h-4 w-4" />
        </a>
        <button
          onClick={handleDownload}
          title="Download"
          className="rounded-md border border-border p-1.5 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
        >
          <Download className="h-4 w-4" />
        </button>
        <button
          onClick={onDelete}
          title="Remove"
          className="rounded-md border border-border p-1.5 text-muted-foreground transition-colors hover:bg-red-500/10 hover:text-red-500"
        >
          <Trash2 className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}

function PolicyLibraryTab() {
  const queryClient = useQueryClient();
  const [selectedFolderId, setSelectedFolderId] = useState<string | null>(null);
  const [newFolderName, setNewFolderName] = useState("");
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [docSearch, setDocSearch] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [pendingDelete, setPendingDelete] = useState<{
    name: string;
    description?: string;
    onConfirm: () => Promise<void>;
  } | null>(null);

  const { data: folders = [], isLoading: foldersLoading } = useQuery({
    queryKey: ["policy-folders"],
    queryFn: listFolders,
    refetchOnWindowFocus: true,
  });

  const selectedFolder = folders.find((f: PolicyFolder) => f.id === selectedFolderId) ?? null;

  useEffect(() => {
    if (folders.length > 0 && !selectedFolderId) {
      setSelectedFolderId(folders[0].id);
    }
  }, [folders, selectedFolderId]);

  useEffect(() => { setDocSearch(""); }, [selectedFolderId]);

  const { data: documents = [], isLoading: docsLoading } = useQuery({
    queryKey: ["policy-documents", selectedFolderId],
    queryFn: () => listPolicyDocuments(selectedFolderId!),
    enabled: !!selectedFolderId,
    // Indexing runs async server-side — poll while any doc is still PENDING.
    refetchInterval: (q) => (q.state.data?.some((d) => d.indexStatus === "PENDING") ? 4000 : false),
  });

  const uploadMutation = useMutation({
    mutationFn: ({ folderId, file }: { folderId: string; file: File }) =>
      uploadPolicyDocument(folderId, file),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["policy-documents", selectedFolderId] });
      void queryClient.invalidateQueries({ queryKey: ["policy-folders"] });
      toast.success("File uploaded and indexed.");
    },
    onError: (e) =>
      toast.error(`Upload failed: ${e instanceof Error ? e.message : "Unknown error"}`),
  });

  async function handleCreateFolder() {
    if (!newFolderName.trim()) return;
    setCreatingFolder(true);
    try {
      const folder = await createFolder(newFolderName.trim());
      void queryClient.invalidateQueries({ queryKey: ["policy-folders"] });
      setSelectedFolderId(folder.id);
      setNewFolderName("");
      toast.success(`Folder "${folder.name}" created.`);
    } catch (e) {
      toast.error(`Could not create folder: ${e instanceof Error ? e.message : "Unknown error"}`);
    } finally {
      setCreatingFolder(false);
    }
  }

  async function handleDeleteFolder(folderId: string, folderName: string) {
    try {
      await deleteFolder(folderId);
      void queryClient.invalidateQueries({ queryKey: ["policy-folders"] });
      void queryClient.removeQueries({ queryKey: ["policy-documents", folderId] });
      if (selectedFolderId === folderId) setSelectedFolderId(null);
      toast.success(`Folder "${folderName}" deleted.`);
    } catch { toast.error("Failed to delete folder."); }
  }

  async function handleDeleteDoc(docId: string, filename: string) {
    try {
      await deletePolicyDocument(docId);
      void queryClient.invalidateQueries({ queryKey: ["policy-documents", selectedFolderId] });
      void queryClient.invalidateQueries({ queryKey: ["policy-folders"] });
      toast.success(`"${filename}" removed.`);
    } catch { toast.error("Failed to delete document."); }
  }

  function handleFiles(files: FileList | null) {
    if (!files || !selectedFolderId) return;
    Array.from(files).forEach((file) =>
      uploadMutation.mutate({ folderId: selectedFolderId, file }),
    );
  }

  return (
    <div className="flex gap-6 min-h-[400px]">
      {/* Folder sidebar */}
      <div className="w-52 shrink-0 flex flex-col gap-2">
        <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground px-1 mb-1">
          Folders
        </p>

        {foldersLoading ? (
          <div className="flex items-center gap-2 px-1 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading…
          </div>
        ) : (
          <div className="flex flex-col gap-0.5">
            {folders.map((folder: PolicyFolder) => (
              <div
                key={folder.id}
                onClick={() => setSelectedFolderId(folder.id)}
                className={`group flex cursor-pointer items-center gap-2 rounded-lg px-3 py-2 text-sm transition-colors ${
                  selectedFolderId === folder.id
                    ? "bg-primary/10 text-primary font-medium"
                    : "text-foreground hover:bg-accent"
                }`}
              >
                {selectedFolderId === folder.id ? (
                  <FolderOpen className="h-4 w-4 shrink-0" />
                ) : (
                  <Folder className="h-4 w-4 shrink-0 text-muted-foreground" />
                )}
                <span className="min-w-0 flex-1 truncate">{folder.name}</span>
                <span className="text-xs text-muted-foreground">{folder.documentCount}</span>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    setPendingDelete({
                      name: folder.name,
                      description: folder.documentCount > 0
                        ? `All ${folder.documentCount} file(s) inside this folder will also be permanently deleted.`
                        : undefined,
                      onConfirm: () => handleDeleteFolder(folder.id, folder.name),
                    });
                  }}
                  className="hidden group-hover:flex h-5 w-5 items-center justify-center rounded hover:bg-red-500/10 hover:text-red-500 text-muted-foreground"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            ))}
          </div>
        )}

        {/* New folder input */}
        <div className="mt-2 flex gap-1">
          <input
            type="text"
            placeholder="New folder…"
            value={newFolderName}
            onChange={(e) => setNewFolderName(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") void handleCreateFolder(); }}
            className="min-w-0 flex-1 rounded-md border border-border bg-background px-2 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
          <button
            onClick={handleCreateFolder}
            disabled={!newFolderName.trim() || creatingFolder}
            className="rounded-md bg-primary px-2 py-1.5 text-xs font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
          >
            {creatingFolder ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Plus className="h-3.5 w-3.5" />
            )}
          </button>
        </div>
      </div>

      {/* Document area */}
      <div className="flex-1 min-w-0">
        {!selectedFolder ? (
          <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 h-full py-16 text-center">
            <Folder className="h-10 w-10 text-muted-foreground mb-3" />
            <p className="text-sm text-muted-foreground">Create a folder to get started</p>
          </div>
        ) : (
          <>
            <div className="mb-4 flex items-center gap-3">
              <div className="min-w-0 flex-shrink-0">
                <h3 className="font-medium text-foreground">{selectedFolder.name}</h3>
                <p className="text-xs text-muted-foreground">
                  {selectedFolder.documentCount}{" "}
                  {selectedFolder.documentCount === 1 ? "file" : "files"}
                </p>
              </div>
              <div className="h-5 w-px bg-border shrink-0" />
              <div className="relative flex-1">
                <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground pointer-events-none" />
                <input
                  type="text"
                  placeholder="Search files…"
                  value={docSearch}
                  onChange={(e) => setDocSearch(e.target.value)}
                  className="w-full rounded-md border border-border bg-background py-1.5 pl-8 pr-3 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </div>
              <button
                onClick={() => fileInputRef.current?.click()}
                disabled={uploadMutation.isPending}
                className="flex shrink-0 items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-sm text-primary-foreground hover:opacity-90 disabled:opacity-60"
              >
                {uploadMutation.isPending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Upload className="h-4 w-4" />
                )}
                Upload
              </button>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept={ACCEPTED_TYPES}
                className="hidden"
                onChange={(e) => handleFiles(e.target.files)}
              />
            </div>

            <div
              onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => { e.preventDefault(); setDragging(false); handleFiles(e.dataTransfer.files); }}
              className={`rounded-xl border-2 transition-colors min-h-[200px] max-h-[520px] overflow-y-auto p-4 ${
                dragging
                  ? "border-primary bg-primary/5"
                  : documents.length > 0
                    ? "border-border bg-card"
                    : "border-dashed border-border bg-card/40"
              }`}
            >
              {docsLoading ? (
                <div className="flex items-center justify-center py-10">
                  <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
                </div>
              ) : documents.length > 0 ? (
                (() => {
                  const filtered = (documents as PolicyDocument[]).filter((d) =>
                    d.filename.toLowerCase().includes(docSearch.toLowerCase()),
                  );
                  return filtered.length > 0 ? (
                    <div className="flex flex-col divide-y divide-border">
                      {filtered.map((doc) => (
                        <PolicyDocRow
                          key={doc.id}
                          doc={doc}
                          onDelete={() => setPendingDelete({
                            name: doc.filename,
                            description: "This file will be removed from the index and cannot be recovered.",
                            onConfirm: () => handleDeleteDoc(doc.id, doc.filename),
                          })}
                        />
                      ))}
                    </div>
                  ) : (
                    <div className="flex items-center justify-center py-10 text-sm text-muted-foreground">
                      No files match &quot;{docSearch}&quot;
                    </div>
                  );
                })()
              ) : (
                <div className="flex flex-col items-center justify-center py-10 text-center">
                  <Upload className="h-8 w-8 text-muted-foreground mb-2" />
                  <p className="text-sm text-muted-foreground">
                    Drop PDF, DOCX, XLSX, PPTX or TXT files here
                  </p>
                  <p className="text-xs text-muted-foreground mt-0.5">or click Upload above</p>
                </div>
              )}
            </div>
          </>
        )}
      </div>

      <DeleteConfirmDialog
        open={pendingDelete !== null}
        onOpenChange={(open) => { if (!open) setPendingDelete(null); }}
        itemName={pendingDelete?.name ?? ""}
        description={pendingDelete?.description}
        onConfirm={async () => { if (pendingDelete) await pendingDelete.onConfirm(); }}
      />
    </div>
  );
}

// ── Main page ──────────────────────────────────────────────────────────────────

function Knowledge() {
  const { role } = useRole();
  const navigate = useNavigate();
  const { tab } = Route.useSearch();
  const activeTab: Tab = tab === "policies" ? "policies" : "sources";

  function setTab(t: Tab) {
    void navigate({ to: "/knowledge", search: (prev) => ({ ...prev, tab: t }), replace: true });
  }

  if (!can(role, "knowledge")) {
    return (
      <LockedFeature
        feature="knowledge"
        title="Knowledge Bases"
        description="Permission-aware repositories synced from SharePoint, Confluence, Drive and your DMS."
      />
    );
  }

  return (
    <PageFrame
      title="Knowledge Bases"
      subtitle="Connect external sources or upload policies to build your searchable knowledge base."
    >
      {/* Tab bar */}
      <div className="mb-6 flex gap-1 border-b border-border">
        {(["sources", "policies"] as Tab[]).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-4 py-2 text-sm font-medium transition-colors border-b-2 -mb-px ${
              activeTab === t
                ? "border-primary text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            {t === "sources" ? "Connected Sources" : "Policy Library"}
          </button>
        ))}
      </div>

      {activeTab === "sources" ? <SourcesTab /> : <PolicyLibraryTab />}
    </PageFrame>
  );
}
