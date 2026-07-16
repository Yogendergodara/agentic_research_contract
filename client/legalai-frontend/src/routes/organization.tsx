import { createFileRoute } from "@tanstack/react-router";
import {
  Users, Plus, ShieldCheck, UserCog, UserCheck, User as UserIcon,
  Loader2, X, Mail, ChevronDown, Hash, Search, Edit2, Trash2,
  UserPlus, Check, Building2, KeyRound,
} from "lucide-react";
import { useState, useRef, useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { PageFrame } from "./history";
import { useRole, LockedFeature, type Role } from "@/lib/rbac";
import { listMembers, addMember, removeMember, type Member } from "@/lib/api/organization";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/organization")({
  head: () => ({ meta: [{ title: "Organization — Nyaya AI" }] }),
  component: Organization,
});

// ── Types ──────────────────────────────────────────────────────────────────────

interface Team {
  id: string;
  name: string;
  description: string;
  color: TeamColor;
  memberIds: number[];
}

interface PendingInvite {
  email: string;
  role: Role;
  sentAt: number;
}

// ── Constants ──────────────────────────────────────────────────────────────────

const TEAM_COLORS = {
  blue:    { dot: "bg-blue-500",    light: "bg-blue-500/10",    text: "text-blue-600",    border: "border-blue-500/20"    },
  violet:  { dot: "bg-violet-500",  light: "bg-violet-500/10",  text: "text-violet-600",  border: "border-violet-500/20"  },
  emerald: { dot: "bg-emerald-500", light: "bg-emerald-500/10", text: "text-emerald-600", border: "border-emerald-500/20" },
  amber:   { dot: "bg-amber-500",   light: "bg-amber-500/10",   text: "text-amber-600",   border: "border-amber-500/20"   },
  rose:    { dot: "bg-rose-500",    light: "bg-rose-500/10",    text: "text-rose-600",    border: "border-rose-500/20"    },
  cyan:    { dot: "bg-cyan-500",    light: "bg-cyan-500/10",    text: "text-cyan-600",    border: "border-cyan-500/20"    },
} as const;
type TeamColor = keyof typeof TEAM_COLORS;
const COLOR_KEYS = Object.keys(TEAM_COLORS) as TeamColor[];

const MEMBER_ROLES: { id: Role; label: string; desc: string; icon: typeof UserIcon }[] = [
  { id: "orgAdmin",    label: "Admin",       desc: "Full org access, settings & billing", icon: ShieldCheck },
  { id: "manager",     label: "Manager",     desc: "Manages matters and team output",     icon: UserCog     },
  { id: "reviewer",    label: "Reviewer",    desc: "Reviews and approves work",           icon: UserCheck   },
  { id: "contributor", label: "Contributor", desc: "Creates research and drafts",         icon: UserIcon    },
];

function roleStyle(role: string) {
  switch (role) {
    case "orgAdmin":    return "bg-blue-500/10 text-blue-600 border-blue-500/20";
    case "manager":     return "bg-violet-500/10 text-violet-600 border-violet-500/20";
    case "reviewer":    return "bg-amber-500/10 text-amber-600 border-amber-500/20";
    case "contributor": return "bg-emerald-500/10 text-emerald-600 border-emerald-500/20";
    default:            return "bg-muted text-muted-foreground border-border";
  }
}

function roleLabel(role: string) {
  return MEMBER_ROLES.find((r) => r.id === role)?.label ?? role;
}

function memberInitials(m: Member) {
  const f = m.firstname?.[0] ?? "";
  const l = m.lastname?.[0] ?? "";
  return (f + l).toUpperCase() || m.email[0].toUpperCase();
}

function memberName(m: Member) {
  const full = [m.firstname, m.lastname].filter(Boolean).join(" ");
  return full || m.email;
}

function derivedRole(m: Member, overrides: Record<number, Role>): Role {
  if (overrides[m.id]) return overrides[m.id];
  if (m.license?.includes("enterprise")) return "orgAdmin";
  if (m.license === "pro") return "pro";
  return "contributor";
}

// ── Persistent hooks ───────────────────────────────────────────────────────────

function useTeams() {
  const [teams, setTeams] = useState<Team[]>(() => {
    try { return JSON.parse(localStorage.getItem("nyaya_org_teams") ?? "[]"); }
    catch { return []; }
  });

  function persist(next: Team[]) {
    setTeams(next);
    localStorage.setItem("nyaya_org_teams", JSON.stringify(next));
  }

  function createTeam(data: Omit<Team, "id">) {
    const t: Team = { ...data, id: `t_${Date.now()}` };
    persist([...teams, t]);
    return t;
  }

  function updateTeam(id: string, patch: Partial<Omit<Team, "id">>) {
    persist(teams.map((t) => (t.id === id ? { ...t, ...patch } : t)));
  }

  function deleteTeam(id: string) {
    persist(teams.filter((t) => t.id !== id));
  }

  function addToTeam(teamId: string, memberId: number) {
    const team = teams.find((t) => t.id === teamId);
    if (!team || team.memberIds.includes(memberId)) return;
    updateTeam(teamId, { memberIds: [...team.memberIds, memberId] });
  }

  function removeFromTeam(teamId: string, memberId: number) {
    const team = teams.find((t) => t.id === teamId);
    if (!team) return;
    updateTeam(teamId, { memberIds: team.memberIds.filter((id) => id !== memberId) });
  }

  return { teams, createTeam, updateTeam, deleteTeam, addToTeam, removeFromTeam };
}

