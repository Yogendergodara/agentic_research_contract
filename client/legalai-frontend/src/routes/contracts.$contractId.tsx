import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import {
  ChevronLeft, AlertTriangle, ListChecks, FileText, Sparkles,
  Check, X, BookOpen, MessageSquare, Loader2, AlertCircle,
} from "lucide-react";
import { reviewContract, redlineContract, type ContractReviewResult, type Redline } from "@/lib/api/contracts";
import { getDocumentMetadata, type DocumentMeta } from "@/lib/api/documents";
import { exportDocx } from "@/lib/export-memo";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/contracts/$contractId")({
  head: () => ({ meta: [{ title: "Contract Review — Nyaya AI" }] }),
  component: ContractReview,
});

type Panel = "Risk" | "Redlines" | "Missing" | "Obligations" | "Playbook";
const PANELS: { id: Panel; icon: typeof FileText }[] = [
  { id: "Risk", icon: AlertTriangle },
  { id: "Redlines", icon: MessageSquare },
  { id: "Missing", icon: FileText },
  { id: "Obligations", icon: ListChecks },
  { id: "Playbook", icon: BookOpen },
];

function ContractReview() {
  const { contractId } = Route.useParams();
  const navigate = useNavigate();
  const [panel, setPanel] = useState<Panel>("Redlines");
  const [accepted, setAccepted] = useState<Record<string, "accept" | "reject" | undefined>>({});
  const [exporting, setExporting] = useState(false);

  const [meta, setMeta] = useState<DocumentMeta | null>(null);
  const [review, setReview] = useState<ContractReviewResult | null>(null);
  const [redlines, setRedlines] = useState<Redline[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const [metaRes, reviewRes, redlineRes] = await Promise.all([
          getDocumentMetadata(contractId),
          reviewContract(contractId),
          redlineContract(contractId),
        ]);
        if (cancelled) return;
        setMeta(metaRes);
        setReview(reviewRes);
        setRedlines(redlineRes.redlines ?? []);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load review.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => { cancelled = true; };
  }, [contractId]);

  const riskScore = review
    ? Math.round(
        review.risks.reduce((sum, r) => sum + (r.level === "High" ? 80 : r.level === "Medium" ? 50 : 20), 0) /
          Math.max(review.risks.length, 1),
      )
    : 0;
  const riskLabel = riskScore >= 65 ? "High" : riskScore >= 40 ? "Medium" : "Low";
  const riskClass = riskScore >= 65 ? "bg-red-500" : riskScore >= 40 ? "bg-amber-500" : "bg-emerald-500";
  const riskBadge = riskScore >= 65 ? "bg-red-500/15 text-red-700" : riskScore >= 40 ? "bg-amber-500/15 text-amber-700" : "bg-emerald-500/15 text-emerald-700";

  async function handleExportDocx() {
    if (!review) return;
    setExporting(true);
    try {
      const lines = [
        review.summary ? `# Summary\n\n${review.summary}\n` : "",
        review.risks.length ? `## Risks\n\n${review.risks.map((r) => `- **${r.kind}** (${r.level}): ${r.note}`).join("\n")}\n` : "",
        redlines.length ? `## Redlines\n\n${redlines.map((r) => `### ${r.clause}\n${r.issue}\n\n**Suggestion:** ${r.suggestion}`).join("\n\n")}\n` : "",
      ].filter(Boolean).join("\n");
      await exportDocx({ title: meta?.name ?? "Contract review", content: lines });
    } finally {
      setExporting(false);
    }
  }

  function handleDraftCounterProposal() {
    navigate({
      to: "/research",
      search: {
        q: `Draft a counter-proposal for contract "${meta?.name ?? contractId}" based on the identified redlines and negotiation playbook.`,
      } as never,
    });
  }

  return (
    <div className="flex h-[calc(100dvh-2.5rem)] md:h-[calc(100vh-3.5rem)]">
      {/* LEFT — document / loading */}
      <section className="flex min-w-0 flex-1 flex-col border-r border-border">
        <header className="flex items-center justify-between gap-3 border-b border-border px-6 py-3">
          <div className="flex min-w-0 items-center gap-3 text-sm">
            <Link to="/contracts" className="text-muted-foreground hover:text-foreground">
              <ChevronLeft className="h-4 w-4" />
            </Link>
            <div className="min-w-0">
              <p className="truncate font-display text-base">{meta?.name ?? contractId}</p>
              <p className="truncate text-[11px] text-muted-foreground">
                {loading ? "Loading…" : meta?.uploadedAt ? `Uploaded ${new Date(meta.uploadedAt).toLocaleDateString()}` : "Contract review"}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setPanel("Redlines")}
              className={cn(
                "rounded-md border px-2.5 py-1 text-xs hover:border-gold/40",
                panel === "Redlines" && "border-gold/60 bg-gold/10",
              )}
            >
              Track changes
            </button>
            <button
              type="button"
              onClick={() => void handleExportDocx()}
              disabled={exporting || !review}
              className="rounded-md bg-primary px-3 py-1 text-xs text-primary-foreground hover:opacity-90 disabled:opacity-50"
            >
              {exporting ? "Exporting…" : "Export DOCX"}
            </button>
          </div>
        </header>

        <div className="flex-1 overflow-y-auto">
          {loading ? (
            <div className="flex h-full flex-col items-center justify-center gap-4 text-muted-foreground">
              <Loader2 className="h-8 w-8 animate-spin text-gold" />
              <div className="text-center">
                <p className="font-medium text-foreground">Analysing contract…</p>
                <p className="mt-1 text-sm">AI is reviewing risks, redlines and obligations</p>
              </div>
            </div>
          ) : error ? (
            <div className="flex h-full flex-col items-center justify-center gap-3 px-8 text-center">
              <AlertCircle className="h-8 w-8 text-red-500" />
              <p className="font-medium text-foreground">Review failed</p>
              <p className="text-sm text-muted-foreground">{error}</p>
              <Link to="/contracts" className="mt-2 text-sm text-gold hover:underline">Back to contracts</Link>
            </div>
          ) : (
            <div className="mx-auto max-w-3xl px-8 py-8">
              {review?.summary && (
                <div className="mb-6 rounded-lg border border-gold/30 bg-gold/5 p-4">
                  <div className="mb-2 flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-gold">
                    <Sparkles className="h-3 w-3" /> AI Summary
                  </div>
                  <p className="text-[14px] leading-relaxed text-foreground/90">{review.summary}</p>
                </div>
              )}
              <p className="font-display text-xl text-foreground">{meta?.name}</p>
              <p className="mt-2 text-sm text-muted-foreground">
                Document ID: <span className="font-mono text-foreground/80">{contractId}</span>
              </p>
              {review && !review.summary && (
                <p className="mt-4 text-sm text-muted-foreground">
                  Review complete — see the AI panel on the right for risks, redlines and obligations.
                </p>
              )}
            </div>
          )}
        </div>
      </section>

      {/* RIGHT — AI panel */}
      <aside className="hidden w-[420px] shrink-0 flex-col bg-card/40 lg:flex">
        <div className="border-b border-border px-5 py-4">
          <div className="text-[10px] uppercase tracking-[0.22em] text-muted-foreground">AI Review</div>
          {loading ? (
            <div className="mt-2 flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin text-gold" /> Running analysis…
            </div>
          ) : (
            <>
              <div className="mt-1 flex items-baseline gap-3">
                <span className="font-display text-4xl text-foreground">{riskScore}</span>
                <span className={cn("rounded-sm px-1.5 py-px text-[10px] font-semibold uppercase tracking-wider", riskBadge)}>
                  {riskLabel} risk
                </span>
              </div>
              <div className="mt-2 h-1.5 w-full rounded-full bg-muted">
                <div className={cn("h-full rounded-full transition-all", riskClass)} style={{ width: `${riskScore}%` }} />
              </div>
            </>
          )}
        </div>

        <div className="flex flex-wrap gap-1 border-b border-border px-3 py-2">
          {PANELS.map((p) => {
            const Icon = p.icon;
            const active = panel === p.id;
            return (
              <button key={p.id} onClick={() => setPanel(p.id)} className={cn(
                "flex items-center gap-1.5 rounded-md px-2 py-1 text-[11px] uppercase tracking-wider",
                active ? "bg-gold/15 text-foreground ring-1 ring-gold/30" : "text-muted-foreground hover:bg-accent",
              )}>
                <Icon className={cn("h-3 w-3", active && "text-gold")} /> {p.id}
              </button>
            );
          })}
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4">
          {loading ? (
            <div className="flex flex-col items-center gap-3 pt-8 text-center text-muted-foreground">
              <Loader2 className="h-6 w-6 animate-spin text-gold" />
              <p className="text-sm">Analysing…</p>
            </div>
          ) : error ? (
            <p className="pt-4 text-center text-sm text-muted-foreground">Review data unavailable.</p>
          ) : (
            <>
              {panel === "Risk" && review && (
                <div className="space-y-3 text-sm">
                  {review.risks.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No risks identified.</p>
                  ) : review.risks.map((r, i) => (
                    <RiskBar key={i} label={`${r.kind} — ${r.note}`} value={r.level === "High" ? 80 : r.level === "Medium" ? 50 : 20} />
                  ))}
                </div>
              )}

              {panel === "Redlines" && (
                <ul className="space-y-3">
                  {redlines.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No redlines generated.</p>
                  ) : redlines.map((r) => {
                    const state = accepted[r.id];
                    return (
                      <li key={r.id} className="rounded-md border border-border bg-background p-3">
                        <div className="flex items-start justify-between gap-2">
                          <p className="text-[12.5px] font-medium">{r.clause}</p>
                          <span className={cn(
                            "rounded-sm px-1.5 py-px text-[9px] uppercase tracking-wider",
                            r.severity === "High" ? "bg-red-500/15 text-red-700" : r.severity === "Medium" ? "bg-amber-500/15 text-amber-700" : "bg-emerald-500/15 text-emerald-700",
                          )}>{r.severity}</span>
                        </div>
                        <p className="mt-1.5 text-[12px] text-muted-foreground">{r.issue}</p>
                        <div className="mt-2 rounded-md border-l-2 border-gold/60 bg-gold/5 px-2 py-1.5 text-[12px] text-foreground/90">
                          <span className="font-medium text-gold">Suggest:</span> {r.suggestion}
                        </div>
                        <div className="mt-2 flex items-center justify-between text-[11px]">
                          <span className="text-muted-foreground">{r.playbook ?? ""}</span>
                          <div className="flex items-center gap-1">
                            <button
                              onClick={() => setAccepted((s) => ({ ...s, [r.id]: "accept" }))}
                              className={cn("flex items-center gap-1 rounded-md border px-1.5 py-0.5", state === "accept" ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-700" : "border-border hover:border-emerald-500/40")}>
                              <Check className="h-3 w-3" /> Accept
                            </button>
                            <button
                              onClick={() => setAccepted((s) => ({ ...s, [r.id]: "reject" }))}
                              className={cn("flex items-center gap-1 rounded-md border px-1.5 py-0.5", state === "reject" ? "border-red-500/40 bg-red-500/10 text-red-700" : "border-border hover:border-red-500/40")}>
                              <X className="h-3 w-3" /> Reject
                            </button>
                          </div>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}

              {panel === "Missing" && (
                <ul className="space-y-2">
                  {(review?.missingClauses ?? []).length === 0 ? (
                    <p className="text-sm text-muted-foreground">No missing clauses detected.</p>
                  ) : (review?.missingClauses ?? []).map((c) => (
                    <li key={c} className="flex items-center justify-between rounded-md border border-border bg-background p-3 text-sm">
                      <span>{c}</span>
                      <button
                        type="button"
                        onClick={() => navigate({ to: "/templates" })}
                        className="text-[11px] text-gold hover:underline"
                      >
                        Insert template →
                      </button>
                    </li>
                  ))}
                </ul>
              )}

              {panel === "Obligations" && (
                <ul className="space-y-2">
                  {(review?.risks ?? []).length === 0 ? (
                    <p className="text-sm text-muted-foreground">No obligations extracted.</p>
                  ) : (review?.risks ?? []).map((o, i) => (
                    <li key={i} className="rounded-md border border-border bg-background p-3">
                      <p className="text-[12.5px] font-medium">{o.note}</p>
                      <p className="mt-0.5 text-[11px] text-muted-foreground">{o.kind} · {o.level}</p>
                    </li>
                  ))}
                </ul>
              )}

              {panel === "Playbook" && (
                <div className="space-y-3 text-sm">
                  <p className="text-muted-foreground">Negotiation playbook</p>
                  <ul className="space-y-1.5">
                    <li className="rounded-md border border-border bg-background p-2.5"><b>Opening position:</b> Mutual indemnities with carve-outs for IP, confidentiality, data breach.</li>
                    <li className="rounded-md border border-border bg-background p-2.5"><b>Fallback:</b> Super-cap of 2× fees for carved-out items.</li>
                    <li className="rounded-md border border-border bg-background p-2.5"><b>Walk-away:</b> Single-sided indemnity with capped damages on confidentiality.</li>
                  </ul>
                  <button
                    type="button"
                    onClick={handleDraftCounterProposal}
                    className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-xs text-primary-foreground hover:opacity-90"
                  >
                    <Sparkles className="h-3.5 w-3.5" /> Draft counter-proposal
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      </aside>
    </div>
  );
}

function RiskBar({ label, value }: { label: string; value: number }) {
  const color = value > 65 ? "bg-red-500" : value > 40 ? "bg-amber-500" : "bg-emerald-500";
  return (
    <div>
      <div className="flex items-center justify-between text-[12px]">
        <span className="line-clamp-2">{label}</span>
        <span className="ml-2 shrink-0 font-mono text-[11px] text-muted-foreground">{value}</span>
      </div>
      <div className="mt-1 h-1.5 rounded-full bg-muted">
        <div className={cn("h-full rounded-full", color)} style={{ width: `${value}%` }} />
      </div>
    </div>
  );
}
