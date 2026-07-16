export type StoredItem = {
  id: string;
  name: string;
  createdAt: string;
};

export function loadStoredItems(key: string): StoredItem[] {
  try {
    return JSON.parse(localStorage.getItem(key) ?? "[]") as StoredItem[];
  } catch {
    return [];
  }
}

export function addStoredItem(key: string, name: string): StoredItem {
  const item: StoredItem = {
    id: crypto.randomUUID(),
    name: name.trim() || "Untitled",
    createdAt: new Date().toISOString(),
  };
  const existing = loadStoredItems(key);
  localStorage.setItem(key, JSON.stringify([item, ...existing].slice(0, 50)));
  return item;
}

export function removeStoredItem(key: string, id: string): StoredItem[] {
  const next = loadStoredItems(key).filter((item) => item.id !== id);
  localStorage.setItem(key, JSON.stringify(next));
  return next;
}
