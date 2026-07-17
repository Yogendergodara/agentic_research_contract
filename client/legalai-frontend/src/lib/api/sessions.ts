import { downloadSessionMarkdown } from "@/lib/export-session";
import { apiFetch } from "./client";

export interface SessionSummary {
  id: string;
  title: string;
  mode: string;
  createdAt: string | null;
  pinned: boolean;
  archived: boolean;
}

export interface SessionMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  createdAt: string | null;
}

export async function listSessions(page = 0, size = 20, archived = false): Promise<SessionSummary[]> {
  try {
    return await apiFetch<SessionSummary[]>(`/chat/sessions?page=${page}&size=${size}&archived=${archived}`);
  } catch {
    return [];
  }
}

export async function setSessionPinned(id: string, pinned: boolean): Promise<boolean> {
  try {
    await apiFetch<void>(`/chat/sessions/${id}/pin`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pinned }),
    });
    return true;
  } catch {
    return false;
  }
}

export async function setSessionArchived(id: string, archived: boolean): Promise<boolean> {
  try {
    await apiFetch<void>(`/chat/sessions/${id}/archive`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ archived }),
    });
    return true;
  } catch {
    return false;
  }
}

export async function getSessionMessages(id: string): Promise<SessionMessage[]> {
  try {
    return await apiFetch<SessionMessage[]>(`/chat/sessions/${id}/messages`);
  } catch {
    return [];
  }
}

export async function deleteSession(id: string): Promise<boolean> {
  try {
    await apiFetch<void>(`/chat/sessions/${id}`, { method: "DELETE" });
    return true;
  } catch {
    return false;
  }
}

export async function clearAllSessions(): Promise<boolean> {
  try {
    await apiFetch<void>("/chat/sessions", { method: "DELETE" });
    return true;
  } catch {
    return false;
  }
}

export async function shareSession(id: string): Promise<string | null> {
  try {
    const res = await apiFetch<{ shareToken: string }>(`/chat/sessions/${id}/share`, { method: "POST" });
    return res.shareToken;
  } catch {
    return null;
  }
}

export async function getSharedMessages(token: string): Promise<SessionMessage[]> {
  try {
    return await apiFetch<SessionMessage[]>(`/chat/share/${token}`);
  } catch {
    return [];
  }
}

export async function deleteMessagesFrom(sessionId: string, fromMessageId: string): Promise<boolean> {
  try {
    await apiFetch<void>(`/chat/sessions/${sessionId}/messages/from/${fromMessageId}`, { method: "DELETE" });
    return true;
  } catch {
    return false;
  }
}

export async function updateTitle(id: string, title: string): Promise<boolean> {
  try {
    await apiFetch<void>(`/chat/sessions/${id}/title`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    });
    return true;
  } catch {
    return false;
  }
}

/** Fetch session messages and download as a markdown file (no UI render). */
export async function exportSession(
  sessionId: string,
  title?: string,
): Promise<boolean> {
  const messages = await getSessionMessages(sessionId);
  if (!messages.length) return false;
  downloadSessionMarkdown(messages, { sessionId, title });
  return true;
}