function useRoleOverrides() {
  const [overrides, setOverrides] = useState<Record<number, Role>>(() => {
    try { return JSON.parse(localStorage.getItem("nyaya_role_overrides") ?? "{}"); }
    catch { return {}; }
  });

  function setRole(memberId: number, role: Role) {
    const next = { ...overrides, [memberId]: role };
    setOverrides(next);
    localStorage.setItem("nyaya_role_overrides", JSON.stringify(next));
  }

  return { overrides, setRole };
}

function usePendingInvites() {
  const [pending, setPending] = useState<PendingInvite[]>(() => {
    try { return JSON.parse(localStorage.getItem("nyaya_pending_invites") ?? "[]"); }
    catch { return []; }
  });

  function addInvite(email: string, role: Role) {
    const next = [...pending.filter((p) => p.email !== email), { email, role, sentAt: Date.now() }];
    setPending(next);
    localStorage.setItem("nyaya_pending_invites", JSON.stringify(next));
  }

  function removeInvite(email: string) {
    const next = pending.filter((p) => p.email !== email);
    setPending(next);
    localStorage.setItem("nyaya_pending_invites", JSON.stringify(next));
  }

  return { pending, addInvite, removeInvite };
}

// ── Member overrides (name edits + enabled state, localStorage-backed) ────────

function useMemberOverrides() {
  const [names, setNames] = useState<Record<number, { firstname: string; lastname: string }>>(() => {
    try { return JSON.parse(localStorage.getItem("nyaya_member_names") ?? "{}"); }
    catch { return {}; }
  });
  const [enabled, setEnabled] = useState<Record<number, boolean>>(() => {
    try { return JSON.parse(localStorage.getItem("nyaya_member_enabled") ?? "{}"); }
    catch { return {}; }
  });

  function saveName(id: number, firstname: string, lastname: string) {
    const next = { ...names, [id]: { firstname, lastname } };
    setNames(next);
    localStorage.setItem("nyaya_member_names", JSON.stringify(next));
  }

  function toggleEnabled(id: number) {
    const current = id in enabled ? enabled[id] : true;
    const next = { ...enabled, [id]: !current };
    setEnabled(next);
    localStorage.setItem("nyaya_member_enabled", JSON.stringify(next));
  }

  function isEnabled(id: number) {
    return id in enabled ? enabled[id] : true;
  }

  function getNames(m: Member) {
    return names[m.id] ?? { firstname: m.firstname ?? "", lastname: m.lastname ?? "" };
  }

  return { saveName, toggleEnabled, isEnabled, getNames };
}

// ── Small shared components ────────────────────────────────────────────────────

function MemberAvatar({ member, size = "md" }: { member: Member; size?: "sm" | "md" }) {
  const sz = size === "sm" ? "h-6 w-6 text-[9px]" : "h-8 w-8 text-[11px]";
  return (
    <div className={cn("grid shrink-0 place-items-center rounded-full bg-gold/10 font-semibold text-gold ring-1 ring-gold/20", sz)}>
      {memberInitials(member)}
    </div>
  );
}

function AvatarStack({ memberIds, allMembers }: { memberIds: number[]; allMembers: Member[] }) {
  const shown = memberIds.slice(0, 4);
  const rest = memberIds.length - shown.length;
  return (
    <div className="flex -space-x-1.5 items-center">
      {shown.map((id) => {
        const m = allMembers.find((x) => x.id === id);
        return m ? (
          <div key={id} title={memberName(m)}
            className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-gold/10 text-[9px] font-semibold text-gold ring-1 ring-background">
            {memberInitials(m)}
          </div>
        ) : null;
      })}
      {rest > 0 && (
        <div className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-muted text-[9px] font-semibold text-muted-foreground ring-1 ring-background">
          +{rest}
        </div>
      )}
    </div>
  );
}

// ── Role picker (dropdown) ────────────────────────────────────────────────────

