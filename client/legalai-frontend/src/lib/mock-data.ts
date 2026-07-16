// Mock data for the Nyaya AI platform.

export const SUGGESTED_CHIPS = [
  "Research a judgment",
  "Review a contract",
  "Draft an NDA",
  "Analyze compliance",
  "Compare agreements",
  "Due diligence",
  "Find precedents",
];

export const PROMPT_SUGGESTIONS: { icon: string; text: string; mode: AiMode }[] = [
  { icon: "shield", text: "What are the obligations of a Data Fiduciary under the DPDP Act, 2023?", mode: "Research" },
  { icon: "draft", text: "Draft a mutual NDA for a healthcare SaaS company seated in Bengaluru.", mode: "Draft" },
  { icon: "review", text: "Review this MSA for indemnity risks and cap asymmetries.", mode: "Review" },
  { icon: "compare", text: "Compare DPDP Act, 2023 with GDPR cross-border transfer requirements.", mode: "Research" },
  { icon: "book", text: "Find precedents for breach of confidentiality in employment disputes.", mode: "Research" },
  { icon: "shield", text: "Map RBI's payment data localisation directive against DPDP Section 16.", mode: "Compliance" },
  { icon: "scale", text: "Summarise recent SEBI LODR amendments affecting material event disclosure.", mode: "Compliance" },
  { icon: "draft", text: "Generate a DPDP-aligned privacy policy for a fintech app.", mode: "Draft" },
];

export type AiMode = "Research" | "Draft" | "Review" | "Due Diligence" | "Compliance" | "Litigation";
export const AI_MODES: { id: AiMode; hint: string }[] = [
  { id: "Research", hint: "Statutes, judgments, precedents with citations" },
  { id: "Draft", hint: "Generate contracts, notices, memos" },
  { id: "Review", hint: "Risk-score documents and suggest redlines" },
  { id: "Due Diligence", hint: "Multi-document extraction and findings" },
  { id: "Compliance", hint: "Map obligations across regulators" },
  { id: "Litigation", hint: "Build case theory and authority chains" },
];

export type AuthorityBadge = "Binding" | "Persuasive" | "Overruled" | "Distinguished" | "Followed" | "Relied Upon";
export type CitationTreatment = "Followed" | "Distinguished" | "Overruled" | "Relied upon";
export type Citation = {
  id: string;
  title: string;
  court: string;
  year: number;
  cite: string;
  authority: "Binding" | "Persuasive" | "Distinguished";
  treatment?: CitationTreatment;
  badges?: AuthorityBadge[];
  similarity?: number; // 0-1
  relevance?: number;  // 0-1
};

export const SAMPLE_CITATIONS: Citation[] = [
  { id: "c1", title: "K.S. Puttaswamy v. Union of India", court: "Supreme Court of India", year: 2017, cite: "(2017) 10 SCC 1", authority: "Binding", treatment: "Followed", badges: ["Binding", "Followed"], similarity: 0.92, relevance: 0.96 },
  { id: "c2", title: "Justice K.S. Puttaswamy (Retd.) v. Union of India", court: "Supreme Court of India", year: 2018, cite: "(2019) 1 SCC 1", authority: "Binding", treatment: "Relied upon", badges: ["Binding", "Relied Upon"], similarity: 0.88, relevance: 0.93 },
  { id: "c3", title: "Shreya Singhal v. Union of India", court: "Supreme Court of India", year: 2015, cite: "(2015) 5 SCC 1", authority: "Binding", treatment: "Followed", badges: ["Binding", "Followed"], similarity: 0.74, relevance: 0.81 },
  { id: "c4", title: "Anuradha Bhasin v. Union of India", court: "Supreme Court of India", year: 2020, cite: "(2020) 3 SCC 637", authority: "Persuasive", treatment: "Distinguished", badges: ["Persuasive", "Distinguished"], similarity: 0.61, relevance: 0.7 },
];

export type Authority = { id: string; name: string; section?: string; type: "Statute" | "Regulation" | "Rule" };
export const SAMPLE_AUTHORITIES: Authority[] = [
  { id: "a1", name: "Digital Personal Data Protection Act, 2023", section: "Sec. 4–10", type: "Statute" },
  { id: "a2", name: "Information Technology Act, 2000", section: "Sec. 43A, 72A", type: "Statute" },
  { id: "a3", name: "SPDI Rules, 2011", type: "Regulation" },
];

