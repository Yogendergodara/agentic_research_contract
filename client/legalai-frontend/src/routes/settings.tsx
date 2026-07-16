import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useState, useRef } from "react";
import {
  AlertTriangle, Loader2, User, Brain, Globe, Shield,
  Settings2, Building2, Fingerprint, Database, Webhook,
  Lock, Copy, Eye, EyeOff, Key, CheckCircle2, RefreshCw,
  Upload, ImageIcon, X,
} from "lucide-react";
import { PageFrame } from "./history";
import { useAuth } from "@/lib/auth";
import { useRole, can, type Role } from "@/lib/rbac";
import { updateMe, deleteMe } from "@/lib/api/auth";
import { uploadLogo, removeLogo } from "@/lib/api/organization";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from "@/components/ui/dialog";
import { toast } from "sonner";

export const Route = createFileRoute("/settings")({
  head: () => ({ meta: [{ title: "Settings — Nyaya AI" }] }),
  component: Settings,
});

// ── Tab definitions ────────────────────────────────────────────────────────────

type TabId =
  | "profile" | "ai-preferences" | "privacy" | "security" | "account"
  | "org-general" | "org-security" | "org-ai-policy" | "org-data" | "org-integrations";

const PERSONAL_TABS = [
  { id: "profile" as TabId,         label: "Profile",         icon: User      },
  { id: "ai-preferences" as TabId,  label: "AI Preferences",  icon: Brain     },
  { id: "privacy" as TabId,         label: "Privacy & Data",  icon: Globe     },
  { id: "security" as TabId,        label: "Security",        icon: Shield    },
  { id: "account" as TabId,         label: "Account",         icon: Settings2 },
];

const ORG_TABS = [
  { id: "org-general" as TabId,     label: "General",         icon: Building2   },
  { id: "org-security" as TabId,    label: "Security & SSO",  icon: Fingerprint },
  { id: "org-ai-policy" as TabId,   label: "AI Policy",       icon: Brain       },
  { id: "org-data" as TabId,        label: "Data & Retention",icon: Database    },
  { id: "org-integrations" as TabId,label: "Integrations",    icon: Webhook     },
];

// ── Helpers ────────────────────────────────────────────────────────────────────

function splitName(full: string | undefined) {
  if (!full) return { first: "", last: "" };
  const idx = full.indexOf(" ");
  if (idx === -1) return { first: full, last: "" };
  return { first: full.slice(0, idx), last: full.slice(idx + 1) };
}

// ── Shared sub-components ──────────────────────────────────────────────────────

function SectionHeader({ title, desc }: { title: string; desc?: string }) {
  return (
    <div className="mb-6 border-b border-border pb-4">
      <h2 className="font-display text-xl font-semibold text-foreground">{title}</h2>
      {desc && <p className="mt-1 text-sm text-muted-foreground">{desc}</p>}
    </div>
  );
}

function ToggleRow({
  label, desc, checked, onChange, locked, lockedReason, disabled,
}: {
  label: string; desc: string; checked: boolean;
  onChange?: (v: boolean) => void;
  locked?: boolean; lockedReason?: string; disabled?: boolean;
}) {
  return (
    <div className="flex items-start justify-between gap-6 py-3 border-b border-border/50 last:border-0">
      <div className="flex-1">
        <div className="flex items-center gap-1.5 text-sm font-medium text-foreground">
          {label}
          {locked && <Lock className="h-3 w-3 text-muted-foreground" />}
        </div>
        <p className="mt-0.5 text-xs text-muted-foreground">{desc}</p>
        {locked && lockedReason && (
          <p className="mt-1 text-xs text-amber-500">{lockedReason}</p>
        )}
      </div>
      <button
        role="switch"
        aria-checked={checked}
        disabled={locked || disabled}
        onClick={() => onChange?.(!checked)}
        className={`mt-0.5 h-5 w-9 shrink-0 rounded-full border transition-colors duration-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-gold/50 disabled:cursor-not-allowed disabled:opacity-50 ${
          checked ? "border-gold bg-gold/80" : "border-border bg-muted"
        }`}
      >
        <span className={`block h-3.5 w-3.5 rounded-full bg-white shadow transition-transform duration-200 ${checked ? "translate-x-[18px]" : "translate-x-[2px]"}`} />
      </button>
    </div>
  );
}

function InputRow({
  label, value, onChange, readOnly, type = "text", placeholder,
}: {
  label: string; value: string; onChange?: (v: string) => void;
  readOnly?: boolean; type?: string; placeholder?: string;
}) {
  return (
    <div className="grid gap-1.5 sm:grid-cols-[200px_1fr] sm:items-center py-2">
      <span className="text-sm text-muted-foreground">{label}</span>
      <input
        type={type}
        value={value}
        readOnly={readOnly}
        placeholder={placeholder}
        onChange={(e) => onChange?.(e.target.value)}
        className={`rounded-md border border-input px-3 py-2 text-sm focus:border-gold focus:outline-none ${
          readOnly ? "bg-muted text-muted-foreground cursor-not-allowed" : "bg-background"
        }`}
      />
    </div>
  );
}

