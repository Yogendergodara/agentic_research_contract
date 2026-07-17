import { getApiUrl } from "./client";

export interface ChatRequest {
  sessionId?: string;
  message: string;
  mode?: string;
  deep?: boolean;
  documentId?: string;
  projectId?: string;
}

export interface Source {
  source: string;
  title: string;
  url: string;
  content: string;
  citation: string;
  score: number;
  metadata: {
    authority_tier: string;
    fetched: boolean;
    source_type: string;
  };
}

export interface ResearchArtifacts {
  sources?: Source[];
  report?: string;
  research_brief?: string;
  awaiting_input?: boolean;
  research_directions?: string[];
}

export interface AgentProgressEvent {
  event: "group_start" | "sub_step" | "group_end" | "done";
  group_id?: string;
  group_title?: string;
  group_summary?: string;
  group_icon?: string;
  sub_icon?: string;
  sub_text?: string;
  sub_url?: string;
  timestamp_ms?: number;
}

const PROGRESS_EVENTS = new Set<AgentProgressEvent["event"]>([
  "group_start",
  "sub_step",
  "group_end",
  "done",
]);

function parseSsePayload(data: string): Record<string, unknown> | null {
  try {
    let parsed: unknown = JSON.parse(data);
    if (typeof parsed === "string") {
      parsed = JSON.parse(parsed);
    }
    return typeof parsed === "object" && parsed !== null
      ? (parsed as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

export function streamChat(
  request: ChatRequest,
  onChunk: (text: string) => void,
  onDone: () => void,
  onError: (error: Error) => void,
  onArtifacts?: (artifacts: ResearchArtifacts) => void,
  onSessionId?: (sessionId: string) => void,
  onProgress?: (event: AgentProgressEvent) => void,
  documents?: File[],
): () => void {
  const controller = new AbortController();
  let finished = false;
  const finish = () => {
    if (finished) return;
    finished = true;
    onDone();
  };

  const form = new FormData();
  form.append("request", JSON.stringify(request));
  for (const doc of documents ?? []) {
    form.append("documents", doc);
  }

  fetch(`${getApiUrl()}/chat/stream`, {
    method: "POST",
    credentials: "include",
    body: form,
    signal: controller.signal,
  })
    .then(async (res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      if (!res.body) throw new Error("No response body");

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          finish();
          break;
        }

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";

        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed.startsWith("data:")) continue;

          const data = trimmed.slice(5).trim();
          if (data === "[DONE]") {
            finish();
            return;
          }

          const parsed = parseSsePayload(data);
          if (!parsed) {
            onChunk(data);
            continue;
          }

          try {
            // Session ID event — capture for multi-turn continuity; never render as content
            if (parsed["sessionId"] !== undefined) {
              onSessionId?.(parsed["sessionId"] as string);
              continue;
            }

            // Intent / routing metadata from v1 orchestration
            if (parsed["event"] === "intent_detected") {
              onProgress?.({
                event: "sub_step",
                group_id: "prepare",
                sub_icon: "think",
                sub_text: `Intent: ${String(parsed["intent"] ?? "unknown")}`,
              });
              continue;
            }
            if (parsed["event"] === "routing_decided") {
              const agent = parsed["agent"] ?? parsed["decision"];
              onProgress?.({
                event: "sub_step",
                group_id: "prepare",
                sub_icon: "think",
                sub_text: `Routing to ${String(agent ?? "agent")}`,
              });
              continue;
            }

            // Step progress events — Claude-style research activity feed
            const eventType = parsed["event"];
            if (
              typeof eventType === "string" &&
              PROGRESS_EVENTS.has(eventType as AgentProgressEvent["event"])
            ) {
              onProgress?.(parsed as AgentProgressEvent);
              continue;
            }

            // Wall-clock research timeout — never render the raw event JSON as chat text.
            // A follow-up ``content`` event carries the user-facing timeout message.
            if (eventType === "timeout") {
              const secs = parsed["timeout_seconds"];
              onProgress?.({
                event: "sub_step",
                sub_text:
                  typeof secs === "number"
                    ? `Research timed out after ${secs}s`
                    : "Research timed out",
              });
              continue;
            }

            // Awaiting-input signal — agent paused for user clarification or direction selection
            if (parsed["awaiting_input"] !== undefined && onArtifacts) {
              onArtifacts({
                awaiting_input: Boolean(parsed["awaiting_input"]),
                research_directions: parsed["research_directions"] as string[] | undefined,
              });
              continue;
            }

            // Artifacts event — populate inspector panel, don't treat as content
            if (parsed["artifacts"] !== undefined && onArtifacts) {
              const raw = parsed["artifacts"] as Record<string, unknown>;
              const research = raw["research"] as Record<string, unknown> | undefined;
              if (research) {
                onArtifacts({
                  sources: research["sources"] as Source[] | undefined,
                  report: research["report"] as string | undefined,
                  research_brief: research["research_brief"] as string | undefined,
                  awaiting_input: research["awaiting_input"] as boolean | undefined,
                  research_directions: research["research_directions"] as string[] | undefined,
                });
              }
              continue;
            }

            // Error event
            if (parsed["error"]) {
              onError(new Error(String(parsed["error"])));
              return;
            }

            // Content / text event — do not fall back to raw JSON for unknown event frames
            const text =
              (parsed["content"] as string | undefined) ??
              (parsed["text"] as string | undefined) ??
              (parsed["message"] as string | undefined);
            if (text) {
              onChunk(text);
              continue;
            }
            if (typeof eventType === "string") {
              continue;
            }
            onChunk(data);
          } catch {
            onChunk(data);
          }
        }
      }
    })
    .catch((err: unknown) => {
      if (err instanceof Error && err.name !== "AbortError") onError(err);
    });

  return () => controller.abort();
}