// Structured AI answer (sectioned) used by Research page.
export const STRUCTURED_ANSWER = {
  summary: [
    "Under the DPDP Act, 2023, cross-border personal data transfers are permitted by default; the Central Government may restrict transfers to specific countries by notification (Section 16). This is a blacklist model, departing from the 2019 Bill's whitelist approach.",
    "Sectoral overlays — RBI's payment data localisation, SEBI's CSCRF — continue to apply and prevail where stricter. Data Fiduciaries must observe purpose limitation, security safeguards, and breach notification timelines.",
  ],
  applicableLaw: [
    { statute: "Digital Personal Data Protection Act, 2023", section: "Section 16(1)–(2)", regulation: "Cross-border transfers" },
    { statute: "Digital Personal Data Protection Act, 2023", section: "Section 8(4)–(5)", regulation: "Security safeguards" },
    { statute: "Reserve Bank of India Directive, 06.04.2018", section: "Para 2", regulation: "Payment data storage in India" },
    { statute: "Information Technology Act, 2000", section: "Section 43A", regulation: "Sensitive personal data" },
  ],
  practicalGuidance: [
    "Map every data flow by purpose, recipient and jurisdiction; identify which flows are governed by sectoral regulators in addition to DPDP.",
    "Insert transferee obligations into DPAs (purpose-limitation, audit rights, sub-processing controls, breach assistance within 72h).",
    "Maintain a notified-country watch-list aligned to MeitY orders. Re-route or onshore flows to listed countries on short notice.",
    "Confirm DPDP-compliant notice and consent capture mechanisms before any new cross-border processing activity.",
  ],
  risks: [
    { kind: "Litigation", level: "Medium", note: "Class-style complaints possible if breach disclosures are delayed beyond 72 hours." },
    { kind: "Compliance", level: "High", note: "Sectoral overlap with RBI directive on payment data — onshoring required for payment systems." },
    { kind: "Regulatory", level: "Medium", note: "Notified country list may change; transfers in flight must be re-routed within reasonable time." },
  ],
  reasoning: [
    "Parsed query: 'cross-border data transfer under DPDP'.",
    "Retrieved Section 16 of DPDP Act + IT Act 43A as primary statutes.",
    "Cross-checked RBI 2018 directive and SEBI CSCRF 2024 as sectoral overlays.",
    "Pulled Puttaswamy I & II to anchor proportionality reasoning.",
    "Ranked authorities by bindingness and recency; verified citation chains.",
    "Composed sectioned answer with grounded references [1]–[4].",
  ],
  contradictions: [
    { a: "DPDP Sec. 16 (blacklist)", b: "RBI 2018 directive (localisation)", note: "RBI rule is stricter — prevails for payment systems." },
    { a: "DPDP consent regime", b: "TRAI commercial-communications rules", note: "Overlap on opt-in for marketing communications." },
  ],
};

export type Thread = { id: string; title: string; updatedAt: string; preview: string; tag: string };
export const SAMPLE_HISTORY: Thread[] = [
  { id: "t1", title: "DPDP Act — cross-border data transfer obligations", updatedAt: "Today, 11:24", preview: "Section 16 read with Rule 12…", tag: "Research" },
  { id: "t2", title: "Review of MSA — Acme × Northwind", updatedAt: "Today, 09:02", preview: "Indemnity cap is asymmetric…", tag: "Contracts" },
  { id: "t3", title: "Draft NDA — mutual, India seat", updatedAt: "Yesterday", preview: "Carve-outs for residual knowledge…", tag: "Drafting" },
  { id: "t4", title: "Vodafone retrospective tax — current standing", updatedAt: "2 days ago", preview: "Post-2021 amendments…", tag: "Research" },
  { id: "t5", title: "SEBI LODR — material event thresholds", updatedAt: "Last week", preview: "Reg. 30 quantitative tests…", tag: "Compliance" },
];

export type Contract = {
  id: string;
  name: string;
  counterparty: string;
  type: string;
  status: "Under Review" | "Signed" | "Draft" | "Expired";
  risk: "Low" | "Medium" | "High";
  value: string;
  updated: string;
  expiry?: string;
  governingLaw?: string;
};
export const SAMPLE_CONTRACTS: Contract[] = [
  { id: "k1", name: "Master Services Agreement", counterparty: "Northwind Logistics", type: "MSA", status: "Under Review", risk: "High", value: "₹4.2 Cr", updated: "Today", expiry: "Mar 2027", governingLaw: "India" },
  { id: "k2", name: "Mutual Non-Disclosure Agreement", counterparty: "Helix Bio", type: "NDA", status: "Signed", risk: "Low", value: "—", updated: "3 days ago", expiry: "Aug 2026", governingLaw: "India" },
  { id: "k3", name: "Data Processing Addendum", counterparty: "Cloudwave Inc.", type: "DPA", status: "Under Review", risk: "Medium", value: "—", updated: "Yesterday", expiry: "Perpetual", governingLaw: "Singapore" },
  { id: "k4", name: "Share Purchase Agreement", counterparty: "Meridian Ventures", type: "SPA", status: "Draft", risk: "Medium", value: "₹62 Cr", updated: "Last week", expiry: "—", governingLaw: "India" },
  { id: "k5", name: "Employment Agreement — VP Eng", counterparty: "Internal", type: "Employment", status: "Signed", risk: "Low", value: "—", updated: "2 weeks ago", expiry: "—", governingLaw: "India" },
  { id: "k6", name: "Cloud Reseller Agreement", counterparty: "Vector Cloud LLP", type: "Reseller", status: "Expired", risk: "Medium", value: "₹1.1 Cr", updated: "1 month ago", expiry: "May 2026", governingLaw: "India" },
];

