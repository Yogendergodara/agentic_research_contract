import { createFileRoute } from "@tanstack/react-router";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ScrollText, ChevronLeft, ChevronRight, Loader2 } from "lucide-react";
import {
  getAuditLogs,
  AUDIT_ACTIONS,
  type AuditActionType,
  type AuditLogEntry,
} from "@/lib/api/audit";
import { PageFrame } from "./history";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/audit")({
  head: () => ({ meta: [{ title: "Audit Log — Nyaya AI" }] }),
  component: AuditPage,
});

const ACTION_LABELS: Record<string, string> = {
  DOCUMENT_UPLOAD: "Contract Uploaded",
  DOCUMENT_DELETE: "Contract Deleted",
  POLICY_UPLOAD: "Policy Uploaded",
  POLICY_DELETE: "Policy Deleted",
  FOLDER_CREATE: "Folder Created",
  FOLDER_DELETE: "Folder Deleted",
  SOURCE_CONNECT: "Connector Added",
  SOURCE_DISCONNECT: "Connector Disconnected",
  SOURCE_DELETE: "Connector Deleted",
  SOURCE_SYNC: "Sync Triggered",
  CHAT_QUERY: "Chat Query",
  USER_LOGIN: "User Login",
  USER_LOGOUT: "User Logout",
};

const ACTION_COLORS: Record<string, string> = {
  DOCUMENT_UPLOAD: "bg-emerald-500/10 text-emerald-700 border-emerald-500/20",
  DOCUMENT_DELETE: "bg-red-500/10 text-red-700 border-red-500/20",
  POLICY_UPLOAD: "bg-blue-500/10 text-blue-700 border-blue-500/20",
  POLICY_DELETE: "bg-red-500/10 text-red-700 border-red-500/20",
  FOLDER_CREATE: "bg-violet-500/10 text-violet-700 border-violet-500/20",
  FOLDER_DELETE: "bg-red-500/10 text-red-700 border-red-500/20",
  SOURCE_CONNECT: "bg-emerald-500/10 text-emerald-700 border-emerald-500/20",
  SOURCE_DISCONNECT: "bg-amber-500/10 text-amber-700 border-amber-500/20",
  SOURCE_DELETE: "bg-red-500/10 text-red-700 border-red-500/20",
  SOURCE_SYNC: "bg-sky-500/10 text-sky-700 border-sky-500/20",
  CHAT_QUERY: "bg-gold/10 text-gold border-gold/20",
  USER_LOGIN: "bg-slate-500/10 text-slate-600 border-slate-500/20",
  USER_LOGOUT: "bg-slate-500/10 text-slate-600 border-slate-500/20",
};

