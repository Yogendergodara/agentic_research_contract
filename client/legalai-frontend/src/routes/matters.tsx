import { createFileRoute, Outlet, useRouterState } from "@tanstack/react-router";
import { Briefcase } from "lucide-react";
import { PageFrame } from "./history";
import { useRole, can, LockedFeature } from "@/lib/rbac";
import { CreateItemButton, useStoredItems } from "@/components/create-item-dialog";

export const Route = createFileRoute("/matters")({
  head: () => ({ meta: [{ title: "Matters — Nyaya AI" }] }),
  component: MattersLayout,
});

const STORAGE_KEY = "lx_matters";

function MattersLayout() {
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const { role } = useRole();
  const { items, refresh } = useStoredItems(STORAGE_KEY);

  if (!can(role, "matters"))
    return <LockedFeature feature="matters" title="Matters" description="Litigation, advisory and transactional matter management." />;
  if (pathname !== "/matters") return <Outlet />;

  return (
    <PageFrame
      title="Matters"
      subtitle="Litigation, advisory and transactional matters with hearings, timelines, tasks and AI insights."
      action={<CreateItemButton storageKey={STORAGE_KEY} itemLabel="Matter" onCreated={refresh} />}
    >
      {items.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-20 text-center">
          <div className="grid h-12 w-12 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
            <Briefcase className="h-6 w-6 text-gold" />
          </div>
          <p className="mt-4 font-display text-lg text-foreground">No matters yet</p>
          <p className="mt-1 text-sm text-muted-foreground">
            Create your first matter to track hearings, documents and tasks.
          </p>
          <div className="mt-5">
            <CreateItemButton storageKey={STORAGE_KEY} itemLabel="Matter" onCreated={refresh} />
          </div>
        </div>
      ) : (
        <div className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-card">
          {items.map((item) => (
            <div key={item.id} className="flex items-center gap-3 px-4 py-3">
              <Briefcase className="h-4 w-4 text-gold" />
              <span className="text-sm text-foreground">{item.name}</span>
              <span className="ml-auto text-[11px] text-muted-foreground">{new Date(item.createdAt).toLocaleDateString()}</span>
            </div>
          ))}
        </div>
      )}
    </PageFrame>
  );
}