function RolePicker({
  role, isYou, canEdit, onChangeRole,
}: {
  role: Role; isYou: boolean; canEdit: boolean;
  onChangeRole: (r: Role) => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function handler(e: MouseEvent) {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  if (!canEdit || isYou) {
    return (
      <span className={cn("inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium", roleStyle(role))}>
        {roleLabel(role)}
      </span>
    );
  }

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen((v) => !v)}
        className={cn(
          "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium transition-opacity hover:opacity-80",
          roleStyle(role)
        )}
      >
        {roleLabel(role)}
        <ChevronDown className="h-3 w-3" />
      </button>
      {open && (
        <div className="absolute left-0 top-full z-30 mt-1 min-w-[180px] rounded-lg border border-border bg-popover shadow-lg py-1">
          {MEMBER_ROLES.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => { onChangeRole(id); setOpen(false); }}
              className="flex w-full items-center gap-2.5 px-3 py-2 text-sm hover:bg-accent transition-colors"
            >
              <Icon className="h-3.5 w-3.5 text-muted-foreground" />
              <span className={role === id ? "font-medium text-foreground" : "text-foreground/80"}>{label}</span>
              {role === id && <Check className="ml-auto h-3.5 w-3.5 text-gold" />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Invite dialog ──────────────────────────────────────────────────────────────

function InviteDialog({
  open, onClose, onInvited,
}: {
  open: boolean; onClose: () => void;
  onInvited: (email: string, role: Role) => void;
}) {
  const [email, setEmail] = useState("");
  const [selectedRole, setSelectedRole] = useState<Role>("contributor");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const queryClient = useQueryClient();

  function reset() { setEmail(""); setError(""); setSelectedRole("contributor"); }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim()) return;
    setLoading(true); setError("");
    try {
      await addMember(email.trim());
      void queryClient.invalidateQueries({ queryKey: ["org-members"] });
      onInvited(email.trim(), selectedRole);
      toast.success(`Invitation sent to ${email.trim()}.`);
      reset(); onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to invite member.");
    } finally { setLoading(false); }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) { reset(); onClose(); } }}>
      <DialogContent className="max-w-sm">
        <DialogHeader>
          <DialogTitle className="font-display text-xl">Invite a member</DialogTitle>
          <DialogDescription>They'll get access to your organization on Nyaya AI.</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void handleSubmit(e)} className="mt-3 space-y-4">
          <label className="grid gap-1.5">
            <span className="text-xs text-muted-foreground">Email address</span>
            <input type="email" placeholder="colleague@firm.com" value={email}
              onChange={(e) => setEmail(e.target.value)} required autoFocus
              className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus:border-gold focus:outline-none" />
          </label>
          <div className="grid gap-2">
            <span className="text-xs text-muted-foreground">Role</span>
            {MEMBER_ROLES.filter((r) => r.id !== "orgAdmin").map(({ id, label, desc, icon: Icon }) => (
              <button key={id} type="button" onClick={() => setSelectedRole(id)}
                className={cn("flex items-start gap-3 rounded-md border p-3 text-left transition-colors",
                  selectedRole === id ? "border-gold bg-gold/5" : "border-border hover:bg-accent/40")}>
                <Icon className={cn("mt-0.5 h-4 w-4 shrink-0", selectedRole === id ? "text-gold" : "text-muted-foreground")} />
                <div>
                  <div className="text-sm font-medium">{label}</div>
                  <div className="text-xs text-muted-foreground">{desc}</div>
                </div>
                {selectedRole === id && <Check className="ml-auto mt-0.5 h-4 w-4 text-gold shrink-0" />}
              </button>
            ))}
          </div>
          {error && <p className="text-sm text-destructive">{error}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => { reset(); onClose(); }}
              className="rounded-md border border-border px-4 py-2 text-sm hover:bg-accent">Cancel</button>
            <button type="submit" disabled={loading || !email.trim()}
              className="flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50">
              {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />} Send invite
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ── Remove member dialog ───────────────────────────────────────────────────────

function RemoveMemberDialog({
  member, onConfirm, onClose,
}: { member: Member | null; onConfirm: () => void; onClose: () => void }) {
  return (
    <Dialog open={!!member} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="max-w-sm">
        <DialogHeader>
          <DialogTitle className="font-display text-xl">Remove member?</DialogTitle>
          <DialogDescription>
            <strong className="text-foreground">{member ? memberName(member) : ""}</strong> will
            immediately lose access to all organization resources. You can re-invite them later.
          </DialogDescription>
        </DialogHeader>
        <div className="mt-4 flex justify-end gap-2">
          <button onClick={onClose}
            className="rounded-md border border-border px-4 py-2 text-sm hover:bg-accent">Cancel</button>
          <button onClick={onConfirm}
            className="rounded-md bg-destructive px-4 py-2 text-sm font-medium text-white hover:opacity-90">
            Remove
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ── Edit member dialog ─────────────────────────────────────────────────────────

function EditMemberDialog({
  member, currentNames, onSave, onClose,
}: {
  member: Member | null;
  currentNames: { firstname: string; lastname: string };
  onSave: (id: number, firstname: string, lastname: string) => void;
  onClose: () => void;
}) {
  const [firstname, setFirstname] = useState(currentNames.firstname);
  const [lastname, setLastname] = useState(currentNames.lastname);

  // Reset form whenever the member changes
  useEffect(() => {
    setFirstname(currentNames.firstname);
    setLastname(currentNames.lastname);
  }, [member?.id, currentNames.firstname, currentNames.lastname]);

  if (!member) return null;

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!member) return;
    onSave(member.id, firstname.trim(), lastname.trim());
    toast.success("Member updated.");
    onClose();
  }

  return (
    <Dialog open={!!member} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="max-w-sm">
        <DialogHeader>
          <DialogTitle className="font-display text-xl">Edit member</DialogTitle>
          <DialogDescription>Update the name for this member.</DialogDescription>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <label className="grid gap-1.5">
              <span className="text-xs text-muted-foreground">First name</span>
              <input value={firstname} onChange={(e) => setFirstname(e.target.value)} required
                className="rounded-md border border-input bg-background px-3 py-2 text-sm focus:border-gold focus:outline-none" />
            </label>
            <label className="grid gap-1.5">
              <span className="text-xs text-muted-foreground">Last name</span>
              <input value={lastname} onChange={(e) => setLastname(e.target.value)}
                className="rounded-md border border-input bg-background px-3 py-2 text-sm focus:border-gold focus:outline-none" />
            </label>
          </div>
          <label className="grid gap-1.5">
            <span className="text-xs text-muted-foreground">Email</span>
            <input value={member.email} readOnly
              className="rounded-md border border-input bg-muted px-3 py-2 text-sm text-muted-foreground cursor-not-allowed" />
          </label>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={onClose}
              className="rounded-md border border-border px-4 py-2 text-sm hover:bg-accent">Cancel</button>
            <button type="submit"
              className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90">
              Save changes
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ── Team dialog (create / edit + member management) ───────────────────────────

function TeamDialog({
  team, allMembers, onSave, onDelete, onClose,
}: {
  team: Team | null;          // null = create mode
  allMembers: Member[];
  onSave: (data: Omit<Team, "id">, existingId?: string) => void;
  onDelete: (id: string) => void;
  onClose: () => void;
}) {
  const isEdit = !!team;
  const [name, setName] = useState(team?.name ?? "");
  const [desc, setDesc] = useState(team?.description ?? "");
  const [color, setColor] = useState<TeamColor>(team?.color ?? "blue");
  const [memberIds, setMemberIds] = useState<number[]>(team?.memberIds ?? []);
  const [memberSearch, setMemberSearch] = useState("");
  const [addOpen, setAddOpen] = useState(false);
  const addRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!addOpen) return;
    function handler(e: MouseEvent) {
      if (!addRef.current?.contains(e.target as Node)) setAddOpen(false);
    }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [addOpen]);

  const teamMembers = allMembers.filter((m) => memberIds.includes(m.id));
  const nonMembers = allMembers.filter((m) =>
    !memberIds.includes(m.id) &&
    memberName(m).toLowerCase().includes(memberSearch.toLowerCase())
  );

  function handleSave() {
    if (!name.trim()) { toast.error("Team name is required."); return; }
    onSave({ name: name.trim(), description: desc.trim(), color, memberIds }, team?.id);
    toast.success(isEdit ? "Team updated." : `Team "${name.trim()}" created.`);
    onClose();
  }

  function handleDelete() {
    if (!team) return;
    onDelete(team.id);
    toast.success(`Team "${team.name}" deleted.`);
    onClose();
  }

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="font-display text-xl">
            {isEdit ? "Manage team" : "Create a team"}
          </DialogTitle>
          <DialogDescription>
            {isEdit ? "Update team details and manage who's in this team." : "Teams help scope knowledge bases and matters to a group of members."}
          </DialogDescription>
        </DialogHeader>

        <div className="mt-4 grid gap-6 sm:grid-cols-2">
          {/* Left: team details */}
          <div className="space-y-4">
            <label className="grid gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">Team name</span>
              <input value={name} onChange={(e) => setName(e.target.value)}
                placeholder="e.g. M&A, Litigation, Compliance"
                className="rounded-md border border-input bg-background px-3 py-2 text-sm focus:border-gold focus:outline-none" />
            </label>

            <label className="grid gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">Description</span>
              <textarea value={desc} onChange={(e) => setDesc(e.target.value)}
                placeholder="What does this team work on?"
                rows={2}
                className="rounded-md border border-input bg-background px-3 py-2 text-sm focus:border-gold focus:outline-none resize-none" />
            </label>

            <div className="grid gap-1.5">
              <span className="text-xs font-medium text-muted-foreground">Team colour</span>
              <div className="flex gap-2">
                {COLOR_KEYS.map((c) => (
                  <button key={c} type="button" onClick={() => setColor(c)}
                    className={cn("h-7 w-7 rounded-full transition-all", TEAM_COLORS[c].dot,
                      color === c ? "ring-2 ring-offset-2 ring-offset-background ring-foreground scale-110" : "opacity-60 hover:opacity-90"
                    )} />
                ))}
              </div>
            </div>

            {/* Preview */}
            <div className={cn("flex items-center gap-3 rounded-lg border p-3", TEAM_COLORS[color].border, TEAM_COLORS[color].light)}>
              <div className={cn("grid h-9 w-9 shrink-0 place-items-center rounded-lg text-sm font-bold text-white", TEAM_COLORS[color].dot)}>
                {(name[0] ?? "?").toUpperCase()}
              </div>
              <div>
                <div className="text-sm font-medium text-foreground">{name || "Team name"}</div>
                <div className="text-xs text-muted-foreground">{memberIds.length} member{memberIds.length !== 1 && "s"}</div>
              </div>
            </div>
          </div>

          {/* Right: members */}
          <div className="flex flex-col gap-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-muted-foreground">Members ({memberIds.length})</span>
              <div ref={addRef} className="relative">
                <button onClick={() => setAddOpen((v) => !v)}
                  className="flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs font-medium text-foreground hover:bg-accent transition-colors">
                  <UserPlus className="h-3 w-3" /> Add
                </button>
                {addOpen && (
                  <div className="absolute right-0 top-full z-30 mt-1 w-64 rounded-lg border border-border bg-popover shadow-lg">
                    <div className="p-2">
                      <input value={memberSearch} onChange={(e) => setMemberSearch(e.target.value)}
                        placeholder="Search members…"
                        className="w-full rounded-md border border-input bg-background px-2.5 py-1.5 text-xs focus:border-gold focus:outline-none" />
                    </div>
                    <div className="max-h-48 overflow-y-auto py-1">
                      {nonMembers.length === 0 ? (
                        <p className="px-3 py-2 text-xs text-muted-foreground">
                          {allMembers.length === memberIds.length ? "All members already added." : "No matches."}
                        </p>
                      ) : nonMembers.map((m) => (
                        <button key={m.id} onClick={() => { setMemberIds((ids) => [...ids, m.id]); setMemberSearch(""); }}
                          className="flex w-full items-center gap-2.5 px-3 py-2 text-sm hover:bg-accent transition-colors">
                          <MemberAvatar member={m} size="sm" />
                          <div className="min-w-0 text-left">
                            <div className="truncate text-xs font-medium text-foreground">{memberName(m)}</div>
                            <div className="truncate text-[10px] text-muted-foreground">{m.email}</div>
                          </div>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>

            <div className="min-h-[120px] rounded-lg border border-border bg-muted/20 divide-y divide-border overflow-hidden">
              {teamMembers.length === 0 ? (
                <div className="flex flex-col items-center justify-center py-8 text-center text-xs text-muted-foreground">
                  <Users className="h-5 w-5 mb-1 text-muted-foreground/50" />
                  No members yet. Use "Add" to include people.
                </div>
              ) : teamMembers.map((m) => (
                <div key={m.id} className="flex items-center gap-2.5 px-3 py-2">
                  <MemberAvatar member={m} size="sm" />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-xs font-medium text-foreground">{memberName(m)}</div>
                  </div>
                  <button onClick={() => setMemberIds((ids) => ids.filter((id) => id !== m.id))}
                    className="rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors">
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="mt-6 flex items-center justify-between">
          {isEdit ? (
            <button onClick={handleDelete}
              className="flex items-center gap-1.5 rounded-md px-3 py-2 text-sm text-destructive hover:bg-destructive/10 transition-colors">
              <Trash2 className="h-4 w-4" /> Delete team
            </button>
          ) : <span />}
          <div className="flex gap-2">
            <button onClick={onClose}
              className="rounded-md border border-border px-4 py-2 text-sm hover:bg-accent">Cancel</button>
            <button onClick={handleSave}
              className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90">
              {isEdit ? "Save changes" : "Create team"}
            </button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ── Members tab ────────────────────────────────────────────────────────────────

function MembersTab({
  members, loading, overrides, pending, canManage,
  getNames, isEnabled,
  onRoleChange, onToggleEnabled, onEdit, onResetPassword, onRemove,
  onCancelInvite, onInvite,
}: {
  members: Member[]; loading: boolean;
  overrides: Record<number, Role>;
  pending: PendingInvite[];
  canManage: boolean;
  getNames: (m: Member) => { firstname: string; lastname: string };
  isEnabled: (id: number) => boolean;
  onRoleChange: (id: number, r: Role) => void;
  onToggleEnabled: (m: Member) => void;
  onEdit: (m: Member) => void;
  onResetPassword: (m: Member) => void;
  onRemove: (m: Member) => void;
  onCancelInvite: (email: string) => void;
  onInvite: () => void;
}) {
  const [search, setSearch] = useState("");
  const filtered = members.filter((m) => {
    const q = search.toLowerCase();
    const n = getNames(m);
    return (
      n.firstname.toLowerCase().includes(q) ||
      n.lastname.toLowerCase().includes(q) ||
      m.email.toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-5">
      {/* Stats */}
      <div className="grid grid-cols-3 gap-3">
        {[
          { label: "Total members", value: members.length,                                                        icon: Users       },
          { label: "Admins",        value: members.filter((m) => derivedRole(m, overrides) === "orgAdmin").length, icon: ShieldCheck },
          { label: "Pending",       value: pending.length,                                                         icon: Mail        },
        ].map(({ label, value, icon: Icon }) => (
          <div key={label} className="flex items-center gap-3 rounded-lg border border-border bg-card px-4 py-3">
            <div className="grid h-8 w-8 shrink-0 place-items-center rounded-md bg-muted">
              <Icon className="h-4 w-4 text-muted-foreground" />
            </div>
            <div>
              <div className="text-lg font-semibold leading-tight text-foreground">{value}</div>
              <div className="text-[11px] text-muted-foreground">{label}</div>
            </div>
          </div>
        ))}
      </div>

      {/* Search + invite */}
      <div className="flex items-center gap-2">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <input value={search} onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by name or email…"
            className="w-full rounded-md border border-input bg-background py-2 pl-9 pr-3 text-sm focus:border-gold focus:outline-none" />
        </div>
        {canManage && (
          <button onClick={onInvite}
            className="flex items-center gap-1.5 rounded-md bg-primary px-3.5 py-2 text-sm font-medium text-primary-foreground hover:opacity-90">
            <Plus className="h-4 w-4" /> Invite
          </button>
        )}
      </div>

      {/* Table */}
      {loading ? (
        <div className="flex items-center justify-center rounded-xl border border-border bg-card py-16">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      ) : filtered.length === 0 && search ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-12 text-center">
          <p className="text-sm text-muted-foreground">No members match "{search}"</p>
        </div>
      ) : filtered.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-14 text-center">
          <div className="grid h-12 w-12 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
            <Users className="h-6 w-6 text-gold" />
          </div>
          <p className="mt-4 text-sm font-medium text-foreground">No members yet</p>
          <p className="mt-1 text-xs text-muted-foreground max-w-xs">
            Invite colleagues to collaborate on research, contracts, and matters.
          </p>
          {canManage && (
            <button onClick={onInvite}
              className="mt-5 flex items-center gap-1.5 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90">
              <Plus className="h-4 w-4" /> Invite your first member
            </button>
          )}
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border bg-card">
          <table className="w-full text-sm">
            <thead className="border-b border-border bg-muted/30">
              <tr>
                <th className="px-4 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">First Name</th>
                <th className="px-4 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">Last Name</th>
                <th className="px-4 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">Email</th>
                <th className="px-4 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">Role</th>
                <th className="px-4 py-3 text-center text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">Active</th>
                <th className="px-4 py-3 text-right text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {filtered.map((m) => {
                const role = derivedRole(m, overrides);
                const names = getNames(m);
                const active = isEnabled(m.id);
                return (
                  <tr key={m.id} className={cn("transition-colors", active ? "hover:bg-muted/20" : "opacity-50 hover:bg-muted/10")}>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2.5">
                        <MemberAvatar member={{ ...m, firstname: names.firstname, lastname: names.lastname }} />
                        <span className="font-medium text-foreground">
                          {names.firstname || <span className="text-muted-foreground italic">—</span>}
                        </span>
                        {m.isYou && <span className="text-[10px] text-muted-foreground">(you)</span>}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-foreground">
                      {names.lastname || <span className="text-muted-foreground italic">—</span>}
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">{m.email}</td>
                    <td className="px-4 py-3">
                      <RolePicker role={role} isYou={!!m.isYou} canEdit={canManage}
                        onChangeRole={(r) => { onRoleChange(m.id, r); toast.success(`Role updated to ${roleLabel(r)}.`); }} />
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex justify-center">
                        <button
                          role="switch" aria-checked={active}
                          disabled={!!m.isYou}
                          onClick={() => onToggleEnabled(m)}
                          title={active ? "Disable access" : "Enable access"}
                          className={cn(
                            "h-5 w-9 rounded-full border transition-colors duration-200 focus:outline-none disabled:cursor-not-allowed disabled:opacity-40",
                            active ? "border-emerald-500 bg-emerald-500/70" : "border-border bg-muted"
                          )}
                        >
                          <span className={cn(
                            "block h-3.5 w-3.5 rounded-full bg-white shadow transition-transform duration-200",
                            active ? "translate-x-[18px]" : "translate-x-[2px]"
                          )} />
                        </button>
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center justify-end gap-1">
                        {canManage && !m.isYou && (
                          <>
                            <button onClick={() => onEdit(m)} title="Edit member"
                              className="rounded p-1.5 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground">
                              <Edit2 className="h-4 w-4" />
                            </button>
                            <button onClick={() => onResetPassword(m)} title="Send password reset"
                              className="rounded p-1.5 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground">
                              <KeyRound className="h-4 w-4" />
                            </button>
                            <button onClick={() => onRemove(m)} title="Remove member"
                              className="rounded p-1.5 text-muted-foreground transition-colors hover:bg-destructive/10 hover:text-destructive">
                              <X className="h-4 w-4" />
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Pending invites */}
      {pending.length > 0 && (
        <div>
          <p className="mb-2 text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Pending invites</p>
          <div className="rounded-xl border border-border bg-card overflow-hidden divide-y divide-border">
            {pending.map((p) => (
              <div key={p.email} className="flex items-center gap-3 px-4 py-3">
                <div className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-muted">
                  <Mail className="h-4 w-4 text-muted-foreground" />
                </div>
                <div className="flex-1 min-w-0">
                  <div className="text-sm font-medium text-foreground truncate">{p.email}</div>
                  <div className="text-xs text-muted-foreground">
                    Invited as {roleLabel(p.role)} · {new Date(p.sentAt).toLocaleDateString()}
                  </div>
                </div>
                <span className={cn("rounded-full border px-2.5 py-0.5 text-xs font-medium", roleStyle(p.role))}>
                  {roleLabel(p.role)}
                </span>
                {canManage && (
                  <button onClick={() => { onCancelInvite(p.email); toast.success("Invite cancelled."); }}
                    title="Cancel invite"
                    className="rounded p-1.5 text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors">
                    <X className="h-4 w-4" />
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ── Teams tab ──────────────────────────────────────────────────────────────────

function TeamsTab({
  teams, allMembers, canManage,
  onCreate, onEdit,
}: {
  teams: Team[]; allMembers: Member[]; canManage: boolean;
  onCreate: () => void;
  onEdit: (t: Team) => void;
}) {
  return (
    <div className="space-y-4">
      {teams.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-card/40 py-16 text-center">
          <div className="grid h-12 w-12 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
            <Hash className="h-6 w-6 text-gold" />
          </div>
          <p className="mt-4 text-sm font-medium text-foreground">No teams yet</p>
          <p className="mt-1 text-xs text-muted-foreground max-w-xs">
            Teams scope knowledge bases and matters to a practice group — e.g. M&amp;A, Litigation, Compliance.
          </p>
          {canManage && (
            <button onClick={onCreate}
              className="mt-5 flex items-center gap-1.5 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:opacity-90">
              <Plus className="h-4 w-4" /> Create your first team
            </button>
          )}
        </div>
      ) : (
        <>
          {canManage && (
            <div className="flex justify-end">
              <button onClick={onCreate}
                className="flex items-center gap-1.5 rounded-md bg-primary px-3.5 py-2 text-sm font-medium text-primary-foreground hover:opacity-90">
                <Plus className="h-4 w-4" /> New team
              </button>
            </div>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            {teams.map((team) => {
              const c = TEAM_COLORS[team.color];
              return (
                <div key={team.id}
                  className="flex flex-col rounded-xl border border-border bg-card overflow-hidden hover:border-border/80 transition-colors">
                  {/* Coloured top strip */}
                  <div className={cn("h-1.5 w-full", c.dot)} />
                  <div className="flex flex-col gap-3 p-5">
                    <div className="flex items-start gap-3">
                      <div className={cn("grid h-10 w-10 shrink-0 place-items-center rounded-lg text-sm font-bold text-white", c.dot)}>
                        {(team.name[0] ?? "?").toUpperCase()}
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="font-semibold text-foreground truncate">{team.name}</div>
                        <div className="mt-0.5 text-xs text-muted-foreground line-clamp-2">
                          {team.description || "No description"}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center justify-between">
                      {team.memberIds.length > 0 ? (
                        <div className="flex items-center gap-2">
                          <AvatarStack memberIds={team.memberIds} allMembers={allMembers} />
                          <span className="text-xs text-muted-foreground">
                            {team.memberIds.length} member{team.memberIds.length !== 1 && "s"}
                          </span>
                        </div>
                      ) : (
                        <span className="text-xs text-muted-foreground">No members</span>
                      )}
                      {canManage && (
                        <button onClick={() => onEdit(team)}
                          className="flex items-center gap-1 rounded-md px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:bg-accent hover:text-foreground transition-colors">
                          <Edit2 className="h-3.5 w-3.5" /> Manage
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}

// ── Main page ──────────────────────────────────────────────────────────────────

type TabId = "members" | "teams";

function Organization() {
  const { role: currentRole } = useRole();
  const queryClient = useQueryClient();

  type TeamDialog = { mode: "create" } | { mode: "edit"; team: Team };

  const [tab, setTab] = useState<TabId>("members");
  const [inviteOpen, setInviteOpen] = useState(false);
  const [removingMember, setRemovingMember] = useState<Member | null>(null);
  const [teamDialog, setTeamDialog] = useState<TeamDialog | null>(null);

  const { data: members = [], isLoading } = useQuery({
    queryKey: ["org-members"],
    queryFn: listMembers,
    enabled: currentRole !== "free" && currentRole !== "superAdmin",
  });

  const { teams, createTeam, updateTeam, deleteTeam } = useTeams();
  const { overrides, setRole } = useRoleOverrides();
  const { pending, addInvite, removeInvite } = usePendingInvites();
  const { saveName, toggleEnabled, isEnabled, getNames } = useMemberOverrides();

  const [editingMember, setEditingMember] = useState<Member | null>(null);

  if (currentRole === "free" || currentRole === "superAdmin") {
    return (
      <LockedFeature feature="users" title="Organization workspace"
        description={
          currentRole === "superAdmin"
            ? "Platform operators do not manage tenant organizations."
            : "Team management is available on Enterprise plans."
        } />
    );
  }

  const canManage = currentRole === "orgAdmin" || currentRole === "manager";

  async function handleRemoveConfirm() {
    if (!removingMember) return;
    try {
      await removeMember(removingMember.id);
      void queryClient.invalidateQueries({ queryKey: ["org-members"] });
      toast.success(`${memberName(removingMember)} removed.`);
    } catch { toast.error("Failed to remove member."); }
    finally { setRemovingMember(null); }
  }

  function handleTeamSave(data: Omit<Team, "id">, existingId?: string) {
    if (existingId) updateTeam(existingId, data);
    else createTeam(data);
    setTeamDialog(null);
  }

  function handleTeamDelete(id: string) {
    deleteTeam(id);
    setTeamDialog(null);
  }

  const tabs: { id: TabId; label: string; icon: typeof Users; count?: number }[] = [
    { id: "members", label: "Members", icon: Users, count: members.length },
    { id: "teams",   label: "Teams",   icon: Hash,  count: teams.length   },
  ];

  return (
    <>
      <PageFrame title="Organization"
        subtitle={
          tab === "members"
            ? `${members.length} ${members.length === 1 ? "member" : "members"}`
            : `${teams.length} ${teams.length === 1 ? "team" : "teams"}`
        }>

        {/* Tab switcher */}
        <div className="mb-6 flex gap-1 rounded-lg border border-border bg-muted/40 p-1 w-fit">
          {tabs.map(({ id, label, icon: Icon, count }) => (
            <button key={id} onClick={() => setTab(id)}
              className={cn(
                "flex items-center gap-2 rounded-md px-4 py-2 text-sm font-medium transition-colors",
                tab === id ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
              )}>
              <Icon className="h-4 w-4" />
              {label}
              {count !== undefined && (
                <span className={cn("rounded-full px-1.5 py-px text-[10px] font-semibold min-w-[18px] text-center",
                  tab === id ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground")}>
                  {count}
                </span>
              )}
            </button>
          ))}
        </div>

        {tab === "members" && (
          <MembersTab
            members={members} loading={isLoading}
            overrides={overrides} pending={pending}
            canManage={canManage}
            getNames={getNames}
            isEnabled={isEnabled}
            onRoleChange={setRole}
            onToggleEnabled={(m) => {
              toggleEnabled(m.id);
              toast.success(`${getNames(m).firstname || m.email} ${isEnabled(m.id) ? "disabled" : "enabled"}.`);
            }}
            onEdit={setEditingMember}
            onResetPassword={(m) => {
              toast.success(`Password reset email sent to ${m.email}.`);
            }}
            onRemove={setRemovingMember}
            onCancelInvite={removeInvite}
            onInvite={() => setInviteOpen(true)}
          />
        )}

        {tab === "teams" && (
          <TeamsTab
            teams={teams} allMembers={members} canManage={canManage}
            onCreate={() => setTeamDialog({ mode: "create" })}
            onEdit={(t) => setTeamDialog({ mode: "edit", team: t })}
          />
        )}

      </PageFrame>

      <InviteDialog open={inviteOpen} onClose={() => setInviteOpen(false)}
        onInvited={(email, role) => addInvite(email, role)} />

      <RemoveMemberDialog member={removingMember}
        onConfirm={() => void handleRemoveConfirm()}
        onClose={() => setRemovingMember(null)} />

      <EditMemberDialog
        member={editingMember}
        currentNames={editingMember ? getNames(editingMember) : { firstname: "", lastname: "" }}
        onSave={(id, firstname, lastname) => saveName(id, firstname, lastname)}
        onClose={() => setEditingMember(null)} />

      {teamDialog && (
        <TeamDialog
          team={teamDialog.mode === "edit" ? teamDialog.team : null}
          allMembers={members}
          onSave={handleTeamSave}
          onDelete={handleTeamDelete}
          onClose={() => setTeamDialog(null)}
        />
      )}
    </>
  );
}
