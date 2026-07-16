import { createFileRoute } from "@tanstack/react-router";
import { ShieldCheck, Filter } from "lucide-react";

export const Route = createFileRoute("/admin/audit")({
  head: () => ({ meta: [{ title: "Audit Logs — Platform Console" }] }),
  component: AuditLogs,
});

const LOGS = [
  { when: "12:04 IST", actor: "ops@miniorange.com", action: "Deployed model Nyaya v1.2 to 7% canary", sev: "info" },
  { when: "11:48 IST", actor: "ops@miniorange.com", action: "Issued Enterprise license to Cyril Amarchand (+50 seats)", sev: "info" },
  { when: "11:21 IST", actor: "sre@miniorange.com", action: "Reindexed corpus: Supreme Court judgments", sev: "info" },
  { when: "10:55 IST", actor: "ops@miniorange.com", action: "Suspended organization: AZB & Partners (non-payment)", sev: "warn" },
  { when: "10:32 IST", actor: "sec@miniorange.com", action: "Tenant data access requested: Khaitan & Co. — approval pending", sev: "warn" },
  { when: "09:55 IST", actor: "system", action: "Permission-aware retrieval blocked 3 documents", sev: "info" },
  { when: "09:18 IST", actor: "ops@miniorange.com", action: "Created organization: GreenLeaf Pharma — Legal", sev: "info" },
  { when: "08:12 IST", actor: "system", action: "SSO assertion failure for u@khaitan.co", sev: "alert" },
];

function AuditLogs() {
  return (
    <div className="px-8 py-7">
      <div className="mb-5 flex items-center justify-between">
        <div>
          <h2 className="font-display text-xl">Platform Audit Logs</h2>
          <p className="text-[12px] text-muted-foreground">License changes, model deployments, tenant lifecycle, user changes, data-access requests. Immutable, exportable.</p>
        </div>
        <button className="inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-3 py-2 text-sm hover:bg-muted">
          <Filter className="h-4 w-4" /> Filter
        </button>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <table className="w-full text-left text-[12.5px]">
          <thead className="bg-muted/40 text-[10px] uppercase tracking-wider text-muted-foreground">
            <tr>
              <th className="px-4 py-3 font-medium">When</th>
              <th className="px-3 py-3 font-medium">Actor</th>
              <th className="px-3 py-3 font-medium">Action</th>
              <th className="px-3 py-3 text-right font-medium">Severity</th>
            </tr>
          </thead>
          <tbody>
            {LOGS.map((l, i) => (
              <tr key={i} className={i % 2 ? "bg-muted/20" : ""}>
                <td className="px-4 py-3 text-muted-foreground">{l.when}</td>
                <td className="px-3 py-3">
                  <div className="flex items-center gap-2">
                    <ShieldCheck className="h-3.5 w-3.5 text-gold" />
                    <span>{l.actor}</span>
                  </div>
                </td>
                <td className="px-3 py-3 text-foreground/85">{l.action}</td>
                <td className="px-3 py-3 text-right">
                  <span
                    className={
                      "rounded-sm border px-1.5 py-px text-[10px] uppercase tracking-wider " +
                      (l.sev === "alert"
                        ? "border-red-500/40 text-red-700"
                        : l.sev === "warn"
                        ? "border-amber-500/40 text-amber-700"
                        : "border-border text-muted-foreground")
                    }
                  >
                    {l.sev}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