function SelectRow({
  label, value, options, onChange, locked, lockedReason,
}: {
  label: string; value: string; options: string[];
  onChange?: (v: string) => void; locked?: boolean; lockedReason?: string;
}) {
  return (
    <div className="grid gap-1.5 sm:grid-cols-[200px_1fr] sm:items-center py-2">
      <div>
        <span className="text-sm text-muted-foreground">{label}</span>
        {locked && lockedReason && (
          <p className="mt-0.5 text-xs text-amber-500">{lockedReason}</p>
        )}
      </div>
      <div className="flex items-center gap-2">
        <select
          value={value}
          disabled={locked}
          onChange={(e) => onChange?.(e.target.value)}
          className="flex-1 rounded-md border border-input bg-background px-3 py-2 text-sm focus:border-gold focus:outline-none disabled:bg-muted disabled:text-muted-foreground disabled:cursor-not-allowed"
        >
          {options.map((o) => <option key={o}>{o}</option>)}
        </select>
        {locked && <Lock className="h-3.5 w-3.5 text-muted-foreground shrink-0" />}
      </div>
    </div>
  );
}


function PlaceholderNote({ text }: { text: string }) {
  return (
    <div className="rounded-md border border-border bg-muted/30 px-4 py-3 text-sm text-muted-foreground">
      {text}
    </div>
  );
}

// ── Section: Profile ───────────────────────────────────────────────────────────

