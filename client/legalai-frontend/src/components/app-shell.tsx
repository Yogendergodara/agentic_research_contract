import { Link, useRouterState, useRouter } from "@tanstack/react-router";
import { useState, useEffect, useCallback, useRef, Fragment, type ReactNode } from "react";
import {
  Sparkles, Clock, BookOpen, FileText, Briefcase, FileSignature,
  Building2, Settings, CreditCard, Search, PanelLeftClose, PanelLeftOpen,
  Scale, Bot, Activity, Workflow, BarChart3, Network, Lock,
  Folder, Plus, LayoutDashboard, KeyRound, Users, Cpu,
  Server, ScrollText, LogOut, MessageSquare,
  Pin, PinOff, MoreHorizontal, Pencil, Upload, Archive, Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { cn } from "@/lib/utils";
import { CommandPalette } from "@/components/command-palette";
import { ShortcutHint } from "@/components/shortcut-hint";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem,
  DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useRole, can, type Feature, type Role } from "@/lib/rbac";
import { useAuth } from "@/lib/auth";
import { logout } from "@/lib/api/auth";
import {
  listSessions, deleteSession, shareSession, updateTitle,
  setSessionPinned, setSessionArchived, type SessionSummary,
} from "@/lib/api/sessions";

type NavItem = { to: string; label: string; icon: typeof Search; badge?: string; feature?: Feature; hideForRoles?: Role[] };

const NAV: { group: string; items: NavItem[] }[] = [
  {
    group: "Workspace",
    items: [
      { to: "/research", label: "New Research", icon: Sparkles, feature: "research" },
      { to: "/history", label: "History", icon: Clock },
    ],
  },
  {
    group: "Workspaces",
    items: [
      { to: "/contracts", label: "Contracts", icon: FileText, feature: "contracts" },
      { to: "/matters", label: "Matters", icon: Briefcase, feature: "matters" },
      { to: "/knowledge", label: "Knowledge Bases", icon: BookOpen, feature: "knowledge" },
      { to: "/templates", label: "Templates", icon: FileSignature },
    ],
  },
  {
    group: "Tools",
    items: [
      { to: "/agents", label: "AI Agents", icon: Bot, badge: "Ent", feature: "agents", hideForRoles: ["free", "pro"] },
      { to: "/regulatory", label: "Regulatory Watch", icon: Activity, feature: "regulatory" },
      { to: "/workflows", label: "Workflows", icon: Workflow, badge: "Ent", feature: "workflows", hideForRoles: ["free", "pro"] },
      { to: "/knowledge-graph", label: "Knowledge Graph", icon: Network, badge: "Ent", feature: "knowledge", hideForRoles: ["free", "pro"] },
      { to: "/analytics", label: "Analytics", icon: BarChart3, feature: "analytics" },
    ],
  },
  {
    group: "Account",
    items: [
      { to: "/organization", label: "Organization", icon: Building2, hideForRoles: ["free", "pro"] },
      { to: "/audit", label: "Audit Log", icon: ScrollText },
      { to: "/settings", label: "Settings", icon: Settings },
      { to: "/billing", label: "Billing", icon: CreditCard },
    ],
  },
];

const PLATFORM_NAV: { group: string; items: NavItem[] }[] = [
  {
    group: "Platform",
    items: [
      { to: "/admin", label: "Dashboard", icon: LayoutDashboard, feature: "tenantMgmt" },
      { to: "/admin/organizations", label: "Organizations", icon: Building2, feature: "tenantMgmt" },
      { to: "/admin/licenses", label: "Licenses", icon: KeyRound, feature: "tenantMgmt" },
      { to: "/admin/users", label: "Users", icon: Users, feature: "tenantMgmt" },
    ],
  },
  {
    group: "AI Infrastructure",
    items: [
      { to: "/admin/models", label: "AI Models", icon: Cpu, feature: "modelMgmt" },
      { to: "/admin/agents", label: "AI Agents", icon: Bot, feature: "modelMgmt" },
      { to: "/admin/corpus", label: "Legal Corpus", icon: BookOpen, feature: "modelMgmt" },
      { to: "/admin/infrastructure", label: "Infrastructure", icon: Server, feature: "modelMgmt" },
    ],
  },
  {
    group: "Observability",
    items: [
      { to: "/admin/analytics", label: "Platform Analytics", icon: BarChart3, feature: "tenantMgmt" },
      { to: "/admin/audit", label: "Audit Logs", icon: ScrollText, feature: "tenantMgmt" },
    ],
  },
  {
    group: "Account",
    items: [
      { to: "/settings", label: "Platform Settings", icon: Settings },
    ],
  },
];

