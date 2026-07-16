import { createFileRoute } from "@tanstack/react-router";
import { Activity, Building2, Users, Coins, Cpu, Database, Gauge, HardDrive, KeyRound, Heart } from "lucide-react";

export const Route = createFileRoute("/admin/")({
  head: () => ({ meta: [{ title: "Platform Dashboard — Nyaya AI" }] }),
  component: PlatformDashboard,
});

const KPIS = [
  { label: "Organizations", value: "84", icon: Building2, hint: "+4 this month" },
  { label: "Active users", value: "6,418", icon: Users, hint: "82% MAU" },
  { label: "Monthly queries", value: "1.2 M", icon: Activity, hint: "+18% MoM" },
  { label: "AI tokens (30d)", value: "412 B", icon: Cpu, hint: "in/out combined" },
  { label: "GPU utilization", value: "63%", icon: Gauge, hint: "avg across cluster" },
  { label: "Platform revenue", value: "₹4.2 Cr", icon: Coins, hint: "ARR ₹38 Cr" },
  { label: "Active licenses", value: "5,902", icon: KeyRound, hint: "184 expiring 30d" },
  { label: "Storage", value: "92 TB", icon: HardDrive, hint: "of 250 TB pool" },
];

const HEALTH = [
  { name: "Inference — Nyaya-Pro 2.1", status: "Healthy", latency: "412 ms p95", color: "emerald" },
  { name: "Inference — Nyaya-Lite 1.4", status: "Healthy", latency: "190 ms p95", color: "emerald" },
  { name: "Inference — Nyaya-Exp 3.0 (canary)", status: "Degraded", latency: "1.2 s p95", color: "amber" },
  { name: "Vector DB cluster (Mumbai)", status: "Healthy", latency: "—", color: "emerald" },
  { name: "API gateway", status: "Healthy", latency: "38 ms p95", color: "emerald" },
];

function PlatformDashboard() {
  return (
    <div className="px-8 py-7">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {KPIS.map((k) => (
          <div key={k.label} className="rounded-lg border border-border bg-card p-4">
            <div className="flex items-center gap-2 text-[11px] uppercase tracking-wider text-muted-foreground">
              <k.icon className="h-3.5 w-3.5 text-gold" /> {k.label}
            </div>
            <div className="mt-2 font-display text-2xl">{k.value}</div>
            <div className="mt-0.5 text-[11px] text-muted-foreground">{k.hint}</div>
          </div>
        ))}
      </div>

      <section className="mt-7 rounded-lg border border-border bg-card">
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <h2 className="flex items-center gap-2 font-display text-base">
            <Heart className="h-4 w-4 text-gold" /> Platform health
          </h2>
          <span className="text-[11px] text-muted-foreground">live · last 5 min</span>
        </div>
        <ul className="divide-y divide-border">
          {HEALTH.map((h) => (
            <li key={h.name} className="flex items-center gap-3 px-5 py-3 text-sm">
              <span
                className={
                  "h-1.5 w-1.5 rounded-full " +
                  (h.color === "amber" ? "bg-amber-500" : "bg-emerald-500")
                }
              />
              <span className="flex-1 font-medium text-foreground">{h.name}</span>
              <span className="text-[11px] text-muted-foreground">{h.latency}</span>
              <span
                className={
                  "rounded-sm border px-1.5 py-px text-[10px] uppercase tracking-wider " +
                  (h.color === "amber"
                    ? "border-amber-500/40 text-amber-700"
                    : "border-emerald-500/40 text-emerald-700")
                }
              >
                {h.status}
              </span>
            </li>
          ))}
        </ul>
      </section>

      <p className="mt-6 flex items-center gap-2 text-[11px] text-muted-foreground">
        <Database className="h-3 w-3 text-gold" />
        Platform operators administer the platform. Customers use the platform. Tenant data is not accessible from this console without explicit, audited approval.
      </p>
    </div>
  );
}
