import { apiFetch } from "./client";

export interface MemoryEntry {
  title: string;
  filename: string;
  hook: string;
  scope: "user" | "project";
}

export async function getMemories(projectId?: string): Promise<MemoryEntry[]> {
  try {
    const qs = projectId ? `?projectId=${encodeURIComponent(projectId)}` : "";
    return await apiFetch<MemoryEntry[]>(`/chat/memories${qs}`);
  } catch {
    return [];
  }
}

export async function deleteMemory(filename: string, projectId?: string): Promise<boolean> {
  try {
    const qs = projectId ? `?projectId=${encodeURIComponent(projectId)}` : "";
    await apiFetch<void>(`/chat/memories/${encodeURIComponent(filename)}${qs}`, {
      method: "DELETE",
    });
    return true;
  } catch {
    return false;
  }
}
