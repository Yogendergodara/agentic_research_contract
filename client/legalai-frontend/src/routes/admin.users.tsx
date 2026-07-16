import { createFileRoute } from "@tanstack/react-router";
import { Search, KeyRound, LogOut, ShieldOff, Clock } from "lucide-react";

export const Route = createFileRoute("/admin/users")({
  head: () => ({ meta: [{ title: "Users — Platform Console" }] }),
  component: PlatformUsers,
});

const USERS = [
  { name: "Aarav Sharma", email: "aarav@khaitan.co", org: "Khaitan & Co.", role: "Org Admin", status: "Active", last: "2 min ago" },
  { name: "Priya Iyer", email: "priya@khaitan.co", org: "Khaitan & Co.", role: "Manager", status: "Active", last: "18 min ago" },
  { name: "Rohan Kapoor", email: "rohan@khaitan.co", org: "Khaitan & Co.", role: "Reviewer", status: "Active", last: "1 hr ago" },
  { name: "Devika Nair", email: "devika@trilegal.com", org: "Trilegal", role: "Contributor", status: "Suspended", last: "12d ago" },
  { name: "Ishaan Verma", email: "ishaan@razorpay.com", org: "Razorpay Compliance", role: "Manager", status: "Active", last: "5 hr ago" },
  { name: "Sanya Bose", email: "sanya@gmail.com", org: "—", role: "Pro", status: "Active", last: "yesterday" },
  { name: "Karan Mehta", email: "karan@gmail.com", org: "—", role: "Free", status: "Active", last: "3d ago" },
];

function PlatformUsers() {
  return (
    <div className="px-8 py-7">
      <div className="mb-5 flex items-center justify-between">
        <div>
          <h2 className="font-display text-xl">Platform Users</h2>
          <p className="text-[12px] text-muted-foreground">Search and manage every user across tenants and individual plans. Customer data is not exposed here.</p>
        </div>
        <label className="flex w-[320px] items-center gap-2 rounded-md border border-border bg-card px-3 py-2 text-[12px]">
          <Search className="h-3.5 w-3.5 text-muted-foreground" />
          <input placeholder="Search by email, org, or user id…" className="flex-1 bg-transparent text-sm focus:outline-none" />
        </label>
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <table className="w-full text-left text-[12.5px]">
          <thead className="bg-muted/40 text-[10px] uppercase tracking-wider text-muted-foreground">
            <tr>
              <th className="px-4 py-3 font-medium">User</th>
              <th className="px-3 py-3 font-medium">Organization</th>
              <th className="px-3 py-3 font-medium">Role</th>
              <th className="px-3 py-3 font-medium">Last active</th>
              <th className="px-3 py-3 font-medium">Status</th>
              <th className="px-3 py-3 text-right font-medium">Actions</th>
            </tr>
          </thead>
          <tbody>
            {USERS.map((u, i) => (
              <tr key={u.email} className={i % 2 ? "bg-muted/20" : ""}>
                <td className="px-4 py-3">
                  <div className="font-medium">{u.name}</div>
                  <div className="text-[11px] text-muted-foreground">{u.email}</div>
                </td>
                <td className="px-3 py-3 text-muted-foreground">{u.org}</td>
                <td className="px-3 py-3">
                  <span className="rounded-sm border border-border px-1.5 py-px text-[10px] uppercase tracking-wider text-muted-foreground">{u.role}</span>
                </td>
                <td className="px-3 py-3 text-muted-foreground"><Clock className="mr-1 inline h-3 w-3" />{u.last}</td>
                <td className="px-3 py-3 text-[11px]">
                  <span className={u.status === "Active" ? "text-emerald-700" : "text-red-700"}>{u.status}</span>
                </td>
                <td className="px-3 py-3 text-right">
                  <div className="inline-flex gap-1">
                    <button title="Reset password" className="grid h-7 w-7 place-items-center rounded-md border border-border text-muted-foreground hover:bg-muted hover:text-foreground">
                      <KeyRound className="h-3.5 w-3.5" />
                    </button>
                    <button title="Force logout" className="grid h-7 w-7 place-items-center rounded-md border border-border text-muted-foreground hover:bg-muted hover:text-foreground">
                      <LogOut className="h-3.5 w-3.5" />
                    </button>
                    <button title="Deactivate" className="grid h-7 w-7 place-items-center rounded-md border border-border text-red-600 hover:bg-muted">
                      <ShieldOff className="h-3.5 w-3.5" />
                    </button>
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
