import { createFileRoute } from "@tanstack/react-router";
import { BarChart3, AlertTriangle, Bot, Timer, Coins } from "lucide-react";

export const Route = createFileRoute("/admin/analytics")({
  head: () => ({ meta: [{ title: "Platform Analytics — Platform Console" }] }),
  component: PlatformAnalytics,
});

const TENANT_USAGE = [
  { org: "Cyril Amarchand", queries: "182 K", cost: "₹6.4 L", latency: "498 ms" },
  { org: "ICICI Bank — Legal", queries: "164 K", cost: "₹5.8 L", latency: "421 ms" },
  { org: "Khaitan & Co.", queries: "151 K", cost: "₹5.3 L", latency: "402 ms" },
  { org: "Trilegal", queries: "98 K", cost: "₹3.4 L", latency: "388 ms" },
  { org: "Razorpay Compliance", queries: "44 K", cost: "₹1.6 L", latency: "362 ms" },
];

const TOP_AGENTS = [
  { name: "Research Agent", runs: "412 K", share: "44%" },
  { name: "Contract Review Agent", runs: "188 K", share: "20%" },
  { name: "Contract Drafting Agent", runs: "146 K", share: "16%" },
  { name: "DPDP Compliance Agent", runs: "92 K", share: "10%" },
  { name: "Due Diligence Agent", runs: "61 K", share: "7%" },
];

function PlatformAnalytics() {
  return (
    <div className="px-8 py-7">
      <div className="mb-5">
        <h2 className="font-display text-xl">Platform Analytics</h2>
        <p className="text-[12px] text-muted-foreground">Aggregate usage, cost, latency, error rate and hallucination rate across the platform — never per-customer content.</p>
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        <Stat label="Queries (30d)" value="1.2 M" icon={BarChart3} />
        <Stat label="Avg p95 latency" value="428 ms" icon={Timer} />
        <Stat label="Error rate" value="0.31%" icon={AlertTriangle} />
        <Stat label="Inference cost (30d)" value="₹62 L" icon={Coins} />
      </div>

      <div className="mt-6 grid gap-5 lg:grid-cols-[1.4fr_1fr]">
        <section className="rounded-lg border border-border bg-card">
          <div className="flex items-center justify-between border-b border-border px-5 py-3">
            <h3 className="flex items-center gap-2 font-display text-base"><BarChart3 className="h-4 w-4 text-gold" /> Top tenants by queries</h3>
            <span className="text-[11px] text-muted-foreground">Last 30 days</span>
          </div>
          <table className="w-full text-left text-[12.5px]">
            <thead className="bg-muted/30 text-[10px] uppercase tracking-wider text-muted-foreground">
              <tr>
                <th className="px-5 py-3 font-medium">Organization</th>
                <th className="px-3 py-3 font-medium">Queries</th>
                <th className="px-3 py-3 font-medium">Cost</th>
                <th className="px-3 py-3 font-medium">p95 latency</th>
              </tr>
            </thead>
            <tbody>
              {TENANT_USAGE.map((t, i) => (
                <tr key={t.org} className={i % 2 ? "bg-muted/20" : ""}>
                  <td className="px-5 py-3 font-medium">{t.org}</td>
                  <td className="px-3 py-3 text-muted-foreground">{t.queries}</td>
                  <td className="px-3 py-3 text-muted-foreground">{t.cost}</td>
                  <td className="px-3 py-3 text-muted-foreground">{t.latency}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="rounded-lg border border-border bg-card">
          <div className="flex items-center justify-between border-b border-border px-5 py-3">
            <h3 className="flex items-center gap-2 font-display text-base"><Bot className="h-4 w-4 text-gold" /> Top agents</h3>
          </div>
          <ul className="divide-y divide-border">
            {TOP_AGENTS.map((a) => (
              <li key={a.name} className="flex items-center gap-3 px-5 py-3 text-sm">
                <span className="flex-1 font-medium">{a.name}</span>
                <span className="text-[11px] text-muted-foreground">{a.runs}</span>
                <span className="rounded-sm border border-gold/40 px-1.5 py-px text-[10px] uppercase tracking-wider text-gold">{a.share}</span>
              </li>
            ))}
          </ul>
          <div className="border-t border-border px-5 py-3 text-[11px] text-muted-foreground">
            Hallucination rate (monitored on a sample): <span className="text-foreground">0.82%</span>
          </div>
        </section>
      </div>
    </div>
  );
}

function Stat({ label, value, icon: Icon }: { label: string; value: string; icon: typeof BarChart3 }) {
  return (
    <div className="rounded-lg border border-border bg-card p-4">
      <div className="flex items-center gap-2 text-[11px] uppercase tracking-wider text-muted-foreground">
        <Icon className="h-3.5 w-3.5 text-gold" /> {label}
      </div>
      <div className="mt-2 font-display text-2xl">{value}</div>
    </div>
  );
}