function ProfileSection({ user, setAuth }: { user: NonNullable<ReturnType<typeof useAuth>["user"]>; setAuth: (u: any) => void }) {
  const { role } = useRole();
  const { first, last } = splitName(user.name);
  const [firstname, setFirstname] = useState(first);
  const [lastname, setLastname] = useState(last);
  const [saving, setSaving] = useState(false);

  const initials = (firstname[0] ?? "") + (lastname[0] ?? "");
  const roleLabels: Record<string, string> = {
    free: "Free", pro: "Pro", contributor: "Contributor",
    reviewer: "Reviewer", manager: "Legal Manager", orgAdmin: "Organization Admin", superAdmin: "Super Admin",
  };

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      const res = await updateMe({ firstname, lastname });
      setAuth(res.user);
      toast.success("Profile saved.");
    } catch {
      toast.error("Failed to save profile.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div>
      <SectionHeader title="Profile" desc="Your personal information visible to you and your organization." />

      {/* Avatar */}
      <div className="mb-6 flex items-center gap-4">
        <div className="grid h-16 w-16 place-items-center rounded-full bg-gold/15 text-xl font-semibold text-gold ring-2 ring-gold/30">
          {initials.toUpperCase() || "?"}
        </div>
        <div>
          <p className="text-sm font-medium text-foreground">{user.name ?? "—"}</p>
          <p className="text-xs text-muted-foreground">{user.email}</p>
          <span className="mt-1 inline-block rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground">
            {roleLabels[role] ?? role}
          </span>
        </div>
      </div>

      <form onSubmit={handleSave} className="space-y-0">
        <div className="grid gap-4 sm:grid-cols-2 mb-4">
          <label className="grid gap-1.5">
            <span className="text-sm text-muted-foreground">First name</span>
            <input
              value={firstname}
              required
              onChange={(e) => setFirstname(e.target.value)}
              className="rounded-md border border-input bg-background px-3 py-2 text-sm focus:border-gold focus:outline-none"
            />
          </label>
          <label className="grid gap-1.5">
            <span className="text-sm text-muted-foreground">Last name</span>
            <input
              value={lastname}
              onChange={(e) => setLastname(e.target.value)}
              className="rounded-md border border-input bg-background px-3 py-2 text-sm focus:border-gold focus:outline-none"
            />
          </label>
        </div>
        <InputRow label="Email" value={user.email} readOnly />
        {user.tenantName && (
          <InputRow label="Organization" value={user.tenantName} readOnly />
        )}
        <div className="mt-5">
          <button
            type="submit"
            disabled={saving}
            className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-60 flex items-center gap-2"
          >
            {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Save profile
          </button>
        </div>
      </form>
    </div>
  );
}

// ── Section: AI Preferences ────────────────────────────────────────────────────

function AiPreferencesSection({ role }: { role: Role }) {
  const isOrgMember = ["contributor", "reviewer", "manager"].includes(role);
  const canDeepResearch = can(role, "deepResearch");

  const [citations, setCitations] = useState(true);
  const [precedents, setPrecedents] = useState(true);
  const [deepResearch, setDeepResearch] = useState(false);
  const [responseStyle, setResponseStyle] = useState("Balanced");

  return (
    <div>
      <SectionHeader title="AI Preferences" desc="Customize how Nyaya AI responds to your queries." />

      <div className="mb-4 rounded-md border border-gold/20 bg-gold/5 px-4 py-3">
        <p className="text-[13px] font-medium text-foreground">Nyaya Model</p>
        <p className="mt-0.5 text-[11px] text-muted-foreground">Self-hosted proprietary model. No external LLM provider used.</p>
      </div>

      <div className="space-y-0">
        <ToggleRow
          label="Citation verification"
          desc="Validate every case and section reference against a primary source before returning it."
          checked={citations}
          onChange={setCitations}
        />
        <ToggleRow
          label="Suggest precedents"
          desc="Surface related judgments and rulings alongside each answer."
          checked={precedents}
          onChange={setPrecedents}
        />
        <ToggleRow
          label="Deep Research mode"
          desc="Run multi-step autonomous research with a reasoning graph. Uses significantly more compute."
          checked={deepResearch}
          onChange={setDeepResearch}
          disabled={!canDeepResearch}
          locked={!canDeepResearch}
          lockedReason={!canDeepResearch ? "Available on Pro and Enterprise plans." : undefined}
        />
      </div>

      <div className="mt-4">
        <SelectRow
          label="Response style"
          value={responseStyle}
          options={["Concise", "Balanced", "Detailed"]}
          onChange={setResponseStyle}
        />
      </div>

      {isOrgMember && (
        <div className="mt-5 rounded-md border border-border bg-muted/20 px-4 py-3 text-xs text-muted-foreground">
          <Lock className="mb-0.5 inline h-3 w-3 mr-1" />
          Some AI settings may be governed by your organization's AI Policy.
        </div>
      )}
    </div>
  );
}

// ── Section: Privacy & Data ────────────────────────────────────────────────────

function PrivacySection({ role }: { role: Role }) {
  const isOrgAdmin = role === "orgAdmin";
  const isOrgMember = ["contributor", "reviewer", "manager"].includes(role);
  const isEnterprise = isOrgAdmin || isOrgMember;

  const [webSearch, setWebSearch] = useState(true);
  const [modelTraining, setModelTraining] = useState(false);
  const [telemetry, setTelemetry] = useState(true);
  const [dataResidency, setDataResidency] = useState("India (Mumbai)");

  return (
    <div>
      <SectionHeader title="Privacy & Data" desc="Control how your data is used and where it is stored." />

      <div className="space-y-0">
        <ToggleRow
          label="Web search"
          desc="Allow Nyaya AI to enrich answers with public web sources during research."
          checked={webSearch}
          onChange={setWebSearch}
          locked={isOrgMember}
          lockedReason={isOrgMember ? "Controlled by your organization's AI Policy." : undefined}
        />
        <ToggleRow
          label="Model training on my data"
          desc="Allow your queries and documents to be used for model improvement."
          checked={isEnterprise ? false : modelTraining}
          onChange={setModelTraining}
          locked={isEnterprise}
          lockedReason={isEnterprise ? "Enterprise plans are always opted-out. Managed by your organization." : undefined}
        />
        <ToggleRow
          label="Share anonymised telemetry"
          desc="Help improve the product. No document content or query text is ever shared."
          checked={telemetry}
          onChange={setTelemetry}
        />
      </div>

      <div className="mt-4">
        <SelectRow
          label="Data residency"
          value={dataResidency}
          options={["India (Mumbai)", "EU (Frankfurt)", "US (Virginia)", "Singapore"]}
          onChange={setDataResidency}
          locked={isOrgMember}
          lockedReason={isOrgMember ? "Set by your organization admin." : undefined}
        />
      </div>

      {!isOrgAdmin && (
        <div className="mt-6 space-y-0">
          <h3 className="mb-3 text-sm font-semibold text-foreground">Retention</h3>
          <div className="rounded-md border border-border bg-muted/20 divide-y divide-border">
            {[
              { label: "Conversation history", value: "180 days" },
              { label: "Uploaded files", value: "365 days" },
              { label: "Audit logs", value: isEnterprise ? "7 years" : "90 days" },
            ].map(({ label, value }) => (
              <div key={label} className="flex items-center justify-between px-4 py-2.5 text-sm">
                <span className="text-muted-foreground">{label}</span>
                <span className="font-medium text-foreground">{value}</span>
              </div>
            ))}
          </div>
          {!isEnterprise && (
            <p className="mt-2 text-xs text-muted-foreground">Retention policies are extended on Enterprise plans.</p>
          )}
        </div>
      )}
    </div>
  );
}

// ── Section: Security ──────────────────────────────────────────────────────────

function SecuritySection({ role }: { role: Role }) {
  const canTwoFactor = can(role, "drafting"); // pro+ feature
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [currentPw, setCurrentPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [savingPw, setSavingPw] = useState(false);

  async function handlePasswordSave(e: React.FormEvent) {
    e.preventDefault();
    if (newPw.length < 8) { toast.error("Password must be at least 8 characters."); return; }
    setSavingPw(true);
    await new Promise((r) => setTimeout(r, 800)); // placeholder
    toast.success("Password updated.");
    setCurrentPw(""); setNewPw("");
    setSavingPw(false);
  }

  return (
    <div>
      <SectionHeader title="Security" desc="Password, two-factor authentication, and active sessions." />

      {/* Password */}
      <div className="mb-6">
        <h3 className="mb-3 text-sm font-semibold text-foreground">Change password</h3>
        <form onSubmit={handlePasswordSave} className="space-y-3 max-w-sm">
          <label className="grid gap-1.5">
            <span className="text-xs text-muted-foreground">Current password</span>
            <div className="relative">
              <input
                type={showCurrent ? "text" : "password"}
                value={currentPw}
                onChange={(e) => setCurrentPw(e.target.value)}
                className="w-full rounded-md border border-input bg-background px-3 py-2 pr-9 text-sm focus:border-gold focus:outline-none"
              />
              <button type="button" onClick={() => setShowCurrent((v) => !v)} className="absolute right-2 top-2.5 text-muted-foreground hover:text-foreground">
                {showCurrent ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </label>
          <label className="grid gap-1.5">
            <span className="text-xs text-muted-foreground">New password</span>
            <div className="relative">
              <input
                type={showNew ? "text" : "password"}
                value={newPw}
                onChange={(e) => setNewPw(e.target.value)}
                minLength={8}
                className="w-full rounded-md border border-input bg-background px-3 py-2 pr-9 text-sm focus:border-gold focus:outline-none"
              />
              <button type="button" onClick={() => setShowNew((v) => !v)} className="absolute right-2 top-2.5 text-muted-foreground hover:text-foreground">
                {showNew ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
            <span className="text-[11px] text-muted-foreground">Minimum 8 characters.</span>
          </label>
          <button
            type="submit"
            disabled={!currentPw || !newPw || savingPw}
            className="flex items-center gap-2 rounded-md bg-primary px-4 py-1.5 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
          >
            {savingPw && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Update password
          </button>
        </form>
      </div>

      {/* 2FA */}
      <div className="mb-6">
        <h3 className="mb-1 text-sm font-semibold text-foreground">Two-factor authentication</h3>
        <p className="mb-3 text-xs text-muted-foreground">Add an extra layer of security to your account using an authenticator app.</p>
        {canTwoFactor ? (
          <button className="flex items-center gap-2 rounded-md border border-border px-4 py-2 text-sm font-medium text-foreground transition-colors hover:bg-accent">
            <Fingerprint className="h-4 w-4" />
            Set up 2FA
          </button>
        ) : (
          <div className="flex items-center gap-2 rounded-md border border-border bg-muted/20 px-4 py-2.5 text-sm text-muted-foreground">
            <Lock className="h-4 w-4" />
            Two-factor authentication is available on Pro and Enterprise plans.
          </div>
        )}
      </div>

      {/* Sessions */}
      <div>
        <h3 className="mb-1 text-sm font-semibold text-foreground">Active sessions</h3>
        <p className="mb-3 text-xs text-muted-foreground">Sign out from all other devices where you're currently logged in.</p>
        <button
          onClick={() => toast.success("All other sessions signed out.")}
          className="flex items-center gap-2 rounded-md border border-border px-4 py-2 text-sm font-medium text-foreground transition-colors hover:bg-accent"
        >
          <RefreshCw className="h-4 w-4" />
          Sign out all other sessions
        </button>
      </div>
    </div>
  );
}

// ── Section: Account ───────────────────────────────────────────────────────────

function AccountSection({
  user, role, navigate, clearAuth,
}: {
  user: NonNullable<ReturnType<typeof useAuth>["user"]>;
  role: Role; navigate: ReturnType<typeof useNavigate>; clearAuth: () => void;
}) {
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [confirmText, setConfirmText] = useState("");
  const [deleting, setDeleting] = useState(false);

  const isEnterprise = role === "orgAdmin" || ["contributor", "reviewer", "manager"].includes(role);

  const planLabels: Record<string, { label: string; cls: string }> = {
    free:               { label: "Free",               cls: "bg-muted text-muted-foreground" },
    pro:                { label: "Pro",                 cls: "bg-gold/15 text-gold" },
    enterprise:         { label: "Enterprise",          cls: "bg-blue-500/10 text-blue-500" },
    enterprise_custom:  { label: "Enterprise Custom",   cls: "bg-violet-500/10 text-violet-500" },
  };
  const plan = planLabels[user.license ?? "free"] ?? planLabels.free;

  async function handleDeleteAccount() {
    setDeleting(true);
    try {
      await deleteMe();
      clearAuth();
      void navigate({ to: "/login" });
    } catch {
      toast.error("Could not delete account. Please try again.");
      setDeleting(false);
    }
  }

  return (
    <div>
      <SectionHeader title="Account" desc="Your plan and account management." />

      {/* Plan */}
      <div className="mb-8 flex items-start justify-between rounded-lg border border-border bg-card p-5">
        <div>
          <p className="text-xs text-muted-foreground uppercase tracking-wide font-semibold mb-1">Current plan</p>
          <span className={`inline-block rounded-full px-3 py-0.5 text-sm font-semibold ${plan.cls}`}>{plan.label}</span>
          <p className="mt-2 text-xs text-muted-foreground">
            {user.license === "free"
              ? "Upgrade to Pro for drafting, contracts, matters, and more."
              : user.license === "pro"
              ? "You're on the Pro plan. Contact sales for team access."
              : `Enterprise plan · Managed by ${user.tenantName ?? "your organization"}.`}
          </p>
        </div>
        {(user.license === "free" || user.license === "pro") && (
          <a
            href="/billing"
            className="rounded-md bg-gold/10 px-3 py-1.5 text-xs font-semibold text-gold hover:bg-gold/20 transition-colors shrink-0"
          >
            {user.license === "free" ? "Upgrade" : "View plan"}
          </a>
        )}
      </div>

      {/* Danger Zone */}
      {!isEnterprise ? (
        <section className="rounded-lg border border-destructive/40 bg-destructive/5 p-5">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-destructive" />
            <div className="flex-1">
              <h3 className="font-semibold text-destructive">Danger Zone</h3>
              <p className="mt-1 text-sm text-muted-foreground">
                Permanently delete your account, all documents, research sessions, and matters. This cannot be undone.
              </p>
              <button
                onClick={() => { setConfirmText(""); setDeleteOpen(true); }}
                className="mt-4 rounded-md border border-destructive px-4 py-2 text-sm font-medium text-destructive transition-colors hover:bg-destructive hover:text-white"
              >
                Delete account
              </button>
            </div>
          </div>
        </section>
      ) : (
        <section className="rounded-lg border border-border bg-muted/20 p-5">
          <div className="flex items-start gap-3">
            <Lock className="mt-0.5 h-5 w-5 shrink-0 text-muted-foreground" />
            <div>
              <h3 className="font-semibold text-foreground">Account managed by organization</h3>
              <p className="mt-1 text-sm text-muted-foreground">
                Your account is part of {user.tenantName ?? "your organization"}. Contact your admin to remove your account or leave the organization.
              </p>
            </div>
          </div>
        </section>
      )}

      <Dialog open={deleteOpen} onOpenChange={(o) => { if (!o && !deleting) setDeleteOpen(false); }}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="font-display text-xl text-destructive">Delete account</DialogTitle>
            <DialogDescription className="mt-1">
              This will permanently delete your account and all your data. Type{" "}
              <span className="font-mono font-semibold text-foreground">DELETE</span> to confirm.
            </DialogDescription>
          </DialogHeader>
          <div className="mt-4 space-y-4">
            <input
              type="text"
              placeholder="Type DELETE to confirm"
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              autoComplete="off"
              className="w-full rounded-md border border-input bg-background px-3 py-2 font-mono text-sm focus:border-destructive focus:outline-none"
            />
            <div className="flex justify-end gap-3">
              <button
                onClick={() => setDeleteOpen(false)}
                disabled={deleting}
                className="rounded-md border border-border px-4 py-2 text-sm font-medium hover:bg-accent disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                onClick={handleDeleteAccount}
                disabled={confirmText !== "DELETE" || deleting}
                className="flex items-center gap-2 rounded-md bg-destructive px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
              >
                {deleting && <Loader2 className="h-4 w-4 animate-spin" />}
                Delete my account
              </button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ── Section: Org General ───────────────────────────────────────────────────────

function OrgGeneralSection({ user }: { user: NonNullable<ReturnType<typeof useAuth>["user"]> }) {
  const [orgName, setOrgName] = useState(user.tenantName ?? "");
  const [logoPreview, setLogoPreview] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [removing, setRemoving] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const currentLogo = logoPreview ?? user.logoUrl ?? null;

  async function handleLogoUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const localUrl = URL.createObjectURL(file);
      await uploadLogo(file);
      setLogoPreview(localUrl);
      toast.success("Logo uploaded. Reload the page to see it in the header.");
    } catch {
      toast.error("Failed to upload logo.");
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function handleLogoRemove() {
    setRemoving(true);
    try {
      await removeLogo();
      if (logoPreview) URL.revokeObjectURL(logoPreview);
      setLogoPreview(null);
      toast.success("Logo removed.");
    } catch {
      toast.error("Failed to remove logo.");
    } finally {
      setRemoving(false);
    }
  }

  return (
    <div>
      <SectionHeader title="Organization" desc="Your organization's identity and basic configuration." />

      <div className="space-y-0 mb-6">
        <InputRow label="Organization name" value={orgName} onChange={setOrgName} placeholder="e.g. Acme Legal LLP" />
        <InputRow label="Primary domain" value="" placeholder="e.g. acmelegal.com" />
        <InputRow label="Organization ID" value="—" readOnly />

        {/* Logo upload row */}
        <div className="grid gap-1.5 sm:grid-cols-[200px_1fr] sm:items-center py-2">
          <span className="text-sm text-muted-foreground">Organization logo</span>
          <div className="flex items-center gap-3 flex-wrap">
            <div className="grid h-10 w-10 shrink-0 place-items-center overflow-hidden rounded-lg border border-border bg-muted">
              {currentLogo ? (
                <img src={currentLogo} alt="Logo" className="h-full w-full object-contain" />
              ) : (
                <ImageIcon className="h-5 w-5 text-muted-foreground/40" />
              )}
            </div>
            <input
              ref={fileRef}
              type="file"
              className="hidden"
              accept="image/png,image/jpeg,image/gif,image/webp,image/svg+xml,image/x-icon,image/vnd.microsoft.icon"
              onChange={(e) => void handleLogoUpload(e)}
            />
            <button
              onClick={() => fileRef.current?.click()}
              disabled={uploading}
              className="flex items-center gap-1.5 rounded-md border border-input bg-background px-3 py-1.5 text-sm hover:bg-accent disabled:opacity-50"
            >
              {uploading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
              {currentLogo ? "Replace" : "Upload"}
            </button>
            {currentLogo && (
              <button
                onClick={() => void handleLogoRemove()}
                disabled={removing}
                className="flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm text-muted-foreground hover:bg-accent disabled:opacity-50"
              >
                {removing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <X className="h-3.5 w-3.5" />}
                Remove
              </button>
            )}
            <span className="text-xs text-muted-foreground">PNG, JPG, SVG, WEBP, ICO — max 2 MB</span>
          </div>
        </div>
      </div>

      <button
        onClick={() => toast.success("Organization settings saved.")}
        className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90"
      >
        Save changes
      </button>

      <div className="mt-8">
        <h3 className="mb-1 text-sm font-semibold text-foreground">Allowed email domains</h3>
        <p className="mb-3 text-xs text-muted-foreground">Only users with these email domains can join your organization. Leave empty to allow any domain.</p>
        <PlaceholderNote text="Domain allowlist configuration — coming soon." />
      </div>
    </div>
  );
}

// ── Section: Org Security & SSO ────────────────────────────────────────────────

function OrgSecuritySection() {
  const [mfaEnforced, setMfaEnforced] = useState(false);
  const [ssoEnabled, setSsoEnabled] = useState(false);

  return (
    <div>
      <SectionHeader title="Security & SSO" desc="Single sign-on, multi-factor authentication, and session policies." />

      <div className="space-y-0 mb-6">
        <ToggleRow
          label="Enforce MFA for all members"
          desc="Require all organization members to set up two-factor authentication before accessing the platform."
          checked={mfaEnforced}
          onChange={setMfaEnforced}
        />
        <ToggleRow
          label="SAML / SSO"
          desc="Allow members to sign in using your identity provider (Okta, Azure AD, Google Workspace)."
          checked={ssoEnabled}
          onChange={setSsoEnabled}
        />
      </div>

      {ssoEnabled && (
        <div className="mb-6 rounded-lg border border-border bg-card p-4 space-y-3">
          <p className="text-sm font-semibold text-foreground">SAML Configuration</p>
          <InputRow label="IdP Entity ID" value="" placeholder="https://your-idp.com/saml/metadata" />
          <InputRow label="SSO URL" value="" placeholder="https://your-idp.com/saml/sso" />
          <InputRow label="Certificate (X.509)" value="" placeholder="Paste PEM certificate…" />
          <button
            onClick={() => toast.success("SSO configuration saved.")}
            className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90"
          >
            Save SSO settings
          </button>
        </div>
      )}

      <div>
        <h3 className="mb-1 text-sm font-semibold text-foreground">Session timeout</h3>
        <p className="mb-3 text-xs text-muted-foreground">Automatically sign out inactive members after a set period.</p>
        <SelectRow
          label="Timeout after"
          value="8 hours"
          options={["1 hour", "4 hours", "8 hours", "24 hours", "Never"]}
        />
      </div>

      <div className="mt-6">
        <h3 className="mb-3 text-sm font-semibold text-foreground">Audit logs</h3>
        <div className="rounded-md border border-border bg-muted/20 divide-y divide-border">
          {[
            { label: "Audit log retention", value: "7 years (regulatory minimum)" },
            { label: "Log export format", value: "JSON / CSV" },
            { label: "Last export", value: "Never" },
          ].map(({ label, value }) => (
            <div key={label} className="flex items-center justify-between px-4 py-2.5 text-sm">
              <span className="text-muted-foreground">{label}</span>
              <span className="font-medium text-foreground">{value}</span>
            </div>
          ))}
        </div>
        <button
          onClick={() => toast.info("Audit log export will be emailed to the admin.")}
          className="mt-3 flex items-center gap-2 rounded-md border border-border px-4 py-2 text-sm text-muted-foreground hover:bg-accent transition-colors"
        >
          Export audit log
        </button>
      </div>
    </div>
  );
}

// ── Section: Org AI Policy ─────────────────────────────────────────────────────

function OrgAiPolicySection() {
  const [webSearchAllowed, setWebSearchAllowed] = useState(true);
  const [deepResearchAllowed, setDeepResearchAllowed] = useState(true);
  const [modelTrainingOptOut, setModelTrainingOptOut] = useState(true);
  const [citationsRequired, setCitationsRequired] = useState(true);

  return (
    <div>
      <SectionHeader title="AI Policy" desc="Govern how all members in your organization use Nyaya AI." />

      <div className="mb-2 rounded-md border border-blue-500/20 bg-blue-500/5 px-4 py-3 text-sm text-blue-600">
        These settings override individual member preferences where applicable.
      </div>

      <div className="mt-4 space-y-0">
        <ToggleRow
          label="Allow web search"
          desc="Permit members to enrich answers with public web sources. Disable for air-gapped or strict compliance environments."
          checked={webSearchAllowed}
          onChange={setWebSearchAllowed}
        />
        <ToggleRow
          label="Allow Deep Research mode"
          desc="Permit eligible members to run multi-step autonomous research. Disable to control compute costs."
          checked={deepResearchAllowed}
          onChange={setDeepResearchAllowed}
        />
        <ToggleRow
          label="Enforce model training opt-out"
          desc="Prevent any member's data from being used for model training. Recommended for all enterprise accounts."
          checked={modelTrainingOptOut}
          onChange={setModelTrainingOptOut}
        />
        <ToggleRow
          label="Require citation verification"
          desc="Force citation validation on all queries across the organization. Cannot be disabled by individual members."
          checked={citationsRequired}
          onChange={setCitationsRequired}
        />
      </div>

      <div className="mt-6">
        <SelectRow
          label="Default response style"
          value="Balanced"
          options={["Concise", "Balanced", "Detailed"]}
        />
      </div>

      <div className="mt-5">
        <button
          onClick={() => toast.success("AI Policy saved and applied to all members.")}
          className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90"
        >
          Save AI Policy
        </button>
      </div>
    </div>
  );
}

// ── Section: Org Data & Retention ──────────────────────────────────────────────

function OrgDataSection() {
  return (
    <div>
      <SectionHeader title="Data & Retention" desc="Data residency, storage policies, and retention schedules for your organization." />

      <div className="mb-6">
        <SelectRow
          label="Data residency"
          value="India (Mumbai)"
          options={["India (Mumbai)", "EU (Frankfurt)", "US (Virginia)", "Singapore"]}
        />
        <p className="mt-1 text-xs text-muted-foreground ml-0 sm:ml-[208px]">
          All organization data — documents, conversations, and knowledge bases — is stored in this region.
        </p>
      </div>

      <div className="mb-6">
        <h3 className="mb-3 text-sm font-semibold text-foreground">Retention schedule</h3>
        <div className="space-y-2">
          {[
            { label: "Conversation history", options: ["30 days", "90 days", "180 days", "1 year", "Forever"], value: "180 days" },
            { label: "Uploaded documents", options: ["90 days", "180 days", "1 year", "2 years", "Forever"], value: "1 year" },
          ].map(({ label, options, value }) => (
            <SelectRow key={label} label={label} value={value} options={options} />
          ))}
          <div className="grid gap-1.5 sm:grid-cols-[200px_1fr] sm:items-center py-2">
            <span className="text-sm text-muted-foreground">Audit logs</span>
            <div className="flex items-center gap-2 rounded-md border border-input bg-muted px-3 py-2 text-sm text-muted-foreground">
              7 years — regulatory minimum, cannot be reduced
            </div>
          </div>
        </div>
      </div>

      <button
        onClick={() => toast.success("Data policy saved.")}
        className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90"
      >
        Save data policy
      </button>
    </div>
  );
}

// ── Section: Org Integrations ──────────────────────────────────────────────────

function OrgIntegrationsSection() {
  const [apiKey] = useState("nai_sk_••••••••••••••••••••••••••••••••");
  const [copied, setCopied] = useState(false);

  function handleCopy() {
    void navigator.clipboard.writeText("nai_sk_placeholder_key");
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div>
      <SectionHeader title="Integrations & API" desc="API keys, webhook endpoints, and third-party integrations." />

      <div className="mb-8">
        <h3 className="mb-1 text-sm font-semibold text-foreground">API Keys</h3>
        <p className="mb-3 text-xs text-muted-foreground">
          Use API keys to access Nyaya AI programmatically. Treat these like passwords — never share them publicly.
        </p>
        <div className="flex items-center gap-2 rounded-md border border-border bg-muted px-3 py-2">
          <Key className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          <span className="flex-1 font-mono text-sm text-muted-foreground">{apiKey}</span>
          <button
            onClick={handleCopy}
            className="flex items-center gap-1 rounded px-2 py-0.5 text-xs text-muted-foreground hover:bg-accent transition-colors"
          >
            {copied ? <CheckCircle2 className="h-3.5 w-3.5 text-green-500" /> : <Copy className="h-3.5 w-3.5" />}
            {copied ? "Copied" : "Copy"}
          </button>
        </div>
        <button
          onClick={() => toast.info("A new API key has been generated. The old key is now invalid.")}
          className="mt-2 text-xs text-muted-foreground underline underline-offset-2 hover:text-foreground"
        >
          Rotate API key
        </button>
      </div>

      <div className="mb-8">
        <h3 className="mb-1 text-sm font-semibold text-foreground">Webhooks</h3>
        <p className="mb-3 text-xs text-muted-foreground">
          Receive real-time events (sync complete, document indexed, user added) at your endpoint.
        </p>
        <PlaceholderNote text="Webhook configuration — coming soon." />
      </div>

      <div>
        <h3 className="mb-1 text-sm font-semibold text-foreground">Connected integrations</h3>
        <p className="mb-3 text-xs text-muted-foreground">
          Knowledge base connectors (Confluence, SharePoint, Google Drive) are managed in{" "}
          <a href="/knowledge" className="text-gold underline underline-offset-2">Knowledge Bases</a>.
        </p>
      </div>
    </div>
  );
}

// ── Main Settings component ────────────────────────────────────────────────────

function Settings() {
  const { user, setAuth, clearAuth } = useAuth();
  const { role } = useRole();
  const navigate = useNavigate();

  const isOrgAdmin = role === "orgAdmin";
  const [activeTab, setActiveTab] = useState<TabId>("profile");

  if (!user) return null;

  return (
    <PageFrame title="Settings" subtitle={isOrgAdmin ? "Personal and organization settings." : "Profile, AI preferences, and privacy."}>
      <div className="flex gap-8 min-h-0">

        {/* ── Left sidebar nav ── */}
        <nav className="w-48 shrink-0 space-y-0.5">
          <p className="mb-1 px-3 text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Personal</p>
          {PERSONAL_TABS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => setActiveTab(id)}
              className={`flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-sm transition-colors ${
                activeTab === id
                  ? "bg-accent text-foreground font-medium border-l-2 border-gold"
                  : "text-muted-foreground hover:bg-accent/50 hover:text-foreground"
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" />
              {label}
            </button>
          ))}

          {isOrgAdmin && (
            <>
              <div className="my-3 border-t border-border" />
              <p className="mb-1 px-3 text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Organization</p>
              {ORG_TABS.map(({ id, label, icon: Icon }) => (
                <button
                  key={id}
                  onClick={() => setActiveTab(id)}
                  className={`flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-sm transition-colors ${
                    activeTab === id
                      ? "bg-accent text-foreground font-medium border-l-2 border-blue-500"
                      : "text-muted-foreground hover:bg-accent/50 hover:text-foreground"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  {label}
                </button>
              ))}
            </>
          )}
        </nav>

        {/* ── Content area ── */}
        <div className="flex-1 min-w-0 rounded-lg border border-border bg-card p-6">
          {activeTab === "profile"        && <ProfileSection user={user} setAuth={setAuth} />}
          {activeTab === "ai-preferences" && <AiPreferencesSection role={role} />}
          {activeTab === "privacy"        && <PrivacySection role={role} />}
          {activeTab === "security"       && <SecuritySection role={role} />}
          {activeTab === "account"        && <AccountSection user={user} role={role} navigate={navigate} clearAuth={clearAuth} />}
          {activeTab === "org-general"    && <OrgGeneralSection user={user} />}
          {activeTab === "org-security"   && <OrgSecuritySection />}
          {activeTab === "org-ai-policy"  && <OrgAiPolicySection />}
          {activeTab === "org-data"       && <OrgDataSection />}
          {activeTab === "org-integrations" && <OrgIntegrationsSection />}
        </div>

      </div>
    </PageFrame>
  );
}