export const SAMPLE_CONTRACT_BODY = `MASTER SERVICES AGREEMENT

This Master Services Agreement ("Agreement") is entered into on 12 April 2026 between Northwind Logistics Pvt. Ltd. ("Client") and Acme Technologies Ltd. ("Service Provider").

1. SERVICES
The Service Provider shall provide the services described in one or more Statements of Work executed under this Agreement. Each SOW shall be governed by, and form part of, this Agreement.

2. FEES & PAYMENT
2.1 Fees are as set out in each SOW. Invoices are payable net 30 days.
2.2 Late payments shall accrue interest at 18% per annum.

3. CONFIDENTIALITY
Each party shall protect the Confidential Information of the other with the same degree of care it uses for its own confidential information, and in no event less than reasonable care.

4. INDEMNITY
4.1 The Service Provider shall indemnify the Client against all losses arising from (a) breach of confidentiality, (b) infringement of third-party intellectual property, and (c) gross negligence or wilful misconduct.
4.2 The Service Provider's aggregate liability under this Agreement shall not exceed the fees paid in the preceding twelve (12) months.

5. DATA PROTECTION
The parties shall comply with the Digital Personal Data Protection Act, 2023 and execute a Data Processing Addendum where personal data is processed.

6. TERM & TERMINATION
This Agreement shall remain in force for an initial period of three (3) years and shall renew for successive one-year terms unless terminated by either party on 60 days' written notice.

7. GOVERNING LAW & JURISDICTION
This Agreement shall be governed by the laws of India. The courts at Mumbai shall have exclusive jurisdiction.`;

export type Redline = {
  id: string;
  clause: string;
  severity: "Low" | "Medium" | "High";
  issue: string;
  suggestion: string;
  playbook: string;
};
export const SAMPLE_REDLINES: Redline[] = [
  { id: "rl1", clause: "Clause 4.2 — Liability cap", severity: "High", issue: "Cap is asymmetric and excludes Service Provider's indemnification obligations from the cap.", suggestion: "Carve out indemnities (IP infringement, confidentiality, data breach) and gross negligence/wilful misconduct from the cap.", playbook: "Firm Playbook v3.1 — Liability" },
  { id: "rl2", clause: "Clause 3 — Confidentiality", severity: "Medium", issue: "No survival period or carve-outs for trade secrets.", suggestion: "Add a 5-year survival post-termination; perpetual survival for trade secrets.", playbook: "Firm Playbook v3.1 — Confidentiality" },
  { id: "rl3", clause: "Clause 5 — Data Protection", severity: "High", issue: "References DPDP but does not require a DPA at execution; no breach notification SLA.", suggestion: "Mandate DPA on or before effective date; 48-hour breach notification with cooperation obligations.", playbook: "Firm Playbook v3.1 — DPDP" },
  { id: "rl4", clause: "Clause 6 — Term", severity: "Low", issue: "Auto-renewal without renegotiation window.", suggestion: "Insert a 90-day renegotiation window prior to each renewal.", playbook: "Firm Playbook v3.1 — Term" },
];

export const MISSING_CLAUSES = [
  "Force Majeure",
  "Anti-bribery & Anti-corruption",
  "Audit Rights",
  "Insurance",
  "Assignment & Change of Control",
];

export type Matter = {
  id: string;
  title: string;
  client: string;
  practice: string;
  stage: string;
  nextHearing?: string;
  lead: string;
};
export const SAMPLE_MATTERS: Matter[] = [
  { id: "m1", title: "ITAT Appeal — AY 2019-20", client: "Triton Steel Pvt. Ltd.", practice: "Tax", stage: "Hearing", nextHearing: "24 Jun, ITAT Mumbai", lead: "P. Iyer" },
  { id: "m2", title: "Arbitration — JV Termination", client: "Cobalt Industries", practice: "Disputes", stage: "Pleadings", nextHearing: "02 Jul, SIAC", lead: "A. Sharma" },
  { id: "m3", title: "M&A — Acquisition of Ridgeline", client: "Helix Bio", practice: "Corporate", stage: "Due Diligence", lead: "R. Kapoor" },
  { id: "m4", title: "DPDP Compliance Roll-out", client: "Cloudwave Inc.", practice: "Privacy", stage: "Advisory", lead: "S. Menon" },
];

