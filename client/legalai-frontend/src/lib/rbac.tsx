import { createContext, useContext, type ReactNode } from "react";
import { Lock, Sparkles } from "lucide-react";
import { Link } from "@tanstack/react-router";
import { useAuth } from "@/lib/auth";

export type Role =
  | "free"
  | "pro"
  | "contributor"
  | "reviewer"
  | "manager"
  | "orgAdmin"
  | "superAdmin";

export type Feature =
  | "research"
  | "drafting"
  | "contracts"
  | "judgments"
  | "citations"
  | "deepResearch"
  | "uploads"
  | "knowledge"
  | "matters"
  | "projects"
  | "agents"
  | "workflows"
  | "regulatory"
  | "analytics"
  | "users"
  | "billing"
  | "sso"
  | "integrations"
  | "aiConfig"
  | "modelMgmt"
  | "tenantMgmt";

export const ROLES: { id: Role; name: string; tier: string; scope: string; persona: string }[] = [
  { id: "free", name: "Free User", tier: "Free", scope: "Individual", persona: "Trial / casual" },
  { id: "pro", name: "Pro User", tier: "Pro", scope: "Individual", persona: "Lawyer · CA · CS" },
  { id: "contributor", name: "Contributor", tier: "Enterprise", scope: "Team member", persona: "Associate · Compliance" },
  { id: "reviewer", name: "Reviewer", tier: "Enterprise", scope: "Approver", persona: "Senior counsel" },
  { id: "manager", name: "Legal Manager", tier: "Enterprise", scope: "Department", persona: "Practice head" },
  { id: "orgAdmin", name: "Organization Admin", tier: "Enterprise Custom", scope: "Tenant", persona: "GC · CIO · IT Admin" },
  { id: "superAdmin", name: "Super Admin", tier: "Platform", scope: "miniOrange", persona: "Platform operator" },
];

// Permission matrix: true = allowed, "limited" or "basic" = partial, false = locked
type Perm = boolean | "basic" | "limited" | "self" | "team" | "org" | "platform" | "optional";
const M: Record<Feature, Record<Role, Perm>> = {
  research:     { free: true,  pro: true,  contributor: true,  reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  drafting:     { free: false, pro: true,  contributor: true,  reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  // Contract review + policy knowledge base (review agent) — available on Free during platform rollout
  contracts:    { free: true,  pro: true,  contributor: true,  reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  judgments:    { free: true,  pro: true,  contributor: true,  reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  citations:    { free: true,  pro: true,  contributor: true,  reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  deepResearch: { free: false, pro: true,  contributor: true,  reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  uploads:      { free: true,  pro: true,  contributor: true,  reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  knowledge:    { free: true,  pro: true,  contributor: true,  reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  matters:      { free: false, pro: true,  contributor: true,  reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  projects:     { free: true,  pro: true,  contributor: true,  reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: true },
  agents:       { free: false, pro: false, contributor: false, reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  workflows:    { free: false, pro: false, contributor: false, reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  regulatory:   { free: false, pro: true,  contributor: true,  reviewer: true,  manager: true,  orgAdmin: true,  superAdmin: false },
  analytics:    { free: false, pro: "basic", contributor: "basic", reviewer: "team", manager: "team", orgAdmin: "org", superAdmin: "platform" },
  users:        { free: false, pro: false, contributor: false, reviewer: false, manager: false, orgAdmin: true,  superAdmin: true },
  billing:      { free: "self",pro: "self",contributor: false, reviewer: false, manager: false, orgAdmin: true,  superAdmin: true },
  sso:          { free: false, pro: false, contributor: false, reviewer: false, manager: false, orgAdmin: true,  superAdmin: true },
  integrations: { free: false, pro: false, contributor: false, reviewer: false, manager: false, orgAdmin: true,  superAdmin: true },
  aiConfig:     { free: false, pro: "basic", contributor: false, reviewer: false, manager: "limited", orgAdmin: "limited", superAdmin: true },
  modelMgmt:    { free: false, pro: false, contributor: false, reviewer: false, manager: false, orgAdmin: false, superAdmin: true },
  tenantMgmt:   { free: false, pro: false, contributor: false, reviewer: false, manager: false, orgAdmin: false, superAdmin: true },
};

export function can(role: Role, feature: Feature): boolean {
  const v = M[feature][role];
  return v !== false;
}
export function permLevel(role: Role, feature: Feature): Perm {
  return M[feature][role];
}
export const PERMISSION_MATRIX = M;

function licenseToRole(license: string | undefined): Role {
  if (license === "pro") return "pro";
  if (license === "enterprise" || license === "enterprise_custom") return "orgAdmin";
  return "free";
}

const RoleCtx = createContext<{ role: Role; setRole: (r: Role) => void }>({
  role: "free",
  setRole: () => {},
});

export function RoleProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  // Derive role directly from user so the first render always reflects the
  // correct role without a separate useState/useEffect cycle. This prevents
  // React 18 Strict Mode from restoring a stale "free" → "pro" transition
  // between mount cycles, which would cause an SSR hydration mismatch.
  const role = licenseToRole(user?.license);

  return <RoleCtx.Provider value={{ role, setRole: () => {} }}>{children}</RoleCtx.Provider>;
}

export function useRole() {
  return useContext(RoleCtx);
}

export function LockedFeature({
  feature,
  title,
  description,
}: {
  feature: Feature;
  title: string;
  description?: string;
}) {
  // Decide the required tier label based on who CAN use it
  const allowedRoles = ROLES.filter((r) => can(r.id, feature)).map((r) => r.tier);
  const requiredTier =
    allowedRoles.includes("Enterprise") ? "Enterprise" :
    allowedRoles.includes("Enterprise Custom") ? "Enterprise Custom" :
    allowedRoles.includes("Platform") ? "Platform" :
    allowedRoles.includes("Pro") ? "Pro" : "Higher tier";

  return (
    <div className="px-8 py-16">
      <div className="mx-auto max-w-2xl rounded-xl border border-border bg-card p-10 text-center shadow-elegant">
        <div className="mx-auto mb-5 grid h-14 w-14 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
          <Lock className="h-6 w-6 text-gold" />
        </div>
        <div className="mb-1 text-[10px] uppercase tracking-[0.28em] text-gold">{requiredTier} only</div>
        <h2 className="font-display text-2xl text-foreground">{title}</h2>
        {description && <p className="mt-2 text-sm text-muted-foreground">{description}</p>}
        <div className="mt-6 flex items-center justify-center gap-2">
          <Link
            to="/billing"
            className="inline-flex items-center gap-1.5 rounded-md bg-primary px-4 py-2 text-sm text-primary-foreground hover:opacity-90"
          >
            <Sparkles className="h-4 w-4" /> Upgrade plan
          </Link>
          <span className="text-[11px] text-muted-foreground">Your current role does not include this feature.</span>
        </div>
      </div>
    </div>
  );
}
