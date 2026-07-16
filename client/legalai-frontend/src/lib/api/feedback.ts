import { apiFetch } from "./client";

export async function submitFeedback(
  sessionId: string,
  messageId: string,
  rating: 1 | -1,
): Promise<boolean> {
  try {
    await apiFetch<void>(`/chat/sessions/${sessionId}/messages/${messageId}/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rating }),
    });
    return true;
  } catch {
    return false;
  }
}