export const MATTER_DETAIL_DOCS = [
  { id: "d1", name: "Statement of Facts.docx", updated: "Today", size: "118 KB" },
  { id: "d2", name: "Show-Cause Notice — 12 Jan 2025.pdf", updated: "Yesterday", size: "342 KB" },
  { id: "d3", name: "Authorities Compilation.pdf", updated: "3 days ago", size: "4.1 MB" },
  { id: "d4", name: "Client Brief — internal.docx", updated: "Last week", size: "76 KB" },
];

export const MATTER_HEARINGS = [
  { id: "h1", date: "24 Jun 2026", bench: "ITAT Mumbai · Bench C", purpose: "Final hearing", status: "Scheduled" },
  { id: "h2", date: "02 May 2026", bench: "ITAT Mumbai · Bench C", purpose: "Arguments — appellant", status: "Heard" },
  { id: "h3", date: "11 Mar 2026", bench: "ITAT Mumbai · Bench C", purpose: "Mention", status: "Heard" },
];

export const MATTER_TASKS = [
  { id: "tk1", title: "Compile case-law on Section 14A disallowance", owner: "P. Iyer", due: "20 Jun", status: "Open" },
  { id: "tk2", title: "File written submissions", owner: "A. Sharma", due: "22 Jun", status: "Open" },
  { id: "tk3", title: "Brief senior counsel", owner: "Partner", due: "23 Jun", status: "Open" },
  { id: "tk4", title: "Settle paper-book index", owner: "P. Iyer", due: "Done", status: "Closed" },
];

export const MATTER_TEAM = [
  { name: "Aarav Sharma", role: "Partner", initials: "AS" },
  { name: "Priya Iyer", role: "Senior Associate", initials: "PI" },
  { name: "Rohan Kapoor", role: "Associate", initials: "RK" },
  { name: "Senior Counsel", role: "Counsel", initials: "SC" },
];

export const MATTER_AI_INSIGHTS = {
  hearingPrep: [
    "Lead with Maxopp Investment Ltd. (2018) to anchor Section 14A reading.",
    "Distinguish Walfort Share & Stock Brokers — facts differ on tax-free income.",
    "Be prepared on Rule 8D apportionment formula given mixed-use funds.",
  ],
  chronology: [
    "12 Jan 2025 — Show-cause notice received.",
    "08 Feb 2025 — Reply filed; books produced.",
    "21 Mar 2025 — Assessment order under Section 143(3).",
    "14 May 2025 — Appeal preferred before CIT(A).",
    "02 Sep 2025 — Order of CIT(A); partial relief.",
    "30 Sep 2025 — Appeal filed before ITAT.",
  ],
  missingEvidence: [
    "Bank statements for FY 2018-19 (Q3 only on file).",
    "Board resolution authorising investments — referenced but not produced.",
    "Comparable assessments for sister concern — useful for parity argument.",
  ],
  deadlines: [
    { label: "Written submissions", date: "22 Jun 2026" },
    { label: "Brief to counsel", date: "23 Jun 2026" },
    { label: "Final hearing", date: "24 Jun 2026" },
  ],
  strategy: "Frame the case as one of mixed-use funds with documented earmarking; rely on Maxopp + South Indian Bank for the 'no exempt income, no disallowance' line. Keep a fallback on Rule 8D quantum.",
};

export type KnowledgeBase = { id: string; name: string; source: string; docs: number; access: string; updated: string };
export const SAMPLE_KB: KnowledgeBase[] = [
  { id: "kb1", name: "Firm Precedents — Corporate", source: "iManage DMS", docs: 1248, access: "Partners + Associates", updated: "Synced 2h ago" },
  { id: "kb2", name: "Clause Library — Commercial", source: "SharePoint", docs: 412, access: "All members", updated: "Synced 1d ago" },
  { id: "kb3", name: "Playbooks — MSA / DPA / NDA", source: "Internal", docs: 38, access: "Contracts team", updated: "Updated 3d ago" },
  { id: "kb4", name: "Regulatory Briefs — RBI/SEBI", source: "Confluence", docs: 286, access: "All members", updated: "Synced 5h ago" },
];

export type Template = { id: string; name: string; category: string; lastUsed: string };
export const SAMPLE_TEMPLATES: Template[] = [
  { id: "tp1", name: "Mutual NDA (India seat)", category: "NDA", lastUsed: "Yesterday" },
  { id: "tp2", name: "Cease & Desist — Trademark", category: "Notices", lastUsed: "Last week" },
  { id: "tp3", name: "Employment Agreement", category: "Employment", lastUsed: "3 days ago" },
  { id: "tp4", name: "SaaS Subscription Agreement", category: "SaaS", lastUsed: "Today" },
  { id: "tp5", name: "Founders' Agreement", category: "M&A", lastUsed: "2 weeks ago" },
  { id: "tp6", name: "Privacy Policy — DPDP-aligned", category: "Privacy", lastUsed: "5 days ago" },
  { id: "tp7", name: "Data Processing Addendum", category: "DPA", lastUsed: "1 week ago" },
  { id: "tp8", name: "Plaint — Civil Suit (CPC)", category: "Litigation", lastUsed: "Last month" },
];