export function AppShell({ children }: { children: ReactNode }) {
  const location = useRouterState({ select: (s) => s.location });
  const pathname = location.pathname;
  const currentSessionId = new URLSearchParams(location.search).get("sessionId");
  const [collapsed, setCollapsed] = useState(false);
  const { role } = useRole();
  const { user, clearAuth } = useAuth();
  const router = useRouter();
  const isPlatform = role === "superAdmin";
  const activeNav = isPlatform ? PLATFORM_NAV : NAV;

  const displayName = user?.name ?? user?.email?.split("@")[0] ?? "User";
  const initials = displayName.split(" ").map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  const isEnterprise = user?.license === "enterprise" || user?.license === "enterprise_custom";
  const headerLabel = isEnterprise && user?.tenantName ? user.tenantName : displayName;

  async function handleLogout() {
    try { await logout(); } catch { /* ignore */ }
    clearAuth();
    void router.navigate({ to: "/login", replace: true });
  }

  function handleNewResearch() {
    if (pathname === "/research") {
      window.dispatchEvent(new CustomEvent("research:new"));
    } else {
      sessionStorage.setItem("wantNewSession", "1");
      void router.navigate({ to: "/research" });
    }
  }

  function openPalette() {
    const ev = new KeyboardEvent("keydown", { key: "k", metaKey: true, ctrlKey: true });
    window.dispatchEvent(ev);
  }

  return (
    <div className="flex min-h-screen w-full bg-background text-foreground">
      <aside
        className={cn(
          "sticky top-0 z-30 hidden h-screen shrink-0 flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground transition-[width] duration-200 md:flex",
          collapsed ? "w-[68px]" : "w-[252px]"
        )}
      >
        <div className="flex h-16 items-center gap-3 border-b border-sidebar-border px-4">
          <div className="grid h-9 w-9 shrink-0 place-items-center rounded-md bg-gold/15 ring-1 ring-gold/30">
            <Scale className="h-4 w-4 text-gold" />
          </div>
          {!collapsed && (
            <div className="min-w-0">
              <div className="font-display text-[15px] leading-tight tracking-tight">Nyaya AI</div>
              <div className="text-[10px] uppercase tracking-[0.22em] text-sidebar-foreground/55">
                {isPlatform ? "Platform Console" : "AI Legal Intelligence"}
              </div>
            </div>
          )}
        </div>

        {!collapsed && (
          <div className="px-3 pt-3">
            <button
              onClick={openPalette}
              className="flex w-full items-center justify-between rounded-md border border-sidebar-border/80 bg-sidebar-accent/40 px-2.5 py-1.5 text-xs text-sidebar-foreground/70 hover:text-sidebar-foreground"
            >
              <span className="flex items-center gap-2"><Search className="h-3.5 w-3.5" /> Search · Commands</span>
              <ShortcutHint className="rounded border border-sidebar-border bg-sidebar px-1 py-px font-mono text-[9px]" />
            </button>
          </div>
        )}

        <nav className="flex-1 overflow-y-auto px-2 py-4">
          {activeNav.map((group, gi) => (
            <div key={group.group}>
              <div className="mb-5">
                {!collapsed && (
                  <div className="px-3 pb-2 text-[10px] font-medium uppercase tracking-[0.2em] text-sidebar-foreground/45">
                    {group.group}
                  </div>
                )}
                <ul className="space-y-0.5">
                  {group.items.filter((item) => !item.hideForRoles?.includes(role)).map((item) => {
                    const active = pathname === item.to || (item.to !== "/" && pathname.startsWith(item.to + "/"));
                    const Icon = item.icon;
                    const locked = item.feature ? !can(role, item.feature) : false;
                    const isNewResearch = item.to === "/research" && !isPlatform;
                    return (
                      <Fragment key={item.to}>
                        <li>
                          {isNewResearch ? (
                            <Link
                              to="/research"
                              onClick={(e) => { e.preventDefault(); handleNewResearch(); }}
                              className="group flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors text-sidebar-foreground/80 hover:bg-sidebar-accent/60 hover:text-sidebar-foreground"
                            >
                              <Icon className="h-4 w-4 shrink-0 text-sidebar-foreground/60 group-hover:text-gold" />
                              {!collapsed && <span className="flex-1 truncate">{item.label}</span>}
                            </Link>
                          ) : (
                            <Link
                              to={item.to}
                              className={cn(
                                "group flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
                                active
                                  ? "bg-sidebar-accent text-sidebar-foreground"
                                  : "text-sidebar-foreground/80 hover:bg-sidebar-accent/60 hover:text-sidebar-foreground",
                                locked && "opacity-55"
                              )}
                            >
                              <Icon className={cn("h-4 w-4 shrink-0", active ? "text-gold" : "text-sidebar-foreground/60 group-hover:text-gold")} />
                              {!collapsed && <span className="flex-1 truncate">{item.label}</span>}
                              {!collapsed && locked && <Lock className="h-3 w-3 text-sidebar-foreground/45" />}
                              {!collapsed && !locked && item.badge && (
                                <span className="rounded-sm border border-gold/40 px-1.5 py-px text-[9px] font-medium uppercase tracking-wider text-gold">
                                  {item.badge}
                                </span>
                              )}
                              {!collapsed && item.to === "/billing" && user?.license && (
                                <LicenseChip license={user.license} />
                              )}
                            </Link>
                          )}
                        </li>
                        {item.to === "/history" && !isPlatform && (
                          <RecentChatsNav
                            collapsed={collapsed}
                            isAuthenticated={!!user}
                            currentSessionId={currentSessionId}
                          />
                        )}
                      </Fragment>
                    );
                  })}
                </ul>
              </div>
              {gi === 0 && !isPlatform && <ProjectsNav collapsed={collapsed} role={role} pathname={pathname} />}
            </div>
          ))}
        </nav>

        <div className="border-t border-sidebar-border p-3">
          <button
            onClick={() => setCollapsed((c) => !c)}
            className="flex w-full items-center gap-3 rounded-md px-2 py-2 text-xs text-sidebar-foreground/70 hover:bg-sidebar-accent/60 hover:text-sidebar-foreground"
          >
            {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
            {!collapsed && <span>Collapse</span>}
          </button>
          {!collapsed && (
            <div className="mt-3 flex items-center gap-3 rounded-md bg-sidebar-accent/50 p-2.5">
              <div className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-gold/20 text-[11px] font-semibold text-gold ring-1 ring-gold/30">
                {initials || "U"}
              </div>
              <div className="min-w-0 flex-1">
                <div className="truncate text-xs font-medium text-sidebar-foreground">{displayName}</div>
                <div className="truncate text-[10px] text-sidebar-foreground/60">
                  {user?.email ?? "Nyaya AI"}
                </div>
              </div>
              <button
                onClick={() => void handleLogout()}
                className="ml-auto shrink-0 rounded p-1 text-sidebar-foreground/50 hover:bg-sidebar-accent hover:text-sidebar-foreground"
                title="Sign out"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </div>
      </aside>

      <main className="min-w-0 flex-1 flex flex-col">
        {/* Desktop header */}
        <header className="sticky top-0 z-20 hidden h-14 items-center justify-between gap-4 border-b border-border bg-background/90 px-6 backdrop-blur md:flex">
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <span className="font-medium text-foreground">{isPlatform ? "Platform" : "Workspace"}</span>
            <span className="text-border">/</span>
            <span>Overview</span>
          </div>
          {!isPlatform && user && (
            <div className="flex items-center gap-2 rounded-full border border-border bg-card px-1.5 py-1.5 shadow-elegant">
              <TenantAvatar logoUrl={user.logoUrl} isEnterprise={isEnterprise} initials={initials} />
              <span className="text-sm font-medium text-foreground">{headerLabel}</span>
            </div>
          )}
        </header>

        {/* Mobile header */}
        <div className="sticky top-0 z-20 flex h-10 items-center justify-between gap-2 border-b border-border bg-background/80 px-4 backdrop-blur md:hidden">
          <Link to="/" className="flex items-center gap-2 text-sm font-display">
            <Scale className="h-4 w-4 text-gold" /> Nyaya AI
          </Link>
          <button onClick={openPalette} className="flex items-center gap-1.5 rounded-md border border-border bg-card px-2 py-1 text-[11px] text-muted-foreground">
            <Search className="h-3 w-3" /> <ShortcutHint className="font-mono" />
          </button>
        </div>
        <div className="flex-1">{children}</div>
      </main>
      <CommandPalette />
    </div>
  );
}

function RecentChatsNav({ collapsed, isAuthenticated, currentSessionId }: {
  collapsed: boolean;
  isAuthenticated: boolean;
  currentSessionId: string | null;
}) {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [menuOpenId, setMenuOpenId] = useState<string | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const renameCancelled = useRef(false);
  const router = useRouter();

  const refresh = useCallback(() => { void listSessions(0, 5).then(setSessions); }, []);

  useEffect(() => {
    if (!isAuthenticated) { setSessions([]); return; }
    refresh();
    window.addEventListener("session:created", refresh);
    return () => window.removeEventListener("session:created", refresh);
  }, [isAuthenticated, refresh]);

  /** Leave a chat that was just deleted/archived while open. */
  function startNewChat() {
    if (window.location.pathname === "/research") {
      window.dispatchEvent(new CustomEvent("research:new"));
    } else {
      sessionStorage.setItem("wantNewSession", "1");
      void router.navigate({ to: "/research" });
    }
  }

  async function handleShare(s: SessionSummary) {
    const token = await shareSession(s.id);
    if (!token) { toast.error("Could not create share link"); return; }
    const url = `${window.location.origin}/share/${token}`;
    try {
      await navigator.clipboard.writeText(url);
      toast.success("Share link copied to clipboard");
    } catch {
      toast.message("Share link", { description: url });
    }
  }

  function beginRename(s: SessionSummary) {
    renameCancelled.current = false;
    setDraftTitle(s.title);
    setRenamingId(s.id);
  }

  async function commitRename() {
    const id = renamingId;
    const title = draftTitle.trim();
    setRenamingId(null);
    if (!id) return;
    const current = sessions.find((x) => x.id === id);
    if (!title || !current || title === current.title) return;
    setSessions((prev) => prev.map((x) => (x.id === id ? { ...x, title } : x)));
    const ok = await updateTitle(id, title);
    if (!ok) { toast.error("Could not rename chat"); refresh(); }
  }

  async function handlePinToggle(s: SessionSummary) {
    const ok = await setSessionPinned(s.id, !s.pinned);
    if (!ok) { toast.error("Could not update pin"); return; }
    refresh();
  }

  async function handleArchive(s: SessionSummary) {
    const ok = await setSessionArchived(s.id, true);
    if (!ok) { toast.error("Could not archive chat"); return; }
    if (currentSessionId === s.id) startNewChat();
    refresh();
    toast.success("Chat archived");
  }

  async function handleDelete(s: SessionSummary) {
    const ok = await deleteSession(s.id);
    if (!ok) { toast.error("Could not delete chat"); return; }
    if (currentSessionId === s.id) startNewChat();
    refresh();
    toast.success("Chat deleted");
  }

  if (sessions.length === 0) return null;

  return (
    <>
      {sessions.map((s) => {
        const active = currentSessionId === s.id;
        const menuOpen = menuOpenId === s.id;

        if (renamingId === s.id && !collapsed) {
          return (
            <li key={s.id}>
              <div className="flex items-center rounded-md py-1 pl-9 pr-3">
                <input
                  autoFocus
                  value={draftTitle}
                  onChange={(e) => setDraftTitle(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") e.currentTarget.blur();
                    if (e.key === "Escape") {
                      renameCancelled.current = true;
                      setRenamingId(null);
                    }
                  }}
                  onBlur={() => {
                    if (renameCancelled.current) { renameCancelled.current = false; return; }
                    void commitRename();
                  }}
                  onFocus={(e) => e.target.select()}
                  className="w-full rounded border border-sidebar-border bg-sidebar-accent/60 px-1.5 py-0.5 text-[12.5px] text-sidebar-foreground focus:outline-none focus:ring-1 focus:ring-gold/50"
                />
              </div>
            </li>
          );
        }

        return (
          <li key={s.id}>
            <div
              className={cn(
                "group/chat flex items-center rounded-md transition-colors",
                active
                  ? "bg-sidebar-accent text-sidebar-foreground"
                  : "text-sidebar-foreground/60 hover:bg-sidebar-accent/60 hover:text-sidebar-foreground"
              )}
            >
              <Link
                to="/research"
                search={{ sessionId: s.id }}
                className={cn(
                  "flex min-w-0 flex-1 items-center gap-2.5 py-1.5 text-[12.5px]",
                  collapsed ? "justify-center px-3" : "pl-9"
                )}
                title={collapsed ? s.title : undefined}
              >
                <MessageSquare className={cn(
                  "shrink-0",
                  collapsed ? "h-4 w-4" : "h-3 w-3",
                  active ? "text-gold/80" : "text-sidebar-foreground/40 group-hover/chat:text-gold/70"
                )} />
                {!collapsed && <span className="flex-1 truncate">{s.title}</span>}
              </Link>
              {!collapsed && (
                <div className="flex shrink-0 items-center gap-0.5 pr-1.5">
                  <button
                    onClick={() => void handlePinToggle(s)}
                    className={cn(
                      "grid h-5 w-5 place-items-center rounded text-sidebar-foreground/50 transition hover:bg-sidebar-accent hover:text-sidebar-foreground",
                      s.pinned || menuOpen ? "opacity-100" : "opacity-0 group-hover/chat:opacity-100"
                    )}
                    aria-label={s.pinned ? "Unpin chat" : "Pin chat"}
                    title={s.pinned ? "Unpin chat" : "Pin chat"}
                  >
                    <Pin className={cn("h-3 w-3", s.pinned && "fill-gold/80 text-gold")} />
                  </button>
                  <DropdownMenu open={menuOpen} onOpenChange={(o) => setMenuOpenId(o ? s.id : null)}>
                    <DropdownMenuTrigger asChild>
                      <button
                        className={cn(
                          "grid h-5 w-5 place-items-center rounded text-sidebar-foreground/50 transition hover:bg-sidebar-accent hover:text-sidebar-foreground",
                          menuOpen ? "opacity-100" : "opacity-0 group-hover/chat:opacity-100"
                        )}
                        aria-label="Chat options"
                        title="Chat options"
                      >
                        <MoreHorizontal className="h-3.5 w-3.5" />
                      </button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent
                      side="right"
                      align="start"
                      className="w-44"
                      onCloseAutoFocus={(e) => e.preventDefault()}
                    >
                      <DropdownMenuItem onSelect={() => void handleShare(s)}>
                        <Upload /> Share
                      </DropdownMenuItem>
                      <DropdownMenuItem onSelect={() => beginRename(s)}>
                        <Pencil /> Rename
                      </DropdownMenuItem>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem onSelect={() => void handlePinToggle(s)}>
                        {s.pinned ? <PinOff /> : <Pin />} {s.pinned ? "Unpin chat" : "Pin chat"}
                      </DropdownMenuItem>
                      <DropdownMenuItem onSelect={() => void handleArchive(s)}>
                        <Archive /> Archive
                      </DropdownMenuItem>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem
                        onSelect={() => void handleDelete(s)}
                        className="text-destructive focus:bg-destructive/10 focus:text-destructive"
                      >
                        <Trash2 /> Delete
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </div>
              )}
            </div>
          </li>
        );
      })}
    </>
  );
}

function LicenseChip({ license }: { license: string }) {
  const styles: Record<string, string> = {
    free:             "border-border text-sidebar-foreground/50",
    pro:              "border-gold/50 text-gold",
    enterprise:       "border-blue-400/50 text-blue-400",
    enterprise_custom: "border-violet-400/50 text-violet-400",
  };
  const cls = styles[license.toLowerCase()] ?? styles.free;
  return (
    <span className={cn("rounded-sm border px-1.5 py-px text-[9px] font-medium uppercase tracking-wider", cls)}>
      {license}
    </span>
  );
}

function TenantAvatar({ logoUrl, isEnterprise, initials }: {
  logoUrl?: string;
  isEnterprise: boolean;
  initials: string;
}) {
  const [imgFailed, setImgFailed] = useState(false);

  if (logoUrl && !imgFailed) {
    return (
      <img
        src={logoUrl}
        alt=""
        onError={() => setImgFailed(true)}
        className="h-7 w-7 shrink-0 rounded-full object-contain ring-1 ring-border"
      />
    );
  }

  return (
    <div className={`grid h-7 w-7 shrink-0 place-items-center rounded-full text-[10px] font-semibold ring-1 ${
      isEnterprise
        ? "bg-blue-500/10 text-blue-500 ring-blue-500/30"
        : "bg-gold/15 text-gold ring-gold/30"
    }`}>
      {isEnterprise ? <Building2 className="h-4 w-4" /> : (initials || "U")}
    </div>
  );
}

function ProjectsNav({ collapsed, role, pathname }: { collapsed: boolean; role: Role; pathname: string }) {
  const locked = !can(role, "projects");
  const projectsActive = pathname === "/projects" || pathname.startsWith("/projects/");
  return (
    <div className="mb-5">
      {!collapsed && (
        <div className="flex items-center justify-between px-3 pb-2">
          <span className="text-[10px] font-medium uppercase tracking-[0.2em] text-sidebar-foreground/45">Projects</span>
          <Link
            to="/projects"
            className="grid h-5 w-5 place-items-center rounded text-sidebar-foreground/50 hover:bg-sidebar-accent/60 hover:text-gold"
            aria-label="New project"
            title="New project"
          >
            <Plus className="h-3.5 w-3.5" />
          </Link>
        </div>
      )}
      <ul className="space-y-0.5">
        <li>
          <Link
            to="/projects"
            className={cn(
              "group flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
              projectsActive && pathname === "/projects"
                ? "bg-sidebar-accent text-sidebar-foreground"
                : "text-sidebar-foreground/80 hover:bg-sidebar-accent/60 hover:text-sidebar-foreground",
              locked && "opacity-55"
            )}
          >
            <Folder className={cn("h-4 w-4 shrink-0", projectsActive ? "text-gold" : "text-sidebar-foreground/60 group-hover:text-gold")} />
            {!collapsed && <span className="flex-1 truncate">All projects</span>}
            {!collapsed && locked && <Lock className="h-3 w-3 text-sidebar-foreground/45" />}
          </Link>
        </li>
      </ul>
    </div>
  );
}