function AuditPage() {
  const [page, setPage] = useState(0);
  const [actionFilter, setActionFilter] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");

  const params = {
    page,
    size: 50,
    action: actionFilter || undefined,
    from: fromDate ? new Date(fromDate).toISOString() : undefined,
    to: toDate ? new Date(toDate + "T23:59:59").toISOString() : undefined,
  };

  const { data, isLoading, isError } = useQuery({
    queryKey: ["audit-logs", params],
    queryFn: () => getAuditLogs(params),
  });

  function handleFilter() {
    setPage(0);
  }

  return (
    <PageFrame
      title="Audit Log"
      subtitle="Activity trail for your workspace — uploads, deletions, connector events, and queries."
    >
      {/* Filters */}
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <div className="flex flex-col gap-1">
          <label className="text-[10px] uppercase tracking-wider text-muted-foreground">Action</label>
          <select
            value={actionFilter}
            onChange={(e) => { setActionFilter(e.target.value); setPage(0); }}
            className="h-8 rounded-md border border-border bg-background px-2 text-[12.5px] text-foreground focus:outline-none focus:ring-1 focus:ring-gold/50"
          >
            <option value="">All actions</option>
            {AUDIT_ACTIONS.map((a) => (
              <option key={a} value={a}>{ACTION_LABELS[a] ?? a}</option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-[10px] uppercase tracking-wider text-muted-foreground">From</label>
          <input
            type="date"
            value={fromDate}
            onChange={(e) => { setFromDate(e.target.value); setPage(0); }}
            className="h-8 rounded-md border border-border bg-background px-2 text-[12.5px] text-foreground focus:outline-none focus:ring-1 focus:ring-gold/50"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-[10px] uppercase tracking-wider text-muted-foreground">To</label>
          <input
            type="date"
            value={toDate}
            onChange={(e) => { setToDate(e.target.value); setPage(0); }}
            className="h-8 rounded-md border border-border bg-background px-2 text-[12.5px] text-foreground focus:outline-none focus:ring-1 focus:ring-gold/50"
          />
        </div>
        {(actionFilter || fromDate || toDate) && (
          <button
            onClick={() => { setActionFilter(""); setFromDate(""); setToDate(""); setPage(0); }}
            className="h-8 rounded-md border border-border px-3 text-[12px] text-muted-foreground hover:bg-accent hover:text-foreground"
          >
            Clear
          </button>
        )}
      </div>

      {/* Table */}
      <div className="overflow-x-auto rounded-lg border border-border bg-card">
        <table className="w-full min-w-[700px] text-sm">
          <thead className="bg-secondary text-[10px] uppercase tracking-wider text-muted-foreground">
            <tr>
              <th className="px-4 py-3 text-left font-medium">Time</th>
              <th className="px-4 py-3 text-left font-medium">User</th>
              <th className="px-4 py-3 text-left font-medium">Action</th>
              <th className="px-4 py-3 text-left font-medium">Resource</th>
              <th className="px-4 py-3 text-left font-medium">Detail</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {isLoading && (
              <tr>
                <td colSpan={5} className="py-12 text-center">
                  <Loader2 className="mx-auto h-5 w-5 animate-spin text-muted-foreground" />
                </td>
              </tr>
            )}
            {isError && (
              <tr>
                <td colSpan={5} className="py-12 text-center text-[12.5px] text-muted-foreground">
                  Failed to load audit logs.
                </td>
              </tr>
            )}
            {!isLoading && !isError && data?.content.length === 0 && (
              <tr>
                <td colSpan={5} className="py-12 text-center">
                  <ScrollText className="mx-auto mb-3 h-8 w-8 text-muted-foreground/30" />
                  <p className="text-[12.5px] text-muted-foreground">No audit events yet.</p>
                </td>
              </tr>
            )}
            {data?.content.map((entry) => (
              <AuditRow key={entry.id} entry={entry} />
            ))}
          </tbody>
        </table>
      </div>

      {/* Pagination */}
      {data && data.totalPages > 1 && (
        <div className="mt-4 flex items-center justify-between text-[12px] text-muted-foreground">
          <span>
            {data.totalElements} event{data.totalElements !== 1 ? "s" : ""}
          </span>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setPage((p) => Math.max(0, p - 1))}
              disabled={page === 0}
              className="rounded-md border border-border p-1.5 hover:bg-accent disabled:opacity-40"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <span>Page {page + 1} of {data.totalPages}</span>
            <button
              onClick={() => setPage((p) => Math.min(data.totalPages - 1, p + 1))}
              disabled={page >= data.totalPages - 1}
              className="rounded-md border border-border p-1.5 hover:bg-accent disabled:opacity-40"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}
    </PageFrame>
  );
}

function AuditRow({ entry }: { entry: AuditLogEntry }) {
  const labelClass = ACTION_COLORS[entry.action] ?? "bg-secondary text-muted-foreground border-border";
  const label = ACTION_LABELS[entry.action] ?? entry.action;
  const ts = new Date(entry.createdAt);
  const dateStr = ts.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  const timeStr = ts.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

  return (
    <tr className="hover:bg-accent/30">
      <td className="px-4 py-3 text-[11.5px] text-muted-foreground">
        <div>{dateStr}</div>
        <div className="text-muted-foreground/60">{timeStr}</div>
      </td>
      <td className="px-4 py-3">
        <div className="text-[12.5px] font-medium text-foreground">{entry.userDisplayName ?? "—"}</div>
        <div className="text-[11px] text-muted-foreground">{entry.userEmail ?? ""}</div>
      </td>
      <td className="px-4 py-3">
        <span className={cn("rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider", labelClass)}>
          {label}
        </span>
      </td>
      <td className="px-4 py-3">
        {entry.resourceName ? (
          <div>
            <div className="max-w-[200px] truncate text-[12.5px] text-foreground/85" title={entry.resourceName}>
              {entry.resourceName}
            </div>
            {entry.resourceType && (
              <div className="text-[10px] uppercase tracking-wider text-muted-foreground/60">{entry.resourceType}</div>
            )}
          </div>
        ) : (
          <span className="text-muted-foreground/40">—</span>
        )}
      </td>
      <td className="px-4 py-3 text-[12px] text-muted-foreground">
        {entry.detail ?? "—"}
      </td>
    </tr>
  );
}