export const MOCK_ANSWER_PARAGRAPHS = [
  "Under the Digital Personal Data Protection Act, 2023 (\"DPDP Act\"), cross-border transfer of personal data is permitted by default, subject to the Central Government's power under Section 16 to notify, by general or special order, the countries or territories to which transfers are restricted.",
  "This represents a notable departure from the position contemplated under the Personal Data Protection Bill, 2019, which adopted an opt-in / whitelist approach. The DPDP framework is a blacklist model: transfers are permitted unless the destination is specifically notified as restricted.",
  "Sectoral regulators retain the ability to impose additional or stricter localisation requirements. The RBI's 2018 directive on payment system data, and SEBI's CSCRF framework, continue to apply and are not displaced by the DPDP Act. Where a sectoral rule is stricter, the stricter rule prevails (Section 16(2)).",
  "Read together with K.S. Puttaswamy (2017) and the principle of proportionality, the Data Fiduciary remains obligated to ensure that transfers are necessary and proportionate to the specified purpose, with adequate contractual safeguards on the transferee.",
];

export const NORMAL_RESEARCH_STEPS = [
  "Analyzing your query",
  "Searching legal databases",
  "Reading sources",
  "Processing retrieved sources",
  "Drafting legal answer",
];

export const DEEP_RESEARCH_STEPS = [
  "Parsing query intent and jurisdiction",
  "Searching statutes and subordinate legislation",
  "Retrieving Supreme Court and High Court precedents",
  "Cross-checking sectoral regulator notifications",
  "Verifying citation chains and treatment",
  "Ranking authorities by relevance and bindingness",
  "Composing analysis with grounded citations",
];

export type Obligation = { id: string; party: string; description: string; due: string; severity: "Low" | "Medium" | "High" };
export const SAMPLE_OBLIGATIONS: Obligation[] = [
  { id: "o1", party: "Data Fiduciary", description: "Issue notice in plain language before processing", due: "Pre-collection", severity: "High" },
  { id: "o2", party: "Data Fiduciary", description: "Implement reasonable security safeguards (Sec. 8(5))", due: "Continuous", severity: "High" },
  { id: "o3", party: "Data Processor", description: "Process only on documented instructions", due: "Continuous", severity: "Medium" },
  { id: "o4", party: "Data Fiduciary", description: "Notify breach to Board and affected persons", due: "Within 72h", severity: "High" },
];

export type TimelineEvent = { id: string; date: string; label: string; kind: "filing" | "hearing" | "order" | "note" };
export const SAMPLE_TIMELINE: TimelineEvent[] = [
  { id: "e1", date: "11 Aug 2023", label: "DPDP Act receives Presidential assent", kind: "filing" },
  { id: "e2", date: "01 Jul 2024", label: "Draft DPDP Rules published for consultation", kind: "note" },
  { id: "e3", date: "14 Mar 2025", label: "Final DPDP Rules notified (phased)", kind: "order" },
  { id: "e4", date: "Q3 2026", label: "Full operationalisation expected", kind: "hearing" },
];

export type Agent = { id: string; name: string; description: string; runs: number; status: "Ready" | "Beta"; plan: "Enterprise" | "Enterprise Custom" };
export const SAMPLE_AGENTS: Agent[] = [
  { id: "ag1", name: "Contract Review Agent", description: "Risk-scores agreements, surfaces missing clauses, generates redlines against firm playbook.", runs: 1284, status: "Ready", plan: "Enterprise" },
  { id: "ag1b", name: "Contract Drafting Agent", description: "Drafts agreements from a brief — NDAs, MSAs, SOWs, DPAs — using firm playbook clauses and party-specific terms.", runs: 642, status: "Ready", plan: "Enterprise" },
  { id: "ag2", name: "Due Diligence Agent", description: "Reads a data room and produces a structured diligence report with red flags.", runs: 312, status: "Ready", plan: "Enterprise Custom" },
  { id: "ag3", name: "DPDP Compliance Agent", description: "Maps your processing activities to DPDP obligations and sectoral overlays.", runs: 96, status: "Beta", plan: "Enterprise Custom" },
  { id: "ag4", name: "Research Agent", description: "Builds an authority chain on any legal question with verified citations.", runs: 2410, status: "Ready", plan: "Enterprise" },
  { id: "ag5", name: "Litigation Agent", description: "Drafts pleadings, prepares cross-examination outlines, tracks case theory.", runs: 174, status: "Beta", plan: "Enterprise Custom" },
];

