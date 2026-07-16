import { createFileRoute } from "@tanstack/react-router";
import { KeyRound, Plus, Calendar, Flag } from "lucide-react";

export const Route = createFileRoute("/admin/licenses")({
  head: () => ({ meta: [{ title: "Licenses — Platform Console" }] }),
  component: Licenses,
});

const PLANS = [
  { name: "Free", price: "₹0", seats: "1", features: ["Legal Research (limited)", "Judgment Analysis", "Citations"], color: "muted" },
  { name: "Pro", price: "₹1,499 /mo", seats: "1", features: ["+ Drafting", "+ Deep Research", "+ Uploads"], color: "gold" },
  { name: "Enterprise", price: "₹6,999 /seat/mo", seats: "5+", features: ["+ Knowledge Bases", "+ Matters", "+ Optional Agents"], color: "gold" },
  { name: "Enterprise Custom", price: "Custom", seats: "25+", features: ["+ Agents", "+ Workflows", "+ SSO/SAML", "+ Dedicated GPU"], color: "gold" },
];

const ASSIGNMENTS = [
  { org: "Khaitan & Co.", plan: "Enterprise Custom", seats: 184, used: 162, expires: "2026-11-30", trial: false },
  { org: "Apollo Hospitals — Legal", plan: "Enterprise", seats: 27, used: 14, expires: "2026-07-10", trial: true },
  { org: "Razorpay Compliance", plan: "Enterprise", seats: 38, used: 31, expires: "2027-03-01", trial: false },
  { org: "ICICI Bank — Legal", plan: "Enterprise Custom", seats: 240, used: 201, expires: "2027-01-15", trial: false },
];

function Licenses() {
  return (
    <div className="px-8 py-7">
      <div className="mb-5 flex items-center justify-between">
        <div>
          <h2 className="font-display text-xl">License Management</h2>
          <p className="text-[12px] text-muted-foreground">Plans, seat allocation, trials, renewals, feature flags.</p>
        </div>
        <button className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground hover:opacity-90">
          <Plus className="h-4 w-4" /> Issue license
        </button>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {PLANS.map((p) => (
          <article key={p.name} className="rounded-lg border border-border bg-card p-4">
            <div className="flex items-center justify-between">
              <h3 className="font-display text-base">{p.name}</h3>
              <KeyRound className="h-4 w-4 text-gold" />
            </div>
            <div className="mt-2 text-xl font-semibold">{p.price}</div>
            <div className="text-[11px] text-muted-foreground">{p.seats} seats</div>
            <ul className="mt-3 space-y-1 text-[12px] text-foreground/85">
              {p.features.map((f) => <li key={f}>· {f}</li>)}
            </ul>
            <div className="mt-4 flex gap-2">
              <button className="flex-1 rounded-md border border-border px-2 py-1.5 text-[11px] hover:bg-muted">Edit flags</button>
              <button className="flex-1 rounded-md border border-border px-2 py-1.5 text-[11px] hover:bg-muted">Pricing</button>
            </div>
          </article>
        ))}
      </div>

      <section className="mt-7 rounded-lg border border-border bg-card">
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <h3 className="flex items-center gap-2 font-display text-base"><Flag className="h-4 w-4 text-gold" /> Active assignments</h3>
          <span className="text-[11px] text-muted-foreground">{ASSIGNMENTS.length} organizations</span>
        </div>
        <table className="w-full text-left text-[12.5px]">
          <thead className="bg-muted/30 text-[10px] uppercase tracking-wider text-muted-foreground">
            <tr>
              <th className="px-5 py-3 font-medium">Organization</th>
              <th className="px-3 py-3 font-medium">Plan</th>
              <th className="px-3 py-3 font-medium">Seats</th>
              <th className="px-3 py-3 font-medium">Expires</th>
              <th className="px-3 py-3 text-right font-medium">Actions</th>
            </tr>
          </thead>
          <tbody>
            {ASSIGNMENTS.map((a, i) => (
              <tr key={a.org} className={i % 2 ? "bg-muted/20" : ""}>
                <td className="px-5 py-3 font-medium">{a.org}</td>
                <td className="px-3 py-3">
                  <span className="rounded-sm border border-gold/40 px-1.5 py-px text-[10px] uppercase tracking-wider text-gold">{a.plan}</span>
                  {a.trial && <span className="ml-1.5 text-[10px] uppercase tracking-wider text-amber-700">Trial</span>}
                </td>
                <td className="px-3 py-3 text-muted-foreground">{a.used} / {a.seats}</td>
                <td className="px-3 py-3 text-muted-foreground"><Calendar className="mr-1 inline h-3 w-3" />{a.expires}</td>
                <td className="px-3 py-3 text-right">
                  <button className="rounded-md border border-border px-2 py-1 text-[11px] hover:bg-muted">Renew</button>
                  <button className="ml-1 rounded-md border border-border px-2 py-1 text-[11px] hover:bg-muted">Adjust seats</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
