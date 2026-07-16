import { createFileRoute } from "@tanstack/react-router";
import { Building2, Plus, Pause, Trash2, EyeOff, KeyRound } from "lucide-react";

export const Route = createFileRoute("/admin/organizations")({
  head: () => ({ meta: [{ title: "Organizations — Platform Console" }] }),
  component: Organizations,
});

const TENANTS = [
  { name: "Khaitan & Co.", plan: "Enterprise", seats: 184, used: 162, status: "Active", region: "IN" },
  { name: "Trilegal", plan: "Enterprise", seats: 92, used: 88, status: "Active", region: "IN" },
  { name: "ICICI Bank — Legal", plan: "Enterprise", seats: 240, used: 201, status: "Active", region: "IN" },
  { name: "Razorpay Compliance", plan: "Enterprise", seats: 38, used: 31, status: "Active", region: "IN" },
  { name: "Apollo Hospitals — Legal", plan: "Enterprise", seats: 27, used: 14, status: "Trial", region: "IN" },
  { name: "Cyril Amarchand", plan: "Enterprise", seats: 310, used: 287, status: "Active", region: "IN" },
  { name: "AZB & Partners", plan: "Enterprise", seats: 140, used: 119, status: "Suspended", region: "IN" },
];

function Organizations() {
  return (
    <div className="px-8 py-7">
      <div className="mb-5 flex items-center justify-between">
        <div>
          <h2 className="font-display text-xl">Organizations</h2>
          <p className="text-[12px] text-muted-foreground">Create, suspend, license, and audit tenants on the platform.</p>
        </div>
        <button className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground hover:opacity-90">
          <Plus className="h-4 w-4" /> Create organization
        </button>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <table className="w-full text-left text-[12.5px]">
          <thead className="bg-muted/40 text-[10px] uppercase tracking-wider text-muted-foreground">
            <tr>
              <th className="px-4 py-3 font-medium">Organization</th>
              <th className="px-3 py-3 font-medium">Plan</th>
              <th className="px-3 py-3 font-medium">Seats</th>
              <th className="px-3 py-3 font-medium">Region</th>
              <th className="px-3 py-3 font-medium">Status</th>
              <th className="px-3 py-3 text-right font-medium">Actions</th>
            </tr>
          </thead>
          <tbody>
            {TENANTS.map((t, i) => (
              <tr key={t.name} className={i % 2 ? "bg-muted/20" : ""}>
                <td className="px-4 py-3">
                  <div className="flex items-center gap-2">
                    <Building2 className="h-4 w-4 text-gold" />
                    <span className="font-medium">{t.name}</span>
                  </div>
                </td>
                <td className="px-3 py-3">
                  <span className="rounded-sm border border-gold/40 px-1.5 py-px text-[10px] uppercase tracking-wider text-gold">{t.plan}</span>
                </td>
                <td className="px-3 py-3 text-muted-foreground">{t.used} / {t.seats}</td>
                <td className="px-3 py-3 text-muted-foreground">{t.region}</td>
                <td className="px-3 py-3">
                  <span
                    className={
                      "text-[11px] " +
                      (t.status === "Active" ? "text-emerald-700" : t.status === "Trial" ? "text-amber-700" : "text-red-700")
                    }
                  >
                    {t.status}
                  </span>
                </td>
                <td className="px-3 py-3 text-right">
                  <div className="inline-flex gap-1">
                    <IconBtn icon={KeyRound} label="Assign license" />
                    <IconBtn icon={EyeOff} label="Impersonate (audited)" />
                    <IconBtn icon={Pause} label="Suspend" />
                    <IconBtn icon={Trash2} label="Delete" danger />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function IconBtn({ icon: Icon, label, danger }: { icon: typeof KeyRound; label: string; danger?: boolean }) {
  return (
    <button
      title={label}
      aria-label={label}
      className={
        "grid h-7 w-7 place-items-center rounded-md border border-border hover:bg-muted " +
        (danger ? "text-red-600 hover:text-red-700" : "text-muted-foreground hover:text-foreground")
      }
    >
      <Icon className="h-3.5 w-3.5" />
    </button>
  );
}
