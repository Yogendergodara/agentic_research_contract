import { apiFetch } from "./client";

export interface ResearchResult {
  id: string;
  title: string;
  source?: string;
  court?: string;
  year?: number;
  cite?: string;
  relevance?: number;
  excerpt?: string;
}

export interface ResearchSearchResponse {
  results: ResearchResult[];
  total?: number;
}

export async function searchResearch(
  q: string,
  options?: { jurisdiction?: string; limit?: number },
): Promise<ResearchSearchResponse> {
  const params = new URLSearchParams({ q });
  if (options?.jurisdiction) params.set("jurisdiction", options.jurisdiction);
  if (options?.limit) params.set("limit", String(options.limit));
  return apiFetch(`/research/search?${params.toString()}`);
}
