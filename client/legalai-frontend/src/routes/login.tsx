import { createFileRoute, useNavigate, Link } from "@tanstack/react-router";
import { useState } from "react";
import { z } from "zod";
import { Scale, Eye, EyeOff, Loader2, AlertCircle, ArrowRight, User, Building2 } from "lucide-react";
import { login, register } from "@/lib/api/auth";
import { useAuth } from "@/lib/auth";
import { resetGuestQueryCount } from "@/lib/guest-limit";
import { cn } from "@/lib/utils";

const loginSearch = z.object({
  mode: z.enum(["login", "register"]).optional().catch(undefined),
});

export const Route = createFileRoute("/login")({
  validateSearch: (s) => loginSearch.parse(s),
  head: () => ({
    meta: [
      { title: "Sign in — Nyaya AI" },
      { name: "description", content: "Sign in to your Nyaya AI account." },
    ],
  }),
  component: LoginPage,
});

type Tab = "login" | "register";
type AccountType = "individual" | "enterprise";

function LoginPage() {
  const navigate = useNavigate();
  const { mode: modeParam } = Route.useSearch();
  const { setAuth } = useAuth();
  const [tab, setTab] = useState<Tab>(modeParam === "register" ? "register" : "login");
  const [accountType, setAccountType] = useState<AccountType>("individual");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [orgName, setOrgName] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showForgot, setShowForgot] = useState(false);

  function switchTab(t: Tab) {
    setTab(t);
    setError(null);
    setAccountType("individual");
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim() || !password) return;
    if (tab === "register" && accountType === "enterprise" && !orgName.trim()) return;
    setError(null);
    setLoading(true);
    try {
      const res =
        tab === "login"
          ? await login({ emailId: email, password })
          : await register({
              emailId: email,
              password,
              firstname: firstName.trim() || undefined,
              lastname: lastName.trim() || undefined,
              ...(accountType === "enterprise" ? { orgName: orgName.trim() } : {}),
            });
      setAuth(res.user);
      resetGuestQueryCount();
      void navigate({ to: "/research" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  const isEnterprise = tab === "register" && accountType === "enterprise";

  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center bg-background px-4">
      {/* Subtle radial glow */}
      <div className="pointer-events-none absolute inset-0 overflow-hidden">
        <div className="absolute left-1/2 top-0 h-[500px] w-[700px] -translate-x-1/2 rounded-full bg-gold/5 blur-[120px]" />
      </div>

      <div className="relative w-full max-w-[400px]">
        {/* Logo */}
        <div className="mb-8 flex flex-col items-center gap-3 text-center">
          <Link to="/" className="flex items-center gap-2.5 group">
            <div className="grid h-10 w-10 place-items-center rounded-xl bg-gold/15 ring-1 ring-gold/30 transition group-hover:bg-gold/20">
              <Scale className="h-5 w-5 text-gold" />
            </div>
            <span className="font-display text-xl tracking-tight text-foreground">Nyaya AI</span>
          </Link>
          <div className="text-[10px] uppercase tracking-[0.3em] text-muted-foreground">
            AI Legal Intelligence Platform
          </div>
        </div>

        {/* Card */}
        <div className="rounded-2xl border border-border bg-card shadow-elegant">
          {/* Tabs */}
          <div className="grid grid-cols-2 gap-px rounded-t-2xl border-b border-border bg-border">
            {(["login", "register"] as Tab[]).map((t) => (
              <button
                key={t}
                onClick={() => switchTab(t)}
                className={cn(
                  "rounded-t-2xl py-3.5 text-sm font-medium transition-colors",
                  t === "login" && "rounded-tr-none",
                  t === "register" && "rounded-tl-none",
                  tab === t
                    ? "bg-card text-foreground"
                    : "bg-secondary/60 text-muted-foreground hover:text-foreground",
                )}
              >
                {t === "login" ? "Sign in" : "Create account"}
              </button>
            ))}
          </div>

          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4 p-6">

            {/* Account type toggle — register only */}
            {tab === "register" && (
              <div className="flex gap-1 rounded-lg border border-border bg-background p-1">
                <button
                  type="button"
                  onClick={() => { setAccountType("individual"); setOrgName(""); setError(null); }}
                  className={cn(
                    "flex flex-1 items-center justify-center gap-2 rounded-md py-2 text-[12.5px] font-medium transition-colors",
                    accountType === "individual"
                      ? "bg-card text-foreground shadow-sm ring-1 ring-border"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  <User className="h-3.5 w-3.5" />
                  Individual
                </button>
                <button
                  type="button"
                  onClick={() => { setAccountType("enterprise"); setError(null); }}
                  className={cn(
                    "flex flex-1 items-center justify-center gap-2 rounded-md py-2 text-[12.5px] font-medium transition-colors",
                    accountType === "enterprise"
                      ? "bg-card text-foreground shadow-sm ring-1 ring-border"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  <Building2 className="h-3.5 w-3.5" />
                  Enterprise
                </button>
              </div>
            )}

            {/* Enterprise: org name */}
            {isEnterprise && (
              <Field label="Organization name" htmlFor="orgName">
                <input
                  id="orgName"
                  type="text"
                  autoComplete="organization"
                  placeholder="Khaitan & Co."
                  required
                  value={orgName}
                  onChange={(e) => setOrgName(e.target.value)}
                  className={inputCls}
                />
              </Field>
            )}

            {/* First name + Last name side by side */}
            {tab === "register" && (
              <div className="grid grid-cols-2 gap-3">
                <Field label="First name" htmlFor="firstName">
                  <input
                    id="firstName"
                    type="text"
                    autoComplete="given-name"
                    placeholder="Aarav"
                    value={firstName}
                    onChange={(e) => setFirstName(e.target.value)}
                    className={inputCls}
                  />
                </Field>
                <Field label="Last name" htmlFor="lastName">
                  <input
                    id="lastName"
                    type="text"
                    autoComplete="family-name"
                    placeholder="Sharma"
                    value={lastName}
                    onChange={(e) => setLastName(e.target.value)}
                    className={inputCls}
                  />
                </Field>
              </div>
            )}

            <Field label="Email address" htmlFor="email">
              <input
                id="email"
                type="email"
                autoComplete="email"
                placeholder={isEnterprise ? "you@firm.com" : "you@example.com"}
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className={inputCls}
              />
            </Field>

            <Field label="Password" htmlFor="password">
              <div className="relative">
                <input
                  id="password"
                  type={showPw ? "text" : "password"}
                  autoComplete={tab === "login" ? "current-password" : "new-password"}
                  placeholder="••••••••"
                  required
                  minLength={tab === "register" ? 8 : undefined}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className={cn(inputCls, "pr-10")}
                />
                <button
                  type="button"
                  onClick={() => setShowPw((v) => !v)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                  aria-label={showPw ? "Hide password" : "Show password"}
                >
                  {showPw ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </Field>

            {tab === "login" && (
              <div className="flex flex-col items-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowForgot((v) => !v)}
                  className="text-[12px] text-muted-foreground hover:text-gold"
                >
                  Forgot password?
                </button>
                {showForgot && (
                  <div className="w-full rounded-lg border border-gold/30 bg-gold/5 px-3 py-2.5 text-[12px] text-foreground/80">
                    Password reset is handled by your administrator. Contact{" "}
                    <a href="mailto:support@nyaya.ai?subject=Password%20reset" className="text-gold hover:underline">
                      support@nyaya.ai
                    </a>{" "}
                    to recover access.
                  </div>
                )}
              </div>
            )}

            {isEnterprise && (
              <p className="rounded-lg border border-gold/30 bg-gold/5 px-3 py-2 text-[11.5px] text-foreground/70">
                An organization workspace will be created and you'll be set as the admin.
              </p>
            )}

            {error && (
              <div className="flex items-start gap-2 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2.5 text-[12.5px] text-red-600">
                <AlertCircle className="mt-px h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={loading || !email || !password || (isEnterprise && !orgName.trim())}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-primary py-2.5 text-sm font-medium text-primary-foreground transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <>
                  {tab === "login" ? "Sign in" : isEnterprise ? "Create organization" : "Create account"}
                  <ArrowRight className="h-4 w-4" />
                </>
              )}
            </button>

            <div className="mt-7 flex flex-col items-center gap-2 border-t border-border pt-5">
              <span className="text-[11px] text-muted-foreground">A product by</span>
              <img src="/miniorange-logo.svg" alt="miniOrange" style={{ height: 28, width: "auto" }} />
            </div>
          </form>

          {tab === "login" && (
            <div className="border-t border-border px-6 py-4 text-center text-[12px] text-muted-foreground">
              Don&apos;t have an account?{" "}
              <button onClick={() => switchTab("register")} className="text-gold hover:underline">
                Create one
              </button>
            </div>
          )}
          {tab === "register" && (
            <div className="border-t border-border px-6 py-4 text-center text-[12px] text-muted-foreground">
              Already have an account?{" "}
              <button onClick={() => switchTab("login")} className="text-gold hover:underline">
                Sign in
              </button>
            </div>
          )}
        </div>

        {/* Footer */}
        <p className="mt-6 text-center text-[11px] text-muted-foreground">
          By continuing you agree to our{" "}
          <span className="cursor-pointer hover:text-foreground">Terms</span> &amp;{" "}
          <span className="cursor-pointer hover:text-foreground">Privacy Policy</span>
          <br />
          <span className="mt-1 block">SOC 2 · ISO 27001 · DPDP-ready</span>
        </p>
      </div>

      {/* Bottom back link */}
      <Link
        to="/"
        className="absolute bottom-6 text-[11px] text-muted-foreground hover:text-foreground"
      >
        ← Back to homepage
      </Link>
    </div>
  );
}

const inputCls =
  "w-full rounded-lg border border-border bg-background px-3.5 py-2.5 text-sm text-foreground placeholder:text-muted-foreground/60 transition focus:border-gold/50 focus:outline-none focus:ring-2 focus:ring-gold/20";

function Field({ label, htmlFor, children }: { label: string; htmlFor: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className="block text-[12.5px] font-medium text-foreground/80">
        {label}
      </label>
      {children}
    </div>
  );
}
