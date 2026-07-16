import { createFileRoute } from "@tanstack/react-router";
import { Bot, Power, Sliders, Wrench } from "lucide-react";

export const Route = createFileRoute("/admin/agents")({
  head: () => ({ meta: [{ title: "AI Agents — Platform Console" }] }),
  component: PlatformAgents,
});

const AGENTS = [
  { name: "Research Agent", model: "Nyaya v1.1", quota: "Unlimited", state: "Enabled" },
  { name: "Contract Review Agent", model: "Nyaya v1.1", quota: "200/day/seat", state: "Enabled" },
  { name: "Contract Drafting Agent", model: "Nyaya v1.1", quota: "100/day/seat", state: "Enabled" },
  { name: "DPDP Compliance Agent", model: "Nyaya v1.0", quota: "50/day/seat", state: "Enabled" },
  { name: "Due Diligence Agent", model: "Nyaya v1.1", quota: "30/day/seat", state: "Enabled" },
  { name: "Litigation Agent", model: "Nyaya v1.2 (canary)", quota: "20/day/seat", state: "Beta" },
];

function PlatformAgents() {
  return (
    <div className="px-8 py-7">
      <div className="mb-5">
        <h2 className="font-display text-xl">AI Agent Management</h2>
        <p className="text-[12px] text-muted-foreground">Global agent catalog — prompts, tools, model routing, quotas. Customer toggles inherit these defaults.</p>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {AGENTS.map((a) => (
          <article key={a.name} className="rounded-lg border border-border bg-card p-4">
            <div className="flex items-start justify-between">
              <div className="grid h-9 w-9 place-items-center rounded-md bg-gold/10 ring-1 ring-gold/30">
                <Bot className="h-4 w-4 text-gold" />
              </div>
              <span
                className={
                  "rounded-sm border px-1.5 py-px text-[10px] uppercase tracking-wider " +
                  (a.state === "Beta" ? "border-amber-500/40 text-amber-700" : "border-emerald-500/40 text-emerald-700")
                }
              >
                {a.state}
              </span>
            </div>
            <h3 className="mt-3 font-display text-base">{a.name}</h3>
            <dl className="mt-2 space-y-1 text-[12px] text-muted-foreground">
              <div><span className="text-foreground/70">Model:</span> {a.model}</div>
              <div><span className="text-foreground/70">Quota:</span> {a.quota}</div>
            </dl>
            <div className="mt-3 flex gap-2">
              <button className="inline-flex flex-1 items-center justify-center gap-1 rounded-md border border-border px-2 py-1.5 text-[11px] hover:bg-muted">
                <Sliders className="h-3 w-3" /> Prompt
              </button>
              <button className="inline-flex flex-1 items-center justify-center gap-1 rounded-md border border-border px-2 py-1.5 text-[11px] hover:bg-muted">
                <Wrench className="h-3 w-3" /> Tools
              </button>
              <button className="inline-flex flex-1 items-center justify-center gap-1 rounded-md border border-border px-2 py-1.5 text-[11px] hover:bg-muted">
                <Power className="h-3 w-3" /> Disable
              </button>
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}
