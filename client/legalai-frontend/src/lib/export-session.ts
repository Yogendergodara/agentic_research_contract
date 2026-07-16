import type { SessionMessage } from "@/lib/api/sessions";

function sanitizeFilename(name: string): string {
  const cleaned = name
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 80);
  return cleaned || "legal-research-chat";
}

export function sessionMessagesToMarkdown(
  messages: SessionMessage[],
  title?: string,
): string {
  const header = title ? `# ${title}\n\n` : "";
  const body = messages
    .map((m) => {
      const label = m.role === "user" ? "You" : "Nyaya AI";
      return `## ${label}\n\n${m.content}`;
    })
    .join("\n\n---\n\n");
  return `${header}${body}`.trim();
}

export function downloadSessionMarkdown(
  messages: SessionMessage[],
  options?: { sessionId?: string; title?: string },
): void {
  const title = options?.title ?? "Legal Research Chat";
  const markdown = sessionMessagesToMarkdown(messages, title);
  const date = new Date().toISOString().slice(0, 10);
  const slug = sanitizeFilename(title);
  const idSuffix = options?.sessionId ? `-${options.sessionId.slice(0, 8)}` : "";
  const filename = `${slug}${idSuffix}-${date}.md`;

  const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}
