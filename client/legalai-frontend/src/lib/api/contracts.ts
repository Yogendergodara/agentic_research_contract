import { apiFetch } from "./client";

export interface Redline {
  id: string;
  clause: string;
  severity: "Low" | "Medium" | "High";
  issue: string;
  suggestion: string;
  playbook?: string;
}

export interface ContractReviewResult {
  summary?: string;
  risks: { kind: string; level: string; note: string }[];
  redlines?: Redline[];
  missingClauses?: string[];
}

export async function reviewContract(documentId: string): Promise<ContractReviewResult> {
  const raw = await apiFetch<ContractReviewResult>("/contracts/review", {
    method: "POST",
    body: JSON.stringify({ documentId }),
  });
  // Guarantee array fields so render code never crashes on a shape drift.
  return {
    ...raw,
    risks: Array.isArray(raw?.risks) ? raw.risks : [],
    missingClauses: Array.isArray(raw?.missingClauses) ? raw.missingClauses : [],
  };
}

export async function redlineContract(documentId: string): Promise<{ redlines: Redline[] }> {
  const raw = await apiFetch<{ redlines: Redline[] }>("/contracts/redline", {
    method: "POST",
    body: JSON.stringify({ documentId }),
  });
  return { redlines: Array.isArray(raw?.redlines) ? raw.redlines : [] };
}