export const AGENT_TEMPLATES = [
  { id: "tpl-contract", name: "Contract Agent", desc: "Reviews agreements against firm playbook." },
  { id: "tpl-research", name: "Research Agent", desc: "Authority chains with verified citations." },
  { id: "tpl-dpdp", name: "DPDP Agent", desc: "Maps processing activities to DPDP obligations." },
  { id: "tpl-litigation", name: "Litigation Agent", desc: "Pleadings, chronology, cross-examination prep." },
  { id: "tpl-dd", name: "Due Diligence Agent", desc: "Data-room ingestion → structured red-flag report." },
];

export const AGENT_TOOLS = [
  "Case-law search",
  "Statute lookup",
  "Contract redline",
  "Clause extraction",
  "Risk scoring",
  "Web search",
  "Document upload",
  "Email send",
  "Calendar create",
];

export const AI_MODELS = [
  { id: "gpt5", name: "GPT-5", note: "Highest reasoning quality" },
  { id: "qwen", name: "Qwen 2.5", note: "Open-weight, on-prem capable" },
  { id: "enterprise", name: "Enterprise Model", note: "VPC-hosted, your tenancy" },
];

export type RegulatoryAlert = {
  id: string; regulator: string; title: string; impact: "Low" | "Medium" | "High"; date: string; summary: string;
  impactAreas?: { area: "Legal" | "IT" | "Security" | "HR" | "Finance"; note: string }[];
};
export const SAMPLE_REGULATORY: RegulatoryAlert[] = [
  { id: "r1", regulator: "MeitY", title: "DPDP Rules — Phase 2 notification", impact: "High", date: "Today", summary: "Consent-manager registration deadlines and breach reporting timelines clarified.", impactAreas: [
    { area: "Legal", note: "Update privacy notices and DPAs across vendors." },
    { area: "IT", note: "Implement consent-manager integration and revocation flows." },
    { area: "Security", note: "Tighten 72-hour breach reporting workflows." },
    { area: "HR", note: "Train staff on revised data-subject request handling." },
  ]},
  { id: "r2", regulator: "RBI", title: "Master Direction on IT Outsourcing — amendment", impact: "Medium", date: "Yesterday", summary: "Stricter exit-plan and audit-rights requirements for regulated entities.", impactAreas: [
    { area: "Legal", note: "Revise outsourcing contracts with new audit clauses." },
    { area: "IT", note: "Document exit-readiness runbooks per vendor." },
    { area: "Finance", note: "Budget for parallel-run capacity during exits." },
  ]},
  { id: "r3", regulator: "SEBI", title: "LODR — Material event thresholds revised", impact: "Medium", date: "3 days ago", summary: "Quantitative tests under Reg. 30 tightened for large listed entities.", impactAreas: [
    { area: "Legal", note: "Refresh materiality policy and Reg. 30 framework." },
    { area: "Finance", note: "Align with quantitative thresholds in disclosure SOPs." },
  ]},
  { id: "r4", regulator: "GST Council", title: "Circular on ITC on CSR expenditure", impact: "Low", date: "Last week", summary: "Reaffirms position that CSR spend ITC is restricted.", impactAreas: [
    { area: "Finance", note: "Adjust ITC reconciliation working." },
  ]},
  { id: "r5", regulator: "MCA", title: "Companies (Audit) Rules — proposed amendments", impact: "Medium", date: "Last week", summary: "Joint-audit thresholds and rotation provisions under consultation.", impactAreas: [
    { area: "Legal", note: "File representation during consultation period." },
    { area: "Finance", note: "Model impact of rotation on audit fees." },
  ]},
];

export type Workflow = { id: string; name: string; trigger: string; steps: string[]; runs: number; lastRun: string };
export const SAMPLE_WORKFLOWS: Workflow[] = [
  { id: "wf1", name: "Vendor MSA — intake to signature", trigger: "Contract uploaded", steps: ["Upload", "Contract Review", "Risk Score", "Approval", "Signature"], runs: 142, lastRun: "2h ago" },
  { id: "wf2", name: "DPDP DPIA pipeline", trigger: "New processing activity", steps: ["Upload", "Research", "Risk Score", "Approval", "Notification"], runs: 34, lastRun: "Yesterday" },
  { id: "wf3", name: "Litigation hold roll-out", trigger: "Notice received", steps: ["Notification", "Upload", "Approval", "Export"], runs: 11, lastRun: "Last week" },
];

export const WORKFLOW_BLOCKS = [
  { id: "upload", label: "Upload", icon: "upload", color: "amber" },
  { id: "research", label: "Research", icon: "search", color: "indigo" },
  { id: "review", label: "Contract Review", icon: "fileText", color: "violet" },
  { id: "risk", label: "Risk Score", icon: "alert", color: "red" },
  { id: "approval", label: "Approval", icon: "check", color: "emerald" },
  { id: "signature", label: "Signature", icon: "pen", color: "blue" },
  { id: "notification", label: "Notification", icon: "bell", color: "rose" },
  { id: "export", label: "Export", icon: "download", color: "slate" },
] as const;

