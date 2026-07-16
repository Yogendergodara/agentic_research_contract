import { createFileRoute } from "@tanstack/react-router";
import { BookOpen, RefreshCw, Upload, Calendar } from "lucide-react";

export const Route = createFileRoute("/admin/corpus")({
  head: () => ({ meta: [{ title: "Legal Corpus — Platform Console" }] }),
  component: Corpus,
});

const CORPUS = [
  { name: "Indian Acts (Central)", docs: "1,284", embeddings: "v2", refreshed: "12 hr ago", schedule: "Daily 02:00 IST" },
  { name: "Indian Acts (State)", docs: "6,910", embeddings: "v2", refreshed: "yesterday", schedule: "Weekly · Sun" },
  { name: "Supreme Court judgments", docs: "412,309", embeddings: "v2", refreshed: "6 hr ago", schedule: "Every 6 hr" },
  { name: "High Court judgments", docs: "1,842,118", embeddings: "v2", refreshed: "8 hr ago", schedule: "Every 12 hr" },
  { name: "RBI circulars & notifications", docs: "11,402", embeddings: "v2", refreshed: "yesterday", schedule: "Daily 04:00 IST" },
  { name: "SEBI notifications", docs: "7,180", embeddings: "v2", refreshed: "yesterday", schedule: "Daily 04:00 IST" },
  { name: "Income Tax circulars", docs: "5,219", embeddings: "v2", refreshed: "2 d ago", schedule: "Weekly · Mon" },
  { name: "DPDP & rules", docs: "84", embeddings: "v2", refreshed: "today", schedule: "Daily 03:00 IST" },
];

function Corpus() {
  return (
    <div className="px-8 py-7">
      <div className="mb-5 flex items-center justify-between">
        <div>
          <h2 className="font-display text-xl">Legal Corpus Management</h2>
          <p className="text-[12px] text-muted-foreground">Indian Acts, regulations, judgments, notifications and circulars — ingestion, indexing, and embedding refresh.</p>
        </div>
        <button className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground hover:opacity-90">
          <Upload className="h-4 w-4" /> Upload corpus
        </button>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <table className="w-full text-left text-[12.5px]">
          <thead className="bg-muted/40 text-[10px] uppercase tracking-wider text-muted-foreground">
            <tr>
              <th className="px-4 py-3 font-medium">Dataset</th>
              <th className="px-3 py-3 font-medium">Documents</th>
              <th className="px-3 py-3 font-medium">Embeddings</th>
              <th className="px-3 py-3 font-medium">Last refresh</th>
              <th className="px-3 py-3 font-medium">Schedule</th>
              <th className="px-3 py-3 text-right font-medium">Actions</th>
            </tr>
          </thead>
          <tbody>
            {CORPUS.map((c, i) => (
              <tr key={c.name} className={i % 2 ? "bg-muted/20" : ""}>
                <td className="px-4 py-3">
                  <div className="flex items-center gap-2">
                    <BookOpen className="h-4 w-4 text-gold" />
                    <span className="font-medium">{c.name}</span>
                  </div>
                </td>
                <td className="px-3 py-3 text-muted-foreground">{c.docs}</td>
                <td className="px-3 py-3 text-muted-foreground">{c.embeddings}</td>
                <td className="px-3 py-3 text-muted-foreground">{c.refreshed}</td>
                <td className="px-3 py-3 text-muted-foreground"><Calendar className="mr-1 inline h-3 w-3" />{c.schedule}</td>
                <td className="px-3 py-3 text-right">
                  <button className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-[11px] hover:bg-muted">
                    <RefreshCw className="h-3 w-3" /> Reindex
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
