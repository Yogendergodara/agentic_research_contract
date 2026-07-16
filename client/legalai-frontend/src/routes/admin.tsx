import { createFileRoute, Outlet, Link, useRouterState } from "@tanstack/react-router";
import { Crown } from "lucide-react";
import { useRole, can, LockedFeature } from "@/lib/rbac";

export const Route = createFileRoute("/admin")({
  head: () => ({ meta: [{ title: "Platform Console — Nyaya AI" }] }),
  component: AdminLayout,
});

const TABS: { to: string; label: string }[] = [
  { to: "/admin", label: "Dashboard" },
  { to: "/admin/organizations", label: "Organizations" },
  { to: "/admin/licenses", label: "Licenses" },
  { to: "/admin/users", label: "Users" },
  { to: "/admin/models", label: "AI Models" },
  { to: "/admin/agents", label: "AI Agents" },
  { to: "/admin/corpus", label: "Legal Corpus" },
  { to: "/admin/infrastructure", label: "Infrastructure" },
  { to: "/admin/analytics", label: "Analytics" },
  { to: "/admin/audit", label: "Audit Logs" },
];

function AdminLayout() {
  const { role } = useRole();
  const pathname = useRouterState({ select: (s) => s.location.pathname });

  if (!can(role, "tenantMgmt"))
    return (
      <LockedFeature
        feature="tenantMgmt"
        title="Platform Console"
        description="The Platform Console is reserved for miniOrange platform operators — vendor administration only."
      />
    );

  return (
    <div className="flex min-h-[calc(100vh-3.5rem)] flex-col">
      <header className="border-b border-border bg-gradient-to-b from-gold/10 to-transparent px-8 py-6">
        <div className="flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded-md bg-gold/20 ring-1 ring-gold/40">
            <Crown className="h-5 w-5 text-gold" />
          </div>
          <div>
            <div className="text-[10px] uppercase tracking-[0.28em] text-gold">miniOrange · Platform Console</div>
            <h1 className="font-display text-2xl text-foreground">Vendor Administration</h1>
            <p className="text-[12px] text-muted-foreground">SaaS platform, AI infrastructure, tenants & licenses — separated from customer workspace.</p>
          </div>
        </div>
        <nav className="-mb-px mt-5 flex flex-wrap gap-1 overflow-x-auto">
          {TABS.map((t) => {
            const active = t.to === "/admin" ? pathname === "/admin" : pathname.startsWith(t.to);
            return (
              <Link
                key={t.to}
                to={t.to}
                className={
                  "rounded-md px-3 py-1.5 text-[12px] font-medium transition-colors " +
                  (active
                    ? "bg-gold/15 text-gold ring-1 ring-gold/40"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground")
                }
              >
                {t.label}
              </Link>
            );
          })}
        </nav>
      </header>
      <div className="flex-1">
        <Outlet />
      </div>
    </div>
  );
}