// Knowledge graph (mock) — case → judge → statute → section → org → contract
export const GRAPH_NODES = [
  { id: "case-puttaswamy", label: "Puttaswamy (2017)", kind: "Case", x: 120, y: 80 },
  { id: "judge-chandrachud", label: "J. Chandrachud", kind: "Judge", x: 320, y: 40 },
  { id: "statute-dpdp", label: "DPDP Act, 2023", kind: "Statute", x: 320, y: 160 },
  { id: "section-16", label: "Section 16", kind: "Section", x: 540, y: 130 },
  { id: "section-8", label: "Section 8", kind: "Section", x: 540, y: 220 },
  { id: "org-cloudwave", label: "Cloudwave Inc.", kind: "Organization", x: 760, y: 90 },
  { id: "contract-dpa", label: "DPA — Cloudwave", kind: "Contract", x: 960, y: 160 },
  { id: "case-shreya", label: "Shreya Singhal (2015)", kind: "Case", x: 120, y: 260 },
  { id: "statute-it", label: "IT Act, 2000", kind: "Statute", x: 320, y: 300 },
];

export const GRAPH_EDGES: { from: string; to: string; label: string }[] = [
  { from: "case-puttaswamy", to: "judge-chandrachud", label: "authored" },
  { from: "case-puttaswamy", to: "statute-dpdp", label: "informed" },
  { from: "statute-dpdp", to: "section-16", label: "contains" },
  { from: "statute-dpdp", to: "section-8", label: "contains" },
  { from: "section-16", to: "org-cloudwave", label: "applies to" },
  { from: "org-cloudwave", to: "contract-dpa", label: "party to" },
  { from: "case-shreya", to: "statute-it", label: "interprets" },
  { from: "statute-it", to: "section-8", label: "overlaps" },
];

export const DEPARTMENTS = [
  { id: "legal", name: "Legal", lead: "A. Sharma", count: 14, focus: "Disputes · Corporate · Tax" },
  { id: "privacy", name: "Privacy", lead: "S. Menon", count: 6, focus: "DPDP · GDPR · sectoral overlays" },
  { id: "security", name: "Security", lead: "K. Rao", count: 9, focus: "ISO 27001 · SOC 2 · incident response" },
  { id: "hr", name: "HR", lead: "M. Pillai", count: 7, focus: "Policy · grievance · compliance" },
  { id: "compliance", name: "Compliance", lead: "V. Bhatt", count: 5, focus: "RBI · SEBI · MCA filings" },
];

// ─────────────── Projects ───────────────
export type Project = {
  id: string;
  name: string;
  description: string;
  department: string;
  status: "Active" | "Archived" | "Completed";
  visibility: "Private" | "Team" | "Organization";
  color: string;
  icon: string;
  owner: string;
  members: string[];
  tags: string[];
  threadCount: number;
  contractCount: number;
  documentCount: number;
  risksDetected: number;
  obligations: number;
  lastActivity: string;
  createdAt: string;
  aiSummary: string;
};

