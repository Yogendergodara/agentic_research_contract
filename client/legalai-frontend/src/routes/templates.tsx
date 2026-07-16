import { createFileRoute } from "@tanstack/react-router";
import { useState } from "react";
import { FileSignature } from "lucide-react";
import { PageFrame } from "./history";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/templates")({
  head: () => ({ meta: [{ title: "Templates — Nyaya AI" }] }),
  component: Templates,
});

const CATEGORIES = ["All", "NDA", "Employment", "SaaS", "DPA", "Privacy", "M&A", "Litigation", "Notices"] as const;

import { CreateItemButton, useStoredItems } from "@/components/create-item-dialog";

const STORAGE_KEY = "lx_templates";

function Templates() {
  const [cat, setCat] = useState<(typeof CATEGORIES)[number]>("All");
  const { items, refresh } = useStoredItems(STORAGE_KEY);

  return (
    <PageFrame
      title="Templates"
      subtitle="Firm-approved clause libraries and document templates ready for use."
      action={<CreateItemButton storageKey={STORAGE_KEY} itemLabel="Template" onCreated={refresh} />}
    >
      <div className="mb-5 flex flex-wrap gap-1.5">
        {CATEGORIES.map((c) => (
          <button
            key={c}
            onClick={() => setCat(c)}
            className={cn(
              "rounded-full border px-3.5 py-1 text-xs transition",
              cat === c
                ? "border-gold/60 bg-gold/10 text-foreground"
                : "border-border bg-card text-muted-foreground hover:border-gold/40",
            )}
          >
            {c}
          </button>
        ))}
      </div>

      {items.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-20 text-center">
          <div className="grid h-12 w-12 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
            <FileSignature className="h-6 w-6 text-gold" />
          </div>
          <p className="mt-4 font-display text-lg text-foreground">No templates yet</p>
          <p className="mt-1 text-sm text-muted-foreground">
            Upload or create firm-approved document templates to reuse across matters.
          </p>
          <div className="mt-5">
            <CreateItemButton storageKey={STORAGE_KEY} itemLabel="Template" buttonLabel="Create template" onCreated={refresh} />
          </div>
        </div>
      ) : (
        <div className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-card">
          {items
            .filter((item) => cat === "All" || item.name.toLowerCase().includes(cat.toLowerCase()))
            .map((item) => (
              <div key={item.id} className="flex items-center gap-3 px-4 py-3">
                <FileSignature className="h-4 w-4 text-gold" />
                <span className="text-sm text-foreground">{item.name}</span>
                <span className="ml-auto text-[11px] text-muted-foreground">{new Date(item.createdAt).toLocaleDateString()}</span>
              </div>
            ))}
        </div>
      )}
    </PageFrame>
  );
}
