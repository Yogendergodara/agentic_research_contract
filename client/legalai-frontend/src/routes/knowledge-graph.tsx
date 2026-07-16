import { createFileRoute } from "@tanstack/react-router";
import { Network } from "lucide-react";
import { PageFrame } from "./history";
import { useRole, can, LockedFeature } from "@/lib/rbac";

export const Route = createFileRoute("/knowledge-graph")({
  head: () => ({ meta: [{ title: "Knowledge Graph — Nyaya AI" }] }),
  component: KnowledgeGraph,
});

function KnowledgeGraph() {
  const { role } = useRole();
  if (!can(role, "knowledge"))
    return <LockedFeature feature="knowledge" title="Knowledge Graph" description="Visual map of cases, statutes, sections, judges and contracts — and how they connect." />;

  return (
    <PageFrame
      title="Knowledge Graph"
      subtitle="Visual map of cases, statutes, sections, judges and contracts — and how they connect."
    >
      <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-20 text-center">
        <div className="grid h-12 w-12 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
          <Network className="h-6 w-6 text-gold" />
        </div>
        <p className="mt-4 font-display text-lg text-foreground">Graph is empty</p>
        <p className="mt-1 text-sm text-muted-foreground">
          The knowledge graph populates automatically as you research, upload contracts and link matters.
        </p>
      </div>
    </PageFrame>
  );
}
