import { createFileRoute } from "@tanstack/react-router";
import { Cpu, Rocket, Undo2, GitBranch, Sliders } from "lucide-react";

export const Route = createFileRoute("/admin/models")({
  head: () => ({ meta: [{ title: "AI Models — Platform Console" }] }),
  component: Models,
});

const MODELS = [
  { name: "Nyaya Legal LLM v1.1", role: "Primary · production", traffic: 72, latency: "412 ms", state: "Production", canary: false },
  { name: "Nyaya Legal LLM v1.0", role: "Fallback · production", traffic: 21, latency: "390 ms", state: "Production", canary: false },
  { name: "Nyaya Legal LLM v1.2", role: "Canary · A/B", traffic: 7, latency: "488 ms", state: "Canary", canary: true },
  { name: "Nyaya Embeddings v2", role: "Embeddings · production", traffic: 100, latency: "31 ms", state: "Production", canary: false },
];

const PIPELINES = [
  { name: "RAG — Indian Acts", chunks: "2.4 M", refreshed: "12 hr ago" },
  { name: "RAG — Supreme Court judgments", chunks: "5.1 M", refreshed: "6 hr ago" },
  { name: "RAG — RBI circulars", chunks: "182 K", refreshed: "yesterday" },
  { name: "Prompt template library", chunks: "412 templates", refreshed: "3 d ago" },
];

function Models() {
  return (
    <div className="px-8 py-7">
      <div className="mb-5 flex items-center justify-between">
        <div>
          <h2 className="font-display text-xl">AI Model Management</h2>
          <p className="text-[12px] text-muted-foreground">Deploy, rollback, A/B route, and tune the self-hosted Nyaya Legal LLM and embeddings.</p>
        </div>
        <button className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground hover:opacity-90">
          <Rocket className="h-4 w-4" /> Deploy new version
        </button>
      </div>

      <section className="rounded-lg border border-border bg-card">
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <h3 className="flex items-center gap-2 font-display text-base"><Cpu className="h-4 w-4 text-gold" /> Inference endpoints</h3>
          <span className="text-[11px] text-muted-foreground">Self-hosted · India region</span>
        </div>
        <ul className="divide-y divide-border">
          {MODELS.map((m) => (
            <li key={m.name} className="grid grid-cols-[1.4fr_1fr_auto] items-center gap-3 px-5 py-3">
              <div>
                <div className="font-medium">{m.name}</div>
                <div className="text-[11px] text-muted-foreground">{m.role}</div>
              </div>
              <div className="text-[12px] text-muted-foreground">
                Traffic <span className="ml-1 text-foreground">{m.traffic}%</span> · p95 {m.latency}
              </div>
              <div className="flex items-center gap-1">
                <span
                  className={
                    "rounded-sm border px-1.5 py-px text-[10px] uppercase tracking-wider " +
                    (m.canary ? "border-amber-500/40 text-amber-700" : "border-emerald-500/40 text-emerald-700")
                  }
                >
                  {m.state}
                </span>
                <button title="Adjust routing" className="grid h-7 w-7 place-items-center rounded-md border border-border text-muted-foreground hover:bg-muted hover:text-foreground">
                  <Sliders className="h-3.5 w-3.5" />
                </button>
                <button title="Rollback" className="grid h-7 w-7 place-items-center rounded-md border border-border text-muted-foreground hover:bg-muted hover:text-foreground">
                  <Undo2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section className="mt-5 rounded-lg border border-border bg-card">
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <h3 className="flex items-center gap-2 font-display text-base"><GitBranch className="h-4 w-4 text-gold" /> RAG pipelines & prompts</h3>
        </div>
        <ul className="divide-y divide-border">
          {PIPELINES.map((p) => (
            <li key={p.name} className="flex items-center gap-3 px-5 py-3 text-sm">
              <span className="flex-1 font-medium">{p.name}</span>
              <span className="text-[11px] text-muted-foreground">{p.chunks}</span>
              <span className="text-[11px] text-muted-foreground">refreshed {p.refreshed}</span>
              <button className="rounded-md border border-border px-2 py-1 text-[11px] hover:bg-muted">Reindex</button>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
