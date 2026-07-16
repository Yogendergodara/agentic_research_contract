import { createFileRoute } from "@tanstack/react-router";
import { Cpu, Database, HardDrive, Server, Network } from "lucide-react";

export const Route = createFileRoute("/admin/infrastructure")({
  head: () => ({ meta: [{ title: "Infrastructure — Platform Console" }] }),
  component: Infrastructure,
});

const NODES = [
  { name: "gpu-mum-01 · H100 x8", role: "Inference · Pro 2.1", util: 71, temp: "62°C", state: "Healthy" },
  { name: "gpu-mum-02 · H100 x8", role: "Inference · Pro 2.1", util: 64, temp: "58°C", state: "Healthy" },
  { name: "gpu-mum-03 · H100 x4", role: "Inference · Lite 1.4", util: 33, temp: "51°C", state: "Healthy" },
  { name: "gpu-blr-01 · L40S x8", role: "Embeddings v2", util: 48, temp: "55°C", state: "Healthy" },
  { name: "gpu-blr-02 · L40S x4", role: "Canary · Exp 3.0", util: 88, temp: "74°C", state: "Hot" },
];

const SERVICES = [
  { name: "Vector DB cluster (Mumbai)", icon: Database, detail: "12 nodes · 84 TB · replication 3x", state: "Healthy" },
  { name: "Object storage", icon: HardDrive, detail: "92 TB / 250 TB · India region", state: "Healthy" },
  { name: "API gateway", icon: Network, detail: "p95 38 ms · 0.02% 5xx", state: "Healthy" },
  { name: "Inference orchestrator", icon: Server, detail: "5 zones · autoscale 32–96", state: "Healthy" },
];

function Infrastructure() {
  return (
    <div className="px-8 py-7">
      <div className="mb-5">
        <h2 className="font-display text-xl">Infrastructure</h2>
        <p className="text-[12px] text-muted-foreground">GPU fleet, vector databases, object storage, API gateway and inference orchestration.</p>
      </div>

      <section className="rounded-lg border border-border bg-card">
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <h3 className="flex items-center gap-2 font-display text-base"><Cpu className="h-4 w-4 text-gold" /> GPU fleet</h3>
        </div>
        <ul className="divide-y divide-border">
          {NODES.map((n) => (
            <li key={n.name} className="grid grid-cols-[1.4fr_1fr_auto_auto] items-center gap-3 px-5 py-3 text-sm">
              <span className="font-medium">{n.name}</span>
              <span className="text-[11px] text-muted-foreground">{n.role}</span>
              <div className="flex items-center gap-2">
                <div className="h-1.5 w-28 overflow-hidden rounded-full bg-muted">
                  <div className={"h-full " + (n.util > 80 ? "bg-amber-500" : "bg-gold")} style={{ width: n.util + "%" }} />
                </div>
                <span className="w-10 text-right text-[11px] text-muted-foreground">{n.util}%</span>
                <span className="w-12 text-right text-[11px] text-muted-foreground">{n.temp}</span>
              </div>
              <span
                className={
                  "rounded-sm border px-1.5 py-px text-[10px] uppercase tracking-wider " +
                  (n.state === "Hot" ? "border-amber-500/40 text-amber-700" : "border-emerald-500/40 text-emerald-700")
                }
              >
                {n.state}
              </span>
            </li>
          ))}
        </ul>
      </section>

      <div className="mt-5 grid gap-3 sm:grid-cols-2">
        {SERVICES.map((s) => (
          <article key={s.name} className="rounded-lg border border-border bg-card p-4">
            <div className="flex items-center gap-2">
              <s.icon className="h-4 w-4 text-gold" />
              <h3 className="flex-1 font-display text-sm">{s.name}</h3>
              <span className="rounded-sm border border-emerald-500/40 px-1.5 py-px text-[10px] uppercase tracking-wider text-emerald-700">{s.state}</span>
            </div>
            <p className="mt-2 text-[12px] text-muted-foreground">{s.detail}</p>
          </article>
        ))}
      </div>
    </div>
  );
}
