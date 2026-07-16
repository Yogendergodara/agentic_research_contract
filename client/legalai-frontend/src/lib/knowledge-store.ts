export type KnowledgeEntry = {
  id: string;
  title: string;
  content: string;
  savedAt: string;
  sessionId?: string;
};

export type KnowledgeSource = {
  id: string;
  name: string;
  provider: string;
  connectedAt: string;
};

const ENTRIES_KEY = "nyaya-kb-entries";
const SOURCES_KEY = "nyaya-kb-sources";

export function listKnowledgeEntries(): KnowledgeEntry[] {
  try {
    return JSON.parse(localStorage.getItem(ENTRIES_KEY) ?? "[]") as KnowledgeEntry[];
  } catch {
    return [];
  }
}

export function saveToKnowledgeBase(entry: {
  title: string;
  content: string;
  sessionId?: string;
}): KnowledgeEntry {
  const saved: KnowledgeEntry = {
    id: crypto.randomUUID(),
    title: entry.title.trim() || "Untitled research",
    content: entry.content.trim(),
    savedAt: new Date().toISOString(),
    sessionId: entry.sessionId,
  };
  const existing = listKnowledgeEntries();
  localStorage.setItem(ENTRIES_KEY, JSON.stringify([saved, ...existing].slice(0, 100)));
  return saved;
}

export function listKnowledgeSources(): KnowledgeSource[] {
  try {
    return JSON.parse(localStorage.getItem(SOURCES_KEY) ?? "[]") as KnowledgeSource[];
  } catch {
    return [];
  }
}

export function connectKnowledgeSource(name: string, provider = "Manual upload"): KnowledgeSource {
  const source: KnowledgeSource = {
    id: crypto.randomUUID(),
    name: name.trim() || provider,
    provider,
    connectedAt: new Date().toISOString(),
  };
  const existing = listKnowledgeSources();
  localStorage.setItem(SOURCES_KEY, JSON.stringify([source, ...existing].slice(0, 20)));
  return source;
}