export const SAMPLE_PROJECTS: Project[] = [
  {
    id: "dpdp-2025",
    name: "DPDP Compliance 2025",
    description: "Org-wide implementation of the Digital Personal Data Protection Act for our hospital and fintech business units.",
    department: "Privacy",
    status: "Active",
    visibility: "Team",
    color: "bg-amber-500/15 text-amber-700 ring-amber-500/40",
    icon: "shield",
    owner: "Saanvi Menon",
    members: ["Aarav Sharma", "Saanvi Menon", "Priya Iyer", "Karthik Rao"],
    tags: ["DPDP", "Privacy", "Healthcare"],
    threadCount: 15,
    contractCount: 8,
    documentCount: 23,
    risksDetected: 11,
    obligations: 34,
    lastActivity: "2h ago",
    createdAt: "12 Apr 2025",
    aiSummary:
      "This project contains DPDP compliance research, vendor data-processing agreements and privacy assessments for hospital data processing. Open items: 11 risks, 34 obligations across 4 departments.",
  },
  {
    id: "acme-ma",
    name: "Acme × Northwind Acquisition",
    description: "Cross-border acquisition of Northwind by Acme — diligence, regulatory clearance and SPA negotiation.",
    department: "Legal",
    status: "Active",
    visibility: "Team",
    color: "bg-sky-500/15 text-sky-700 ring-sky-500/40",
    icon: "briefcase",
    owner: "Aarav Sharma",
    members: ["Aarav Sharma", "Priya Iyer", "Rohan Kapoor"],
    tags: ["M&A", "Cross-border", "Confidential"],
    threadCount: 28,
    contractCount: 14,
    documentCount: 86,
    risksDetected: 19,
    obligations: 7,
    lastActivity: "Yesterday",
    createdAt: "5 Mar 2025",
    aiSummary:
      "Cross-border M&A workspace covering CCI clearance, FEMA pricing, employee transfer and SPA reps & warranties. AI flagged 3 indemnity asymmetries in v3 SPA.",
  },
  {
    id: "employment-lit",
    name: "Employment Litigation FY25",
    description: "Active employment disputes — wrongful termination, PoSH and wage claims across Mumbai and Bengaluru.",
    department: "Legal",
    status: "Active",
    visibility: "Team",
    color: "bg-rose-500/15 text-rose-700 ring-rose-500/40",
    icon: "gavel",
    owner: "Rohan Kapoor",
    members: ["Rohan Kapoor", "Meera Pillai"],
    tags: ["Litigation", "Employment", "PoSH"],
    threadCount: 11,
    contractCount: 0,
    documentCount: 42,
    risksDetected: 6,
    obligations: 9,
    lastActivity: "3d ago",
    createdAt: "20 Jan 2025",
    aiSummary:
      "11 active matters, mostly wrongful-termination claims. Two PoSH inquiries pending, one Industrial Disputes Act conciliation scheduled.",
  },
  {
    id: "vendor-contracts",
    name: "Vendor Contracts Review",
    description: "Rolling review of vendor MSAs, DPAs and SOWs for the technology and BPO procurement queue.",
    department: "Compliance",
    status: "Active",
    visibility: "Organization",
    color: "bg-emerald-500/15 text-emerald-700 ring-emerald-500/40",
    icon: "fileText",
    owner: "Priya Iyer",
    members: ["Priya Iyer", "Karthik Rao"],
    tags: ["Vendor", "MSA", "DPA"],
    threadCount: 9,
    contractCount: 22,
    documentCount: 31,
    risksDetected: 14,
    obligations: 18,
    lastActivity: "4h ago",
    createdAt: "2 Feb 2025",
    aiSummary:
      "22 contracts under active review. AI agent flags: 7 missing data-residency clauses, 4 uncapped liability terms, 2 conflicting governing-law clauses.",
  },
  {
    id: "rbi-audit",
    name: "RBI IT Audit 2024",
    description: "Closed audit response and remediation tracker for RBI IT systems inspection.",
    department: "Compliance",
    status: "Completed",
    visibility: "Team",
    color: "bg-muted text-muted-foreground ring-border",
    icon: "shield",
    owner: "V. Bhatt",
    members: ["V. Bhatt", "Karthik Rao"],
    tags: ["RBI", "Audit"],
    threadCount: 6,
    contractCount: 0,
    documentCount: 18,
    risksDetected: 0,
    obligations: 0,
    lastActivity: "2 months ago",
    createdAt: "10 Sep 2024",
    aiSummary: "All 12 audit observations closed. Final compliance certificate filed with RBI on 28 Feb 2025.",
  },
];

export const PROJECT_TEMPLATES = [
  { id: "ma", name: "M&A Due Diligence", desc: "Diligence checklist, SPA review agent, regulatory clearance tracker." },
  { id: "lit", name: "Litigation Matter", desc: "Case chronology, evidence vault, hearing prep workflow." },
  { id: "dpdp", name: "DPDP Compliance", desc: "Data fiduciary obligations, vendor DPA agent, consent registry." },
  { id: "vendor", name: "Vendor Management", desc: "MSA / SOW / DPA review pipeline with risk scoring." },
  { id: "employment", name: "Employment Dispute", desc: "PoSH, wrongful termination, settlement playbooks." },
  { id: "audit", name: "Regulatory Audit", desc: "Inspection response tracker with remediation workflow." },
  { id: "blank", name: "Blank Project", desc: "Start from scratch — no preset content." },
];

export const PROJECT_ACTIVITY: { id: string; who: string; what: string; type: string; when: string }[] = [
  { id: "a1", who: "Saanvi Menon", what: "Started research thread \"DPDP transfer obligations\"", type: "thread", when: "2h ago" },
  { id: "a2", who: "AI Agent", what: "Contract Review agent flagged 3 risks in HospitalCloud DPA", type: "agent", when: "5h ago" },
  { id: "a3", who: "Aarav Sharma", what: "Uploaded \"DPIA-template-v2.pdf\"", type: "upload", when: "Yesterday" },
  { id: "a4", who: "Priya Iyer", what: "Approved redlines for HospitalCloud DPA v4", type: "approve", when: "Yesterday" },
  { id: "a5", who: "Karthik Rao", what: "Added knowledge source: ISO 27701 controls", type: "kb", when: "2d ago" },
  { id: "a6", who: "Workflow", what: "Vendor Intake → AI Review → Approval completed", type: "workflow", when: "3d ago" },
];
