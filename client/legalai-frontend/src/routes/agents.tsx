import { createFileRoute } from "@tanstack/react-router";
import { Bot } from "lucide-react";
import { PageFrame } from "./history";
import { useRole, can, LockedFeature } from "@/lib/rbac";
import { CreateItemButton, useStoredItems } from "@/components/create-item-dialog";

export const Route = createFileRoute("/agents")({
  head: () => ({ meta: [{ title: "AI Agents — Nyaya AI" }] }),
  component: Agents,
});

const STORAGE_KEY = "lx_agents";

function Agents() {
  const { role } = useRole();
  const { items, refresh } = useStoredItems(STORAGE_KEY);

  if (!can(role, "agents"))
    return <LockedFeature feature="agents" title="AI Agents" description="Pre-built and custom legal agents for research, contract review and multi-step workflows." />;

  return (
    <PageFrame
      title="AI Agents"
      subtitle="Pre-built and custom agents that automate legal research, review and multi-step workflows."
      action={<CreateItemButton storageKey={STORAGE_KEY} itemLabel="Agent" onCreated={refresh} />}
    >
      {items.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-20 text-center">
          <div className="grid h-12 w-12 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
            <Bot className="h-6 w-6 text-gold" />
          </div>
          <p className="mt-4 font-display text-lg text-foreground">No agents configured</p>
          <p className="mt-1 text-sm text-muted-foreground">
            Set up AI agents for contract review, research and due diligence automation.
          </p>
          <div className="mt-5">
            <CreateItemButton storageKey={STORAGE_KEY} itemLabel="Agent" buttonLabel="Create an agent" onCreated={refresh} />
          </div>
        </div>
      ) : (
        <div className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-card">
          {items.map((item) => (
            <div key={item.id} className="flex items-center gap-3 px-4 py-3">
              <Bot className="h-4 w-4 text-gold" />
              <span className="text-sm text-foreground">{item.name}</span>
              <span className="ml-auto text-[11px] text-muted-foreground">{new Date(item.createdAt).toLocaleDateString()}</span>
            </div>
          ))}
        </div>
      )}
    </PageFrame>
  );
}
