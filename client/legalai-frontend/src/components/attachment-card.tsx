import { FileText, X } from "lucide-react";
import { cn } from "@/lib/utils";

export type MsgAttachment = {
  id: string;
  name: string;
  /** Uppercase extension label, e.g. PDF / TXT / DOCX */
  ext: string;
  kind: "file" | "text";
  /** Full pasted body when kind === "text" (for edit / regenerate). */
  textContent?: string;
  /**
   * Original File blob when kind === "file", kept in memory so Edit/Regenerate
   * can resend it. Only available for messages sent this session — a page
   * reload (loading a saved session from the server) never has this, since
   * the raw file is never persisted server-side.
   */
  file?: File;
};

/** Fold pasted input into a text-file card at/above this size. */
export const LONG_TEXT_CHARS = 800;
export const LONG_TEXT_LINES = 8;

const LEGACY_ATTACHED_RE = /\n?\[Attached:\s*(.+?)\]\s*$/;

/** Persistable marker so file cards survive session reload. */
export function formatAttachedMarker(filename: string): string {
  return `\n[Attached: ${filename}]`;
}

export function fileExtLabel(filename: string): string {
  const part = filename.split(".").pop()?.trim();
  if (!part || part === filename) return "FILE";
  return part.toUpperCase();
}

function iconTone(ext: string): string {
  switch (ext) {
    case "PDF":
      return "bg-gold/20 text-gold ring-1 ring-gold/40";
    case "DOC":
    case "DOCX":
      return "bg-primary text-primary-foreground ring-1 ring-gold/30";
    case "TXT":
    case "TEXT":
      return "bg-accent text-accent-foreground ring-1 ring-border";
    default:
      return "bg-gold/20 text-gold ring-1 ring-gold/40";
  }
}

/** Strip trailing `[Attached: name]` suffixes from stored messages (multi-file). */
export function parseMessageAttachments(raw: string): {
  content: string;
  attachments: MsgAttachment[];
} {
  let content = raw ?? "";
  const attachments: MsgAttachment[] = [];
  // Peel all trailing markers so multi-file uploads reload as multiple cards.
  while (true) {
    const match = content.match(LEGACY_ATTACHED_RE);
    if (!match || match.index === undefined) break;
    const name = match[1].trim();
    if (name) {
      attachments.unshift({
        id: `legacy-${name}-${attachments.length}`,
        name,
        ext: fileExtLabel(name),
        kind: "file",
      });
    }
    content = content.slice(0, match.index).replace(/\s+$/, "");
  }
  return { content, attachments };
}

export function isLongTextInput(text: string): boolean {
  const trimmed = text.trim();
  if (!trimmed) return false;
  return (
    trimmed.length >= LONG_TEXT_CHARS ||
    trimmed.split("\n").length >= LONG_TEXT_LINES
  );
}

/** Max length for a leading short instruction kept visible above a TXT card. */
const SHORT_PROMPT_CHARS = 240;

/**
 * After a refresh the server only has the flat user string (prompt + body).
 * Rebuild the short prompt + pasted_text.txt card for display.
 */
export function hydrateUserMessageDisplay(
  raw: string,
  id: string,
): { content: string; attachments: MsgAttachment[] } {
  const parsed = parseMessageAttachments(raw);
  let content = parsed.content;
  const attachments = [...parsed.attachments];

  if (!isLongTextInput(content)) {
    return { content, attachments };
  }

  const split = splitPromptAndLongBody(content);
  if (split) {
    content = split.prompt;
    attachments.push(attachmentFromLongText(split.body, `${id}-text`));
  } else {
    attachments.push(attachmentFromLongText(content, `${id}-text`));
    content = "";
  }

  return { content, attachments };
}

function splitPromptAndLongBody(
  content: string,
): { prompt: string; body: string } | null {
  // send() joins short instruction + long paste with a blank line
  const double = content.indexOf("\n\n");
  if (double > 0 && double <= SHORT_PROMPT_CHARS) {
    const prompt = content.slice(0, double).trim();
    const body = content.slice(double + 2).trim();
    if (
      prompt.length > 0 &&
      prompt.split("\n").length <= 2 &&
      isLongTextInput(body)
    ) {
      return { prompt, body };
    }
  }

  // Single newline: "summarize this\nReport on…"
  const single = content.indexOf("\n");
  if (single > 0 && single <= SHORT_PROMPT_CHARS) {
    const prompt = content.slice(0, single).trim();
    const body = content.slice(single + 1).trim();
    if (prompt.length > 0 && !prompt.includes("\n") && isLongTextInput(body)) {
      return { prompt, body };
    }
  }

  // Same-line short instruction: "summarize this Report on…"
  const sameLine = content.match(
    /^(summarize this|summarise this|analyze this|analyse this|review this|explain this|translate this)\s+([\s\S]+)$/i,
  );
  if (sameLine && isLongTextInput(sameLine[2])) {
    return { prompt: sameLine[1], body: sameLine[2].trim() };
  }

  return null;
}

export function attachmentFromFile(file: File, id: string): MsgAttachment {
  return {
    id,
    name: file.name,
    ext: fileExtLabel(file.name),
    kind: "file",
    file,
  };
}

export function attachmentFromLongText(text: string, id: string): MsgAttachment {
  return {
    id,
    name: "pasted_text.txt",
    ext: "TXT",
    kind: "text",
    textContent: text,
  };
}

/** The original file blob to resend on Edit/Regenerate, if still available. */
export function resolveUserMessageFile(msg: {
  attachments?: MsgAttachment[];
}): File | null {
  return msg.attachments?.find((a) => a.kind === "file" && a.file)?.file ?? null;
}

/** Prefer short prompt + folded body (as originally sent) for resend/edit. */
export function resolveUserMessageText(msg: {
  content: string;
  attachments?: MsgAttachment[];
}): string {
  const textAttach = msg.attachments?.find((a) => a.kind === "text" && a.textContent);
  if (textAttach?.textContent) {
    const prompt = msg.content.trim();
    return prompt ? `${prompt}\n\n${textAttach.textContent}` : textAttach.textContent;
  }
  return msg.content;
}

type AttachmentCardProps = {
  name: string;
  ext: string;
  className?: string;
  onRemove?: () => void;
};

export function AttachmentCard({ name, ext, className, onRemove }: AttachmentCardProps) {
  const label = ext || fileExtLabel(name);
  return (
    <div
      className={cn(
        "inline-flex max-w-full items-center gap-3 rounded-xl border border-border bg-card px-3 py-2.5 shadow-sm",
        className,
      )}
    >
      <div
        className={cn(
          "grid h-10 w-10 shrink-0 place-items-center rounded-lg",
          iconTone(label),
        )}
        aria-hidden
      >
        <FileText className="h-5 w-5" strokeWidth={1.75} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13px] font-medium leading-tight text-foreground">
          {name}
        </div>
        <div className="mt-0.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
          {label}
        </div>
      </div>
      {onRemove && (
        <button
          type="button"
          onClick={onRemove}
          className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-muted-foreground transition hover:bg-accent hover:text-foreground"
          aria-label={`Remove ${name}`}
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}
