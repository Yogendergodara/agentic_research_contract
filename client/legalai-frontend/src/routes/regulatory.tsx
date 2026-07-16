import { createFileRoute } from "@tanstack/react-router";
import { useState } from "react";
import { Activity, Bell } from "lucide-react";
import { PageFrame } from "./history";
import { cn } from "@/lib/utils";
import { useRole, can, LockedFeature } from "@/lib/rbac";

export const Route = createFileRoute("/regulatory")({
  head: () => ({ meta: [{ title: "Regulatory Watch — Nyaya AI" }] }),
  component: Regulatory,
});

const REGULATORS = ["DPDP / MeitY", "RBI", "SEBI", "MCA", "GST Council", "Labour"];

function Regulatory() {
  const { role } = useRole();
  const [active, setActive] = useState("DPDP / MeitY");
  if (!can(role, "regulatory"))
    return <LockedFeature feature="regulatory" title="Regulatory Watch" description="Continuous monitoring of statutes, regulator circulars and amendments." />;

  return (
    <PageFrame
      title="Regulatory Watch"
      subtitle="Continuous monitoring of statutes, regulator circulars and AI-generated impact analysis."
    >
      <div className="mb-5 flex flex-wrap gap-1.5">
        {REGULATORS.map((r) => (
          <button
            key={r}
            onClick={() => setActive(r)}
            className={cn(
              "rounded-full border px-3.5 py-1 text-xs transition",
              active === r
                ? "border-gold/60 bg-gold/10 text-foreground"
                : "border-border bg-card text-muted-foreground hover:border-gold/40",
            )}
          >
            {r}
          </button>
        ))}
      </div>

      <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-20 text-center">
        <div className="grid h-12 w-12 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
          <Bell className="h-6 w-6 text-gold" />
        </div>
        <p className="mt-4 font-display text-lg text-foreground">No regulatory alerts</p>
        <p className="mt-1 text-sm text-muted-foreground">
          Alerts for <span className="font-medium text-foreground">{active}</span> will appear here when new circulars or amendments are published.
        </p>
        <div className="mt-5 flex items-center gap-1.5 text-[12px] text-muted-foreground">
          <Activity className="h-3.5 w-3.5 text-gold" />
          Monitoring in progress
        </div>
      </div>
    </PageFrame>
  );
}
