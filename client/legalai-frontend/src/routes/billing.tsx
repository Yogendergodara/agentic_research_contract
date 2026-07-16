import { createFileRoute } from "@tanstack/react-router";
import { Check } from "lucide-react";
import { PageFrame } from "./history";
import { useAuth } from "@/lib/auth";

export const Route = createFileRoute("/billing")({
  head: () => ({ meta: [{ title: "Billing & Plans — Nyaya AI" }] }),
  component: Billing,
});

const INDIVIDUAL_PLANS = [
  {
    key: "free",
    name: "Free",
    price: "₹0",
    cadence: "forever",
    blurb: "For individuals exploring legal research.",
    features: [
      "Legal research & judgment search",
      "Basic citation verification",
      "Contract review & policy knowledge base",
      "Document upload",
      "10 searches / day",
    ],
    cta: "Current plan",
  },
  {
    key: "pro",
    name: "Pro",
    price: "₹1,999",
    cadence: "/ user / month",
    blurb: "For lawyers, CAs, and CSs working solo.",
    features: [
      "Everything in Free",
      "Drafting assistant",
      "Matter management",
      "Regulatory monitoring",
      "500 queries / month",
    ],
    cta: "Upgrade to Pro",
    highlight: true,
  },
];

const ENTERPRISE_PLANS = [
  {
    key: "enterprise",
    name: "Enterprise",
    price: "₹9,999",
    cadence: "/ org / month",
    blurb: "For firms and SMEs collaborating on contracts & matters.",
    features: [
      "Everything in Pro",
      "Org workspace & team management",
      "Shared knowledge base",
      "Clause library",
      "AI Agents & Workflows",
      "5–50 users",
    ],
    cta: "Current plan",
  },
  {
    key: "enterprise_custom",
    name: "Enterprise Custom",
    price: "Custom",
    cadence: "annual",
    blurb: "For large organisations with compliance and SSO needs.",
    features: [
      "Everything in Enterprise",
      "Unlimited users",
      "SSO / SAML",
      "Audit logs & API access",
      "Enterprise connectors",
      "Dedicated support",
    ],
    cta: "Contact sales",
    highlight: true,
  },
];

const ENTERPRISE_LICENSES = new Set(["enterprise", "enterprise_custom"]);

function Billing() {
  const { user } = useAuth();
  const currentLicense = user?.license ?? "free";
  const isEnterpriseTier = ENTERPRISE_LICENSES.has(currentLicense);

  const plans = isEnterpriseTier ? ENTERPRISE_PLANS : INDIVIDUAL_PLANS;
  const tierLabel = isEnterpriseTier ? "Enterprise" : "Individual";
  const currentPlan = plans.find((p) => p.key === currentLicense) ?? plans[0];

  return (
    <PageFrame
      title="Billing & Plans"
      subtitle={`${tierLabel} · You are on the ${currentPlan.name} plan.`}
    >
      <div className="grid gap-4 sm:grid-cols-2 lg:max-w-3xl">
        {plans.map((p) => {
          const isCurrent = p.key === currentLicense;
          return (
            <article
              key={p.key}
              className={
                "flex flex-col rounded-lg border bg-card p-6 " +
                (isCurrent
                  ? "border-gold/60 shadow-elegant"
                  : p.highlight
                  ? "border-border/80"
                  : "border-border")
              }
            >
              {isCurrent && (
                <div className="mb-3 inline-flex w-fit items-center rounded-sm bg-gold/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-gold ring-1 ring-gold/30">
                  Your plan
                </div>
              )}
              <h3 className="font-display text-xl">{p.name}</h3>
              <div className="mt-2 flex items-baseline gap-1">
                <span className="font-display text-3xl">{p.price}</span>
                <span className="text-xs text-muted-foreground">{p.cadence}</span>
              </div>
              <p className="mt-2 text-sm text-muted-foreground">{p.blurb}</p>
              <ul className="mt-5 flex-1 space-y-2 text-sm">
                {p.features.map((f) => (
                  <li key={f} className="flex items-start gap-2">
                    <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gold" />
                    <span className="text-foreground/85">{f}</span>
                  </li>
                ))}
              </ul>
              <button
                type="button"
                disabled={isCurrent}
                onClick={() => {
                  if (isCurrent) return;
                  if (p.key === "enterprise" || p.cta.toLowerCase().includes("contact")) {
                    window.location.href = "mailto:sales@nyaya.ai?subject=Nyaya%20AI%20Enterprise%20Plan";
                    return;
                  }
                  window.location.href = "mailto:sales@nyaya.ai?subject=Nyaya%20AI%20Pro%20Upgrade";
                }}
                className={
                  "mt-6 w-full rounded-md px-3 py-2 text-sm font-medium transition " +
                  (isCurrent
                    ? "border border-border bg-secondary text-muted-foreground"
                    : "border border-border bg-card text-foreground hover:bg-accent")
                }
              >
                {isCurrent ? "Current plan" : p.cta}
              </button>
            </article>
          );
        })}
      </div>

      {!isEnterpriseTier && (
        <p className="mt-6 text-xs text-muted-foreground">
          Need team features?{" "}
          <a href="mailto:sales@nyaya.ai" className="text-gold hover:underline">
            Contact sales
          </a>{" "}
          to set up an organisation account.
        </p>
      )}
    </PageFrame>
  );
}
