import { createFileRoute } from "@tanstack/react-router";
import { BarChart3, TrendingUp, Clock, FileText, Users, IndianRupee, ShieldCheck, AlertTriangle, BookOpen } from "lucide-react";
import { PageFrame } from "./history";

export const Route = createFileRoute("/analytics")({
  head: () => ({ meta: [{ title: "Analytics — Nyaya AI" }] }),
  component: Analytics,
});

const KPIS = [
  { label: "Hours saved", value: "1,420", delta: "+18%", icon: Clock },
  { label: "Legal cost saved", value: "₹62 L", delta: "+22%", icon: IndianRupee },
  { label: "Contracts processed", value: "318", delta: "+8%", icon: FileText },
  { label: "Risks detected", value: "94", delta: "+12", icon: AlertTriangle },
  { label: "Compliance score", value: "92%", delta: "+3pp", icon: ShieldCheck },
  { label: "Research queries", value: "4,182", delta: "+12%", icon: BarChart3 },
  { label: "Active users", value: "47", delta: "+5", icon: Users },
  { label: "Top regulation", value: "DPDP", delta: "38%", icon: BookOpen },
];

const ACTIVITY = [62, 48, 71, 65, 84, 96, 88, 102, 121, 110, 134, 152, 141, 168];
const REGS: [string, number][] = [["DPDP Act, 2023", 38], ["IT Act, 2000", 22], ["Companies Act, 2013", 16], ["RBI Master Directions", 14], ["SEBI LODR", 10]];

function Analytics() {
  const max = Math.max(...ACTIVITY);
  return (
    <PageFrame title="Analytics" subtitle="Usage, throughput, risk and compliance metrics across your firm or legal team.">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {KPIS.map((k) => {
          const Icon = k.icon;
          return (
            <div key={k.label} className="rounded-lg border border-border bg-card p-4">
              <div className="flex items-center justify-between">
                <Icon className="h-4 w-4 text-gold" />
                <span className="text-[11px] font-medium text-emerald-700">{k.delta}</span>
              </div>
              <div className="mt-3 font-display text-2xl text-foreground">{k.value}</div>
              <div className="mt-0.5 text-[11px] uppercase tracking-wider text-muted-foreground">{k.label}</div>
            </div>
          );
        })}
      </div>

      <div className="mt-6 rounded-lg border border-border bg-card p-5">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="font-display text-lg">Research activity</h3>
            <p className="text-xs text-muted-foreground">Last 14 days</p>
          </div>
          <TrendingUp className="h-4 w-4 text-gold" />
        </div>
        <div className="mt-5 flex h-44 items-end gap-2">
          {ACTIVITY.map((v, i) => (
            <div key={i} className="flex-1 rounded-t bg-gradient-to-t from-gold/30 to-gold/70" style={{ height: `${(v / max) * 100}%` }} />
          ))}
        </div>
      </div>

      <div className="mt-6 grid gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-border bg-card p-5">
          <h3 className="font-display text-base">Most used regulations</h3>
          <ul className="mt-3 space-y-2 text-sm">
            {REGS.map(([k, v]) => (
              <li key={k} className="flex items-center gap-3">
                <span className="w-44 truncate text-muted-foreground">{k}</span>
                <div className="h-1.5 flex-1 rounded-full bg-muted">
                  <div className="h-full rounded-full bg-gold" style={{ width: `${v}%` }} />
                </div>
                <span className="w-10 text-right font-mono text-[11px] text-foreground/80">{v}%</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="rounded-lg border border-border bg-card p-5">
          <h3 className="font-display text-base">Risk distribution</h3>
          <ul className="mt-3 space-y-2 text-sm">
            {[["Low", 54, "bg-emerald-500"], ["Medium", 31, "bg-amber-500"], ["High", 15, "bg-red-500"]].map(([k, v, c]) => (
              <li key={k as string} className="flex items-center gap-3">
                <span className="w-20 text-muted-foreground">{k}</span>
                <div className="h-1.5 flex-1 rounded-full bg-muted">
                  <div className={"h-full rounded-full " + (c as string)} style={{ width: `${v}%` }} />
                </div>
                <span className="w-10 text-right font-mono text-[11px] text-foreground/80">{v}%</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </PageFrame>
  );
}
