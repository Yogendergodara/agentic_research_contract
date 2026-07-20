import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { createContext, memo, startTransition, useCallback, useContext, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { z } from "zod";
import { useAuth } from "@/lib/auth";
import { useGuestLimit } from "@/lib/guest-limit";
import { LoginPromptModal } from "@/components/login-prompt-modal";
import { VoiceListeningIndicator } from "@/components/voice-listening-indicator";
import {
  ArrowUp, Paperclip, Sparkles, FileDown, Gavel, Quote,
  ChevronRight, Loader2, User, Share2, Save, Copy, Check, ListChecks,
  Calendar, Network, FileText, Mic, Scale, BookOpen, Pin, PinOff,
  PanelRightClose, PanelRightOpen, GitMerge, Brain, ChevronDown,
  Shield, FileSignature, GitCompare, Search, ExternalLink, Plus, Clock,
  Square, Landmark, Globe, ThumbsUp, ThumbsDown, Pencil, RefreshCw, X,
} from "lucide-react";
import { HoverCard, HoverCardTrigger, HoverCardContent } from "@/components/ui/hover-card";
import {
  AI_MODES, PROMPT_SUGGESTIONS, type AiMode,
} from "@/lib/mock-data";
import { cn } from "@/lib/utils";
import { ProjectMenu } from "@/components/project-menu";
import { ShortcutHint } from "@/components/shortcut-hint";
import { streamChat, type Source, type ResearchArtifacts, type AgentProgressEvent } from "@/lib/api/chat";
import { AgentProgress } from "@/components/AgentProgress";
import { listSessions, getSessionMessages, exportSession, updateTitle, deleteMessagesFrom, type SessionSummary } from "@/lib/api/sessions";
import { submitFeedback } from "@/lib/api/feedback";
import { getMemories, deleteMemory, type MemoryEntry } from "@/lib/api/memories";
import { generateUuid } from "@/lib/uuid";
import { saveAsMemo, exportDocx, exportPdf } from "@/lib/export-memo";
import { useVoiceInput } from "@/lib/use-voice-input";
import { setPendingAttach, takePendingAttach, takePendingTextAttach } from "@/lib/pending-attach";
import {
  AttachmentCard,
  attachmentFromFile,
  attachmentFromLongText,
  fileExtLabel,
  formatAttachedMarker,
  hydrateUserMessageDisplay,
  isLongTextInput,
  resolveUserMessageFile,
  resolveUserMessageText,
  type MsgAttachment,
} from "@/components/attachment-card";

const PROMPT_ICONS: Record<string, typeof Search> = {
  shield: Shield, draft: FileSignature, review: FileText, compare: GitCompare, book: BookOpen, scale: Scale,
};

const EMPTY_SOURCES: Source[] = [];
const ITALIC_RE = /\*(?! )([^*\n]+?)\*/g;
// Assistant memos above this length are collapsed by default when loading history.
const LARGE_MEMO_CHARS = 6_000;
// Stagger full markdown parsing so N assistant messages don't block the main thread.
const FORMAT_STAGGER_MS = 80;
// Status / verification / confidence tags the writer (or backend helpers) emit
// inline — e.g. "[VERIFIED]", "**[ESTABLISHED]**", "[UNCERTAIN: thin evidence]",
// "[SNIPPET ONLY]". The user does not want any confidence score surfaced, so we
// strip them on the client too. The backend's strip_status_tags() only runs on
// the FINAL report; the UI renders live-streamed text, so we must mirror it here.
// Numbered citation tokens ([2], [Indian Kanoon:17]) are deliberately preserved.
const STATUS_TAG_RE =
  /\*{0,2}\s*\[\s*(?:VERIFIED|UNVERIFIED|FETCHED|SNIPPET(?:\s+ONLY)?|WRONG\s+CASE|ACCESS\s+DENIED|ESTABLISHED|LIKELY|UNCERTAIN|NOT\s+FOUND|fetched|snippet\s+only|access\s+denied)(?::[^\]]*)?\s*\]\*{0,2}[ \t]*/gi;

function sanitizeReport(content: string): string {
  if (!content) return content;
  return content
    .split("\n")
    .map((line) => {
      let l = line.replace(STATUS_TAG_RE, "");
      l = l.replace(/\[\?\]/g, "");
      // A separator (— – :) left dangling at the start of a line once a leading
      // tag was removed reads as a stray bullet; drop it (but never touch "-"
      // list markers).
      l = l.replace(/^(\s*)[—–:]\s+/, "$1");
      return l.replace(/[ \t]{2,}/g, " ");
    })
    .join("\n");
}

/** Best-effort client hint so stream failures use review vs research wording. */
function looksLikeContractReviewRequest(query: string, hasFile: boolean): boolean {
  if (!hasFile && !query.trim()) return false;
  const q = query.toLowerCase();
  const hasAction =
    /\b(review|redline|compliance|comply|deviat\w*|red\s*flags?|check|compare|against)\b/.test(
      q,
    );
  const hasContractOrPolicy =
    /\b(contract|agreement|nda|msa|polic\w*|playbook|knowledge\s*base)\b/.test(q);
  return hasAction && (hasContractOrPolicy || hasFile);
}
// Inline citation label inside a markdown link — bracketed or bare, e.g.
// "Indian Kanoon:1" / "[India Code:2]" / "3".
const CITATION_TOKEN_RE = /^(?:\[[^\]]*:?\d+\]|(?:[A-Za-z][A-Za-z\s]*:\s*)?\d+)$/;

function safeHostname(url: string): string {
  try { return new URL(url).hostname; } catch { return url; }
}

function memoPreview(content: string, maxLen = 400): string {
  const plain = sanitizeReport(content)
    .replace(/[#*`_~\[\]()]/g, "")
    .replace(/\s+/g, " ")
    .trim();
  if (plain.length <= maxLen) return plain;
  return `${plain.slice(0, maxLen - 1).trim()}…`;
}

function wordCount(text: string): number {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  return trimmed.split(/\s+/).length;
}

// Prefer the authoritative artifact report when it is complete; if the live
// stream is substantially longer, sanitization likely dropped tail content.
function pickFinalContent(streamed: string, artifactReport?: string): string {
  const report = artifactReport?.trim() ?? "";
  if (!report) return streamed;
  if (!streamed.trim()) return report;
  if (report.length >= streamed.length) return report;
  if (streamed.length > report.length * 1.08) return streamed;
  return report;
}

// Debounce interval for flushing streamed tokens to React state.
const STREAM_FLUSH_MS = 200;
// Throttle auto-scroll while tokens are still arriving.
const STREAM_SCROLL_MS = 280;

function toMsg(m: { id: string; role: string; content: string; createdAt?: string | null }): Msg {
  const role = m.role as "user" | "assistant";
  if (role === "user") {
    const { content, attachments } = hydrateUserMessageDisplay(m.content, m.id);
    return {
      id: m.id,
      role,
      content,
      attachments: attachments.length ? attachments : undefined,
      timestamp: m.createdAt ?? null,
    };
  }
  return { id: m.id, role, content: m.content, timestamp: m.createdAt ?? null };
}

function formatTimestamp(ts: string): string {
  const d = new Date(ts);
  const now = new Date();
  const isToday = d.toDateString() === now.toDateString();
  if (isToday) return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return d.toLocaleDateString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

const search = z.object({
  q: z.string().optional(),
  mode: z.string().optional(),
  deep: z.coerce.number().optional(),
  project: z.string().optional(),
  sessionId: z.string().optional(),
});


export const Route = createFileRoute("/research")({
  validateSearch: (s) => search.parse(s),
  head: () => ({ meta: [{ title: "Research — Nyaya AI" }] }),
  component: Research,
});

type Msg = {
  id: string;
  role: "user" | "assistant";
  content: string;
  attachments?: MsgAttachment[];
  streaming?: boolean;
  error?: boolean;
  deep?: boolean;
  sources?: Source[];
  agentProgress?: AgentProgressEvent[];
  timestamp?: string | null;
};

type InspectorTab =
  | "Citations" | "Authorities" | "Obligations" | "Timeline"
  | "Similar Cases" | "Contradictions" | "Related Contracts" | "AI Reasoning";

const TABS: { id: InspectorTab; icon: typeof Quote }[] = [
  { id: "Citations", icon: Quote },
  { id: "Authorities", icon: Gavel },
  { id: "Obligations", icon: ListChecks },
  { id: "Timeline", icon: Calendar },
  { id: "Similar Cases", icon: Network },
  { id: "Contradictions", icon: GitMerge },
  { id: "Related Contracts", icon: FileText },
  { id: "AI Reasoning", icon: Brain },
];

// ---------------------------------------------------------------------------
// Inline markdown renderer: **bold**, `code`, [text](url)
// ---------------------------------------------------------------------------
// True O(n) inline parser. A forward `pos` pointer is used together with a cached
// "next match" per token type; each type is only re-scanned when its previous
// match is consumed (or when it reported "none remaining"). The old version
// re-sliced the string and re-scanned from index 0 every iteration — that was
// O(n²) and froze the tab on long reports (a 57k-char Deep Research memo).
function renderInline(text: string): React.ReactNode {
  if (!text) return null;
  const parts: React.ReactNode[] = [];
  let k = 0;
  let pos = 0;
  const len = text.length;

  type Match = { start: number; end: number; inner: string; url?: string };

  const findBold = (from: number): Match | null => {
    const s = text.indexOf("**", from);
    const e = s >= 0 ? text.indexOf("**", s + 2) : -1;
    return s >= 0 && e > s ? { start: s, end: e + 2, inner: text.slice(s + 2, e) } : null;
  };
  const findCode = (from: number): Match | null => {
    const s = text.indexOf("`", from);
    const e = s >= 0 ? text.indexOf("`", s + 1) : -1;
    return s >= 0 && e > s ? { start: s, end: e + 1, inner: text.slice(s + 1, e) } : null;
  };
  // Markdown links. Citation links arrive as [Label:n](url "tooltip"); the
  // destination may carry a quoted title we must drop.
  const findLink = (from: number): Match | null => {
    const lb = text.indexOf("[", from);
    const lm = lb >= 0 ? text.indexOf("](", lb) : -1;
    const le = lm >= 0 ? text.indexOf(")", lm + 2) : -1;
    if (lb >= 0 && lm > lb && le > lm) {
      const dest = text.slice(lm + 2, le).trim();
      const url = dest.split(/\s+/)[0] ?? dest;
      return { start: lb, end: le + 1, inner: text.slice(lb + 1, lm), url };
    }
    return null;
  };
  // Raw HTML <a href="...">text</a> tags emitted by the backend for citations
  const findHtml = (from: number): Match | null => {
    const as = text.indexOf("<a ", from);
    const ate = as >= 0 ? text.indexOf(">", as) : -1;
    const ac = ate >= 0 ? text.indexOf("</a>", ate) : -1;
    if (as >= 0 && ate > as && ac > ate) {
      const tag = text.slice(as, ate + 1);
      const href = tag.match(/href="([^"]+)"/);
      return { start: as, end: ac + 4, url: href ? href[1] : "#", inner: text.slice(ate + 1, ac) };
    }
    return null;
  };
  // Single-asterisk *italic* — must not collide with **bold**.
  const findItalic = (from: number): Match | null => {
    ITALIC_RE.lastIndex = from;
    let m: RegExpExecArray | null;
    while ((m = ITALIC_RE.exec(text)) !== null) {
      const start = m.index;
      const closeIdx = start + m[0].length - 1;
      if (text[start - 1] === "*" || text[start + 1] === "*" || text[closeIdx + 1] === "*") {
        ITALIC_RE.lastIndex = start + 1;
        continue;
      }
      return { start, end: closeIdx + 1, inner: m[1] };
    }
    return null;
  };

  // undefined = not yet computed; null = none remaining; recompute only when the
  // cached match has been passed by `pos`.
  let bold: Match | null | undefined;
  let code: Match | null | undefined;
  let link: Match | null | undefined;
  let html: Match | null | undefined;
  let italic: Match | null | undefined;

  const linkNode = (m: Match) =>
    CITATION_TOKEN_RE.test(m.inner.trim())
      ? <CitationChip key={k++} url={m.url ?? "#"} inner={m.inner} />
      : <a key={k++} href={m.url ?? "#"} target="_blank" rel="noopener noreferrer" className="text-gold underline decoration-dotted hover:decoration-solid">{m.inner}</a>;

  while (pos < len) {
    if (bold === undefined || (bold && bold.start < pos)) bold = findBold(pos);
    if (code === undefined || (code && code.start < pos)) code = findCode(pos);
    if (link === undefined || (link && link.start < pos)) link = findLink(pos);
    if (html === undefined || (html && html.start < pos)) html = findHtml(pos);
    if (italic === undefined || (italic && italic.start < pos)) italic = findItalic(pos);

    type Candidate = { start: number; end: number; render: () => React.ReactNode };
    const candidates: Candidate[] = [];
    if (bold) { const b = bold; candidates.push({ start: b.start, end: b.end, render: () => <strong key={k++} className="font-semibold text-foreground">{renderInline(b.inner)}</strong> }); }
    if (italic) { const it = italic; candidates.push({ start: it.start, end: it.end, render: () => <em key={k++} className="italic text-foreground">{renderInline(it.inner)}</em> }); }
    if (code) { const c = code; candidates.push({ start: c.start, end: c.end, render: () => <code key={k++} className="rounded bg-muted px-1 py-px font-mono text-[12px] text-foreground">{c.inner}</code> }); }
    if (link) { const l = link; candidates.push({ start: l.start, end: l.end, render: () => linkNode(l) }); }
    if (html) { const h = html; candidates.push({ start: h.start, end: h.end, render: () => linkNode(h) }); }

    if (candidates.length === 0) {
      parts.push(<span key={k++}>{text.slice(pos)}</span>);
      break;
    }

    candidates.sort((a, b) => a.start - b.start);
    const best = candidates[0];

    if (best.start > pos) parts.push(<span key={k++}>{text.slice(pos, best.start)}</span>);
    parts.push(best.render());
    pos = best.end;
  }

  return <>{parts}</>;
}

// ---------------------------------------------------------------------------
// Citation source chips — real favicons + offline glyph fallback + hover snippet
// ---------------------------------------------------------------------------
const CitationSourcesContext = createContext<Source[]>([]);

// Offline glyph fallback when Google's favicon service is blocked or unavailable.
const SOURCE_VISUALS: Record<string, { Icon: typeof Scale; className: string }> = {
  indiankanoon: { Icon: Scale, className: "bg-blue-500/15 text-blue-600" },
  indiacode: { Icon: BookOpen, className: "bg-emerald-500/15 text-emerald-600" },
  escr: { Icon: FileText, className: "bg-amber-500/15 text-amber-600" },
  supremecourt: { Icon: Landmark, className: "bg-rose-500/15 text-rose-600" },
};

function SourceFavicon({ sourceType, size = "sm" }: { sourceType?: string; size?: "sm" | "md" }) {
  const visual = SOURCE_VISUALS[sourceType ?? ""] ?? { Icon: Globe, className: "bg-muted text-muted-foreground" };
  const Icon = visual.Icon;
  const box = size === "md" ? "h-5 w-5" : "h-4 w-4";
  const ic = size === "md" ? "h-3 w-3" : "h-2.5 w-2.5";
  return (
    <span className={cn("grid shrink-0 place-items-center rounded-[4px]", box, visual.className)}>
      <Icon className={ic} />
    </span>
  );
}

function CitationFavicon({
  url,
  sourceType,
  size = "sm",
}: {
  url: string;
  sourceType?: string;
  size?: "sm" | "md";
}) {
  const [failed, setFailed] = useState(false);
  const host = safeHostname(url);
  const px = size === "md" ? 20 : 16;

  if (failed || !host) return <SourceFavicon sourceType={sourceType} size={size} />;

  return (
    <img
      src={`https://www.google.com/s2/favicons?domain=${encodeURIComponent(host)}&sz=64`}
      alt=""
      width={px}
      height={px}
      loading="lazy"
      onError={() => setFailed(true)}
      className={cn("shrink-0 rounded-[3px]", size === "md" ? "h-5 w-5" : "h-4 w-4")}
    />
  );
}

function CitationChip({ url, inner }: { url: string; inner: string }) {
  const sources = useContext(CitationSourcesContext);
  const cleaned = inner.replace(/^\[|\]$/g, "");

  // Resolve the source: prefer an exact URL match, then fall back to the citation
  // index ([Label:n] → sources[n-1]) so a stale/incorrect href still points at the
  // right document instead of 404ing.
  const indexMatch = cleaned.match(/(\d+)\s*$/);
  const citationIndex = indexMatch ? Number(indexMatch[1]) : NaN;
  const byUrl = sources.find((s) => s.url === url);
  const byIndex =
    !byUrl && Number.isInteger(citationIndex) && citationIndex >= 1
      ? sources[citationIndex - 1]
      : undefined;
  const src = byUrl ?? byIndex;

  // The destination we actually navigate to. Trust the registry source's URL over a
  // possibly-malformed inline href (e.g. "#", a search page, or empty).
  const isUsable = (u: string | undefined): u is string =>
    !!u && /^https?:\/\//.test(u);
  const effectiveUrl = isUsable(src?.url) ? src!.url : isUsable(url) ? url : "#";

  const host = safeHostname(effectiveUrl);
  const sourceType = src?.metadata?.source_type;
  const siteName = SOURCE_TYPE_LABELS[sourceType ?? ""] ?? host.replace(/^www\./, "");

  return (
    <HoverCard openDelay={120} closeDelay={80}>
      <HoverCardTrigger asChild>
        <a
          href={effectiveUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="mx-0.5 inline-flex items-center gap-1.5 rounded-full border border-border bg-muted px-2 py-0.5 align-middle text-[11px] font-medium leading-none text-foreground no-underline transition hover:bg-accent"
        >
          <CitationFavicon url={effectiveUrl} sourceType={sourceType} />
          <span>{siteName}</span>
        </a>
      </HoverCardTrigger>
      <HoverCardContent side="top" align="start" className="w-80">
        <div className="flex items-center gap-2">
          <CitationFavicon url={effectiveUrl} sourceType={sourceType} size="md" />
          <span className="text-[10px] uppercase tracking-wider text-muted-foreground">{siteName}</span>
        </div>
        <a
          href={effectiveUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-1.5 block text-[13px] font-medium leading-snug text-foreground hover:text-gold"
        >
          {src?.title || cleaned || host}
        </a>
        {src?.content ? (
          <p className="mt-1.5 line-clamp-4 text-[12px] leading-relaxed text-muted-foreground">
            {src.content}
          </p>
        ) : (
          <p className="mt-1.5 inline-flex items-center gap-1 text-[12px] text-muted-foreground">
            Open source <ExternalLink className="h-3 w-3" />
          </p>
        )}
      </HoverCardContent>
    </HoverCard>
  );
}

// ---------------------------------------------------------------------------
// Confidence badge — subtle inline pill at the end of the answer (industry style)
// ---------------------------------------------------------------------------
const CONFIDENCE_RE = /^\s*\*{0,2}\s*\[\s*(ESTABLISHED|LIKELY|UNCERTAIN|NOT[ _]FOUND)\s*\]\s*\*{0,2}\s*/i;

const CONFIDENCE_STYLES: Record<string, { className: string; dot: string }> = {
  ESTABLISHED: { className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-600", dot: "bg-emerald-500" },
  LIKELY: { className: "border-gold/40 bg-gold/10 text-gold", dot: "bg-gold" },
  UNCERTAIN: { className: "border-amber-500/30 bg-amber-500/10 text-amber-600", dot: "bg-amber-500" },
  "NOT FOUND": { className: "border-border bg-muted text-muted-foreground", dot: "bg-muted-foreground/50" },
};

function ConfidenceBadge({ level }: { level: string }) {
  const key = level.toUpperCase().replace("_", " ");
  const style = CONFIDENCE_STYLES[key] ?? CONFIDENCE_STYLES["NOT FOUND"];
  return (
    <span
      className={cn(
        "ml-2 inline-flex items-center gap-1 rounded-full border px-2 py-px align-middle text-[10px] font-semibold uppercase tracking-wider",
        style.className,
      )}
      title="Model confidence in this answer"
    >
      <span className={cn("h-1.5 w-1.5 rounded-full", style.dot)} />
      {key}
    </span>
  );
}

// Render inline markdown, relocating a leading [ESTABLISHED]/[LIKELY]/… tag to a
// trailing confidence badge so it reads cleanly instead of breaking the flow.
function InlineWithConfidence({ text }: { text: string }) {
  const conf = text.match(CONFIDENCE_RE);
  const body = conf ? text.slice(conf[0].length) : text;
  return (
    <>
      {renderInline(body)}
      {conf && <ConfidenceBadge level={conf[1]} />}
    </>
  );
}

// ---------------------------------------------------------------------------
// Markdown table
// ---------------------------------------------------------------------------
function MarkdownTable({ lines }: { lines: string[] }) {
  const parseRow = (line: string): string[] =>
    line.split("|").slice(1, -1).map((c) => c.trim());

  const headers = parseRow(lines[0]);
  const isSeparator = (l: string) => /^[\s|:\-]+$/.test(l);
  const dataStart = lines.length > 1 && isSeparator(lines[1]) ? 2 : 1;
  const rows = lines.slice(dataStart).map(parseRow);

  return (
    <div className="my-4 overflow-x-auto rounded-lg border border-border">
      <table className="w-full text-[12.5px]">
        <thead>
          <tr className="border-b border-border bg-muted/50">
            {headers.map((cell, ci) => (
              <th key={ci} className="px-3 py-2 text-left font-medium text-foreground whitespace-nowrap">
                {renderInline(cell)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, ri) => (
            <tr key={ri} className={cn("border-b border-border last:border-0", ri % 2 === 0 ? "" : "bg-muted/20")}>
              {row.map((cell, ci) => (
                <td key={ci} className="px-3 py-2 text-muted-foreground align-top">
                  {renderInline(cell)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Markdown parsing — turns one block of text into block-level React elements.
// ---------------------------------------------------------------------------
function renderMarkdownElements(content: string): React.ReactNode[] {
  const lines = content.split("\n");
  const elements: React.ReactNode[] = [];
  let i = 0;
  let key = 0;
  const k = () => key++;

  while (i < lines.length) {
    const line = lines[i];

    // Headings
    if (line.startsWith("#### ")) {
      elements.push(<h4 key={k()} className="mt-3 mb-1 text-[13px] font-semibold text-foreground">{renderInline(line.slice(5))}</h4>);
      i++;
    } else if (line.startsWith("### ")) {
      elements.push(<h3 key={k()} className="mt-5 mb-2 text-[15px] font-semibold text-foreground border-b border-border/50 pb-1">{renderInline(line.slice(4))}</h3>);
      i++;
    } else if (line.startsWith("## ")) {
      elements.push(<h2 key={k()} className="mt-6 mb-2.5 font-display text-[17px] font-bold text-foreground">{renderInline(line.slice(3))}</h2>);
      i++;
    } else if (line.startsWith("# ")) {
      elements.push(<h1 key={k()} className="mt-4 mb-3 font-display text-[20px] font-bold text-foreground first:mt-0">{renderInline(line.slice(2))}</h1>);
      i++;

    // Horizontal rule
    } else if (/^[-*_]{3,}$/.test(line.trim())) {
      elements.push(<hr key={k()} className="my-5 border-border" />);
      i++;

    // Blockquote
    } else if (line.startsWith("> ")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].startsWith("> ")) {
        quoteLines.push(lines[i].slice(2));
        i++;
      }
      elements.push(
        <blockquote key={k()} className="my-3 rounded-r-md border-l-2 border-gold/50 bg-gold/5 py-2 pl-4 pr-3 text-[13px] italic text-muted-foreground">
          {quoteLines.map((l, qi) => <p key={qi}>{renderInline(l)}</p>)}
        </blockquote>,
      );

    // Table
    } else if (line.startsWith("|") && line.trim().endsWith("|")) {
      const tableLines: string[] = [];
      while (i < lines.length && lines[i].startsWith("|")) {
        tableLines.push(lines[i]);
        i++;
      }
      elements.push(<MarkdownTable key={k()} lines={tableLines} />);

    // Unordered list
    } else if (/^[-*+] /.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*+] /.test(lines[i])) {
        items.push(lines[i].replace(/^[-*+] /, ""));
        i++;
      }
      elements.push(
        <ul key={k()} className="my-3 space-y-1.5">
          {items.map((item, li) => (
            <li key={li} className="flex gap-2 text-[14px] leading-relaxed text-foreground">
              <span className="mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full bg-gold/70" />
              <span><InlineWithConfidence text={item} /></span>
            </li>
          ))}
        </ul>,
      );

    // Ordered list
    } else if (/^\d+\. /.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\. /.test(lines[i])) {
        items.push(lines[i].replace(/^\d+\. /, ""));
        i++;
      }
      elements.push(
        <ol key={k()} className="my-3 space-y-1.5">
          {items.map((item, li) => (
            <li key={li} className="flex gap-2.5 text-[14px] leading-relaxed text-foreground">
              <span className="shrink-0 tabular-nums text-gold/80">{li + 1}.</span>
              <span><InlineWithConfidence text={item} /></span>
            </li>
          ))}
        </ol>,
      );

    // Fenced code block
    } else if (line.startsWith("```")) {
      const lang = line.slice(3).trim();
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) {
        codeLines.push(lines[i]);
        i++;
      }
      if (i < lines.length && lines[i].startsWith("```")) i++;
      elements.push(<CodeBlock key={k()} code={codeLines.join("\n")} lang={lang} />);

    // Empty line — skip
    } else if (line.trim() === "") {
      i++;

    // Paragraph
    } else {
      const paraLines: string[] = [];
      while (
        i < lines.length &&
        lines[i].trim() !== "" &&
        !lines[i].startsWith("#") &&
        !lines[i].startsWith("|") &&
        !/^[-*_]{3,}$/.test(lines[i].trim()) &&
        !/^[-*+] /.test(lines[i]) &&
        !/^\d+\. /.test(lines[i]) &&
        !lines[i].startsWith("> ")
      ) {
        paraLines.push(lines[i]);
        i++;
      }
      const text = paraLines.join(" ");
      if (text.trim()) {
        elements.push(
          <p key={k()} className="my-2 text-[14px] leading-relaxed text-foreground">
            <InlineWithConfidence text={text} />
          </p>,
        );
      }
    }
  }

  return elements;
}

// Split a document into block-level chunks (separated by blank lines). Tables,
// lists and blockquotes are contiguous so they stay inside a single chunk.
function splitMarkdownBlocks(content: string): string[] {
  const blocks: string[] = [];
  let buf: string[] = [];
  for (const line of content.split("\n")) {
    if (line.trim() === "") {
      if (buf.length) { blocks.push(buf.join("\n")); buf = []; }
    } else {
      buf.push(line);
    }
  }
  if (buf.length) blocks.push(buf.join("\n"));
  return blocks;
}

// Fenced code block with syntax-highlighted background and copy button.
function CodeBlock({ code, lang }: { code: string; lang: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="group relative my-3 overflow-hidden rounded-lg border border-border bg-muted/40">
      <div className="flex items-center justify-between border-b border-border bg-muted/60 px-3 py-1.5">
        <span className="font-mono text-[10px] text-muted-foreground">{lang || "code"}</span>
        <button
          type="button"
          onClick={() => { navigator.clipboard?.writeText(code); setCopied(true); setTimeout(() => setCopied(false), 1200); }}
          className="flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-muted-foreground transition hover:bg-accent hover:text-foreground"
        >
          {copied ? <Check className="h-2.5 w-2.5" /> : <Copy className="h-2.5 w-2.5" />}
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre className="overflow-x-auto px-4 py-3 font-mono text-[13px] leading-relaxed text-foreground">
        <code>{code}</code>
      </pre>
    </div>
  );
}

// One memoized markdown block. React.memo skips re-parsing a block whose text
// is unchanged, so while tokens stream only the LAST (growing) block re-parses
// instead of the whole document. This is the block-memoization technique used by
// Claude / ChatGPT / Vercel AI SDK to render formatted markdown live without the
// O(n²) re-parse + citation-node re-mount that previously froze the tab. Citation
// chips read sources from context, so resolving sources at the end re-renders the
// chips only — it does not re-parse the markdown.
const MarkdownBlock = memo(function MarkdownBlock({ text }: { text: string }) {
  return <>{renderMarkdownElements(text)}</>;
});

// ---------------------------------------------------------------------------
// Full markdown block renderer — block-memoized so it is cheap to call on every
// streaming flush as well as on the final committed report.
// ---------------------------------------------------------------------------
const MarkdownRenderer = memo(function MarkdownRenderer({ content, sources = [] }: { content: string; sources?: Source[] }) {
  const blocks = useMemo(() => splitMarkdownBlocks(sanitizeReport(content)), [content]);
  return (
    <CitationSourcesContext.Provider value={sources}>
      <div className="max-w-none">
        {blocks.map((block, idx) => (
          <MarkdownBlock key={`${idx}:${block.length}:${block.slice(0, 24)}`} text={block} />
        ))}
      </div>
    </CitationSourcesContext.Provider>
  );
});

function StreamingPlainText({ content }: { content: string }) {
  const display = useMemo(() => sanitizeReport(content), [content]);
  return (
    <div className="whitespace-pre-wrap break-words text-[14px] leading-relaxed text-foreground">
      {display}
    </div>
  );
}

// ---------------------------------------------------------------------------
// ---------------------------------------------------------------------------
// Memory panel
// ---------------------------------------------------------------------------
function MemoryPanel({ projectId, onClose }: { projectId?: string; onClose: () => void }) {
  const [entries, setEntries] = useState<MemoryEntry[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    getMemories(projectId).then((e) => { setEntries(e); setLoading(false); });
  }, [projectId]);

  async function handleDelete(filename: string) {
    const ok = await deleteMemory(filename, projectId);
    if (ok) setEntries((prev) => prev.filter((e) => e.filename !== filename));
  }

  return (
    <aside className="hidden w-[300px] shrink-0 flex-col border-l border-border bg-card/40 lg:flex">
      <div className="flex items-center justify-between border-b border-border px-5 py-4">
        <div>
          <div className="text-[10px] uppercase tracking-[0.22em] text-muted-foreground">Persistent</div>
          <div className="mt-1 flex items-center gap-2 font-display text-lg">
            <Brain className="h-4 w-4 text-gold" /> Memory
          </div>
        </div>
        <button onClick={onClose} className="h-7 w-7 grid place-items-center rounded-md text-muted-foreground hover:bg-accent">
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-3">
        {loading && (
          <div className="flex justify-center py-8">
            <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
          </div>
        )}
        {!loading && entries.length === 0 && (
          <div className="flex flex-col items-center gap-2 py-10 text-center">
            <Brain className="h-7 w-7 text-muted-foreground/40" />
            <p className="text-[13px] text-muted-foreground">No memories saved yet</p>
            <p className="text-[11px] text-muted-foreground/60">The AI will save important facts here automatically.</p>
          </div>
        )}
        {!loading && entries.map((entry) => (
          <div key={entry.filename} className="group mb-2 rounded-lg border border-border bg-background/60 px-3 py-2.5">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="truncate text-[12.5px] font-medium text-foreground">{entry.title}</p>
                {entry.hook && (
                  <p className="mt-0.5 truncate text-[11px] text-muted-foreground">{entry.hook}</p>
                )}
                {entry.scope === "project" && (
                  <span className="mt-1 inline-block rounded-full bg-gold/15 px-1.5 py-0.5 text-[9px] uppercase tracking-wider text-gold">Project</span>
                )}
              </div>
              <button
                onClick={() => handleDelete(entry.filename)}
                className="mt-0.5 h-6 w-6 shrink-0 grid place-items-center rounded text-muted-foreground opacity-0 hover:bg-destructive/10 hover:text-destructive group-hover:opacity-100 transition-opacity"
                title="Delete memory"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          </div>
        ))}
      </div>

      <div className="border-t border-border px-4 py-3 text-center text-[10px] text-muted-foreground">
        <Brain className="mr-1 inline h-3 w-3 text-gold" />
        AI remembers these facts across all your sessions
      </div>
    </aside>
  );
}

// Research component
// ---------------------------------------------------------------------------
function Research() {
  const { q, mode: modeParam, deep: deepParam, project: projectParam, sessionId: sessionIdParam } = Route.useSearch();
  const { isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const guestLimit = useGuestLimit();
  const [showLoginPrompt, setShowLoginPrompt] = useState(false);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<AiMode>((modeParam as AiMode) ?? "Research");
  const [deep, setDeep] = useState<boolean>(Boolean(deepParam));
  const [projectId, setProjectId] = useState<string | null>(projectParam ?? null);
  const [justMoved, setJustMoved] = useState(false);
  const [tab, setTab] = useState<InspectorTab>("Citations");
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [memoryPanelOpen, setMemoryPanelOpen] = useState(false);
  const [pinned, setPinned] = useState<Set<InspectorTab>>(new Set());
  const [sources, setSources] = useState<Source[]>([]);
  const [recentSessions, setRecentSessions] = useState<SessionSummary[]>([]);
  const [loadingSession, setLoadingSession] = useState(false);
  const [loadingProgress, setLoadingProgress] = useState<{ loaded: number; total: number } | null>(null);
  const [exportingSessionId, setExportingSessionId] = useState<string | null>(null);
  const sessionLoadGen = useRef(0);
  const scrollRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const fired = useRef(false);
  const selfGeneratedId = useRef<string | null>(null);
  const streamBufferRef = useRef<{ aiId: string; text: string } | null>(null);
  const streamFlushRef = useRef<number | null>(null);
  // Once the authoritative post-processed report arrives via the artifacts
  // event, we must stop appending any further (or leftover) streamed chunks —
  // otherwise the trailing buffer gets re-appended on top of the replaced
  // report, duplicating the end of the answer.
  const reportFinalizedRef = useRef(false);
  const progressBufferRef = useRef<AgentProgressEvent[]>([]);
  const progressFlushRef = useRef<number | null>(null);
  const cancelStreamRef = useRef<(() => void) | null>(null);
  const scrollTimerRef = useRef<number | null>(null);
  const lastScrollAtRef = useRef(0);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  /** Long pasted/typed body shown as a text-file chip in the composer. */
  const [pendingText, setPendingText] = useState<string | null>(null);
  const [userScrolledUp, setUserScrolledUp] = useState(false);
  const [sessionTitle, setSessionTitle] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState(false);
  const [awaitingInput, setAwaitingInput] = useState(false);
  const [directions, setDirections] = useState<string[]>([]);
  const [shareUrl, setShareUrl] = useState<string | null>(null);
  const [shareCopied, setShareCopied] = useState(false);
  const [sharePending, setSharePending] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);

  const voice = useVoiceInput((text) => setInput((prev) => (prev ? `${prev} ${text}` : text)));
  const displayInput =
    voice.listening && voice.interimTranscript
      ? `${input}${input ? " " : ""}${voice.interimTranscript}`
      : input;

  useEffect(() => {
    if (!voice.error) return;
    const t = setTimeout(voice.clearError, 6000);
    return () => clearTimeout(t);
  }, [voice.error, voice.clearError]);

  const flushStreamBuffer = () => {
    streamFlushRef.current = null;
    // The authoritative report has already replaced the message content;
    // discard any leftover streamed text so we don't append a duplicate tail.
    if (reportFinalizedRef.current) {
      streamBufferRef.current = null;
      return;
    }
    const pending = streamBufferRef.current;
    if (!pending?.text) return;
    const { aiId: id, text } = pending;
    streamBufferRef.current = { aiId: id, text: "" };
    startTransition(() => {
      setMessages((m) =>
        m.map((x) => {
          if (x.id !== id) return x;
          return { ...x, content: x.content + text };
        }),
      );
    });
  };

  function drainStreamBuffer(aiId: string): string {
    if (streamFlushRef.current !== null) {
      window.clearTimeout(streamFlushRef.current);
      streamFlushRef.current = null;
    }
    const pending = streamBufferRef.current;
    streamBufferRef.current = null;
    if (pending?.aiId === aiId && pending.text) return pending.text;
    return "";
  }

  const flushProgressBuffer = (targetAiId: string) => {
    progressFlushRef.current = null;
    const batch = progressBufferRef.current;
    if (!batch.length) return;
    progressBufferRef.current = [];
    startTransition(() => {
      setMessages((m) =>
        m.map((x) => {
          if (x.id !== targetAiId) return x;
          return { ...x, agentProgress: [...(x.agentProgress ?? []), ...batch] };
        }),
      );
    });
  };

  function stop() {
    cancelStreamRef.current?.();
    cancelStreamRef.current = null;
    if (streamFlushRef.current !== null) {
      window.clearTimeout(streamFlushRef.current);
      streamFlushRef.current = null;
    }
    if (progressFlushRef.current !== null) {
      window.clearTimeout(progressFlushRef.current);
      progressFlushRef.current = null;
    }
    flushStreamBuffer();
    streamBufferRef.current = null;
    progressBufferRef.current = [];
    setMessages((m) => m.map((x) => (x.streaming ? { ...x, streaming: false } : x)));
    setBusy(false);
  }

  const currentProject = null as ({ name: string } | null);

  function handleProjectChange(next: string | null) {
    setProjectId(next);
    if (messages.length > 0) {
      setJustMoved(true);
      setTimeout(() => setJustMoved(false), 3500);
    }
  }

  useEffect(() => {
    if (q && !fired.current) { fired.current = true; send(q); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const scrollKey = useMemo(() => {
    const last = messages[messages.length - 1];
    if (!last) return "";
    return `${last.id}:${last.content.length}:${last.streaming ? 1 : 0}`;
  }, [messages]);

  useEffect(() => {
    if (userScrolledUp || loadingSession) return;
    if (scrollTimerRef.current !== null) window.clearTimeout(scrollTimerRef.current);
    const streaming = messages.some((m) => m.streaming);
    const delay = streaming ? STREAM_SCROLL_MS : 120;
    scrollTimerRef.current = window.setTimeout(() => {
      scrollTimerRef.current = null;
      const now = Date.now();
      if (streaming && now - lastScrollAtRef.current < STREAM_SCROLL_MS) return;
      lastScrollAtRef.current = now;
      const el = scrollRef.current;
      if (!el) return;
      el.scrollTo({ top: el.scrollHeight, behavior: streaming ? "auto" : "smooth" });
    }, delay);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scrollKey, userScrolledUp, loadingSession]);

  useEffect(() => {
    if (!isAuthenticated) return;
    listSessions(0, 10).then(setRecentSessions);
  }, [isAuthenticated]);

  // Restore pending file from landing page attach flow
  useEffect(() => {
    const file = takePendingAttach();
    if (file) setPendingFile(file);
  }, []);

  // Open file picker when user clicked Attach on landing without selecting a file yet
  useEffect(() => {
    if (sessionStorage.getItem("research:openAttach") === "1") {
      sessionStorage.removeItem("research:openAttach");
      window.setTimeout(() => fileRef.current?.click(), 100);
    }
  }, []);

  // Restore draft for this session on mount / session change
  useEffect(() => {
    if (!sessionIdParam) return;
    const saved = localStorage.getItem(`draft:${sessionIdParam}`);
    if (saved && !busy) setInput(saved);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionIdParam]);

  // Persist draft on every keystroke; clear when empty
  useEffect(() => {
    if (!sessionIdParam) return;
    if (input) localStorage.setItem(`draft:${sessionIdParam}`, input);
    else localStorage.removeItem(`draft:${sessionIdParam}`);
  }, [input, sessionIdParam]);

  // Assign a session ID as soon as the chat window opens, reflected in the URL.
  // If the URL already has one (e.g. navigated from History), load that session's messages.
  useEffect(() => {
    if (!sessionIdParam) {
      // Sidebar "New Research" from a non-research page sets this flag → blank session
      if (sessionStorage.getItem("wantNewSession") === "1") {
        sessionStorage.removeItem("wantNewSession");
        const id = generateUuid();
        selfGeneratedId.current = id;
        navigate({ to: "/research", search: (prev) => ({ ...prev, sessionId: id }), replace: true });
        return;
      }
      // Fresh page load: auto-load the most recent session, or start blank if none
      if (isAuthenticated) {
        listSessions(0, 1).then((sessions) => {
          if (sessions.length > 0) {
            navigate({ to: "/research", search: { sessionId: sessions[0].id }, replace: true });
          } else {
            const id = generateUuid();
            selfGeneratedId.current = id;
            navigate({ to: "/research", search: (prev) => ({ ...prev, sessionId: id }), replace: true });
          }
        });
      } else {
        const id = generateUuid();
        selfGeneratedId.current = id;
        navigate({ to: "/research", search: (prev) => ({ ...prev, sessionId: id }), replace: true });
      }
      return;
    }
    if (sessionIdParam === selfGeneratedId.current) return; // our own fresh ID, nothing to load
    // Existing session from History page, recent-sessions panel, or direct URL
    const loadGen = ++sessionLoadGen.current;
    setLoadingSession(true);
    setLoadingProgress(null);
    setMessages([]);
    setSources([]);
    getSessionMessages(sessionIdParam).then((msgs) => {
      if (loadGen !== sessionLoadGen.current) return;
      const mapped = msgs.map(toMsg);
      if (!mapped.length) {
        setLoadingSession(false);
        setLoadingProgress(null);
        return;
      }

      setLoadingProgress({ loaded: 0, total: mapped.length });
      // Mount the full conversation in one transition — batched hydration caused
      // dozens of re-renders, each re-parsing markdown for every prior message.
      startTransition(() => {
        setMessages(mapped);
        setLoadingProgress({ loaded: mapped.length, total: mapped.length });
      });

      const finishHydration = () => {
        if (loadGen !== sessionLoadGen.current) return;
        setLoadingSession(false);
        setLoadingProgress(null);
      };
      if (typeof window.requestIdleCallback === "function") {
        window.requestIdleCallback(finishHydration, { timeout: 400 });
      } else {
        window.setTimeout(finishHydration, 120);
      }
    }).catch(() => {
      if (loadGen !== sessionLoadGen.current) return;
      setLoadingSession(false);
      setLoadingProgress(null);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionIdParam, isAuthenticated]);

  function loadSession(session: SessionSummary) {
    navigate({ to: "/research", search: (prev) => ({ ...prev, sessionId: session.id }), replace: true });
  }

  async function handleExportSession(session: SessionSummary, e?: MouseEvent) {
    e?.preventDefault();
    e?.stopPropagation();
    if (exportingSessionId) return;
    setExportingSessionId(session.id);
    try {
      await exportSession(session.id, session.title);
    } finally {
      setExportingSessionId(null);
    }
  }

  function startNew() {
    const id = generateUuid();
    selfGeneratedId.current = id;
    setMessages([]);
    setSources([]);
    setInput("");
    setSessionTitle(null);
    setUserScrolledUp(false);
    setShareUrl(null);
    setShareOpen(false);
    navigate({ to: "/research", search: { sessionId: id }, replace: true });
  }

  function toggleInspector() {
    setInspectorOpen((o) => {
      if (o) setMemoryPanelOpen(false);
      return !o;
    });
  }

  function toggleMemory() {
    setMemoryPanelOpen((o) => {
      const next = !o;
      if (next) setInspectorOpen(false);
      return next;
    });
  }

  // Listen for "New Research" dispatched from sidebar when already on /research
  useEffect(() => {
    function onNew() {
      const id = generateUuid();
      selfGeneratedId.current = id;
      setMessages([]);
      setSources([]);
      setInput("");
      setPendingFile(null);
      setPendingText(null);
      navigate({ to: "/research", search: { sessionId: id }, replace: true });
    }
    window.addEventListener("research:new", onNew);
    return () => window.removeEventListener("research:new", onNew);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function togglePin(t: InspectorTab) {
    setPinned((s) => {
      const n = new Set(s);
      n.has(t) ? n.delete(t) : n.add(t);
      return n;
    });
  }

  function absorbLongInput(next: string) {
    if (!isLongTextInput(next)) {
      setInput(next);
      return;
    }
    setPendingText((prev) => (prev ? `${prev}\n\n${next.trim()}` : next.trim()));
    setInput("");
  }

  function send(text: string, fileOverride?: File | null) {
    if (voice.listening) return;
    const prompt = text.trim();
    const longBody = pendingText?.trim() || takePendingTextAttach()?.trim() || null;
    const value = longBody
      ? (prompt ? `${prompt}\n\n${longBody}` : longBody)
      : prompt;
    if (!value || busy) return;

    if (!isAuthenticated && guestLimit.limitReached) {
      setShowLoginPrompt(true);
      return;
    }

    if (!isAuthenticated) {
      guestLimit.increment();
    }

    const attachedFile = fileOverride !== undefined ? fileOverride : pendingFile;
    const attachments: MsgAttachment[] = [];
    if (attachedFile) {
      attachments.push(attachmentFromFile(attachedFile, generateUuid()));
    }
    const foldLongText = Boolean(longBody) || isLongTextInput(value);
    if (foldLongText) {
      attachments.push(attachmentFromLongText(longBody ?? value, generateUuid()));
    }
    const userMsg: Msg = {
      id: generateUuid(),
      role: "user",
      content: foldLongText ? prompt : value,
      attachments: attachments.length ? attachments : undefined,
    };
    setPendingFile(null);
    setPendingText(null);
    const aiId = generateUuid();
    setMessages((m) => [
      ...m,
      userMsg,
      { id: aiId, role: "assistant", content: "", streaming: true, deep, agentProgress: [] },
    ]);
    setInput("");
    setBusy(true);
    reportFinalizedRef.current = false;
    setAwaitingInput(false);
    setDirections([]);

    const appendStreamChunk = (chunk: string) => {
      // Authoritative report already applied — ignore any trailing chunks so
      // they don't get appended as a duplicate tail.
      if (reportFinalizedRef.current) return;
      if (!streamBufferRef.current) {
        streamBufferRef.current = { aiId, text: chunk };
      } else {
        streamBufferRef.current.text += chunk;
      }
      // Block-memoized markdown makes each flush cheap (only the last block
      // re-parses), so we can flush often for a live "typing" feel.
      if (streamFlushRef.current === null) {
        streamFlushRef.current = window.setTimeout(flushStreamBuffer, STREAM_FLUSH_MS);
      }
    };

    progressBufferRef.current = [];

    // Persist attachment name in the saved user message so the file card
    // reappears after refresh (display strips this via hydrateUserMessageDisplay).
    const persistMessage = attachedFile
      ? `${value}${formatAttachedMarker(attachedFile.name)}`
      : value;

    const cancel = streamChat(
      { sessionId: sessionIdParam ?? undefined, message: persistMessage, mode, deep, projectId: projectId ?? undefined },
      appendStreamChunk,
      () => {
        cancelStreamRef.current = null;
        const tail = drainStreamBuffer(aiId);
        flushStreamBuffer();
        flushProgressBuffer(aiId);
        if (progressFlushRef.current !== null) {
          window.clearTimeout(progressFlushRef.current);
          progressFlushRef.current = null;
        }
        progressBufferRef.current = [];
        startTransition(() => {
          setMessages((m) =>
            m.map((x) => {
              if (x.id !== aiId) return x;
              const withTail = tail ? { ...x, content: x.content + tail } : x;
              return { ...withTail, streaming: false };
            }),
          );
        });
        window.setTimeout(() => {
          setBusy(false);
          window.dispatchEvent(new CustomEvent("session:created"));
          if (isAuthenticated) listSessions(0, 10).then(setRecentSessions);
          if (deep && document.visibilityState === "hidden" && Notification.permission === "granted") {
            new Notification("Nyaya AI — Research Complete", {
              body: "Your deep research is ready to view.",
              icon: "/favicon.ico",
            });
          }
        }, 0);
      },
      (err) => {
        cancelStreamRef.current = null;
        if (err.message === "GUEST_LIMIT_REACHED") {
          guestLimit.markReached();
          setMessages((m) => m.filter((x) => x.id !== aiId && x.id !== userMsg.id));
          setInput(value);
          if (attachedFile) setPendingFile(attachedFile);
          setShowLoginPrompt(true);
          setBusy(false);
          return;
        }
        const detail = err.message && !/^HTTP\s+\d+$/.test(err.message) ? ` (${err.message})` : "";
        const serviceLabel = looksLikeContractReviewRequest(value, Boolean(attachedFile))
          ? "review agent"
          : "research service";
        setMessages((m) =>
          m.map((x) =>
            x.id === aiId
              ? {
                  ...x,
                  content: `Unable to connect with the ${serviceLabel}. Please check your connection and try again.${detail}`,
                  streaming: false,
                  error: true,
                }
              : x,
          ),
        );
        setBusy(false);
      },
      (artifacts: ResearchArtifacts) => {
        if (artifacts.awaiting_input !== undefined) {
          setAwaitingInput(Boolean(artifacts.awaiting_input));
          setDirections(artifacts.research_directions ?? []);
        }
        const report = artifacts.report?.trim() ? artifacts.report : undefined;
        const newSources = artifacts.sources?.length ? artifacts.sources : undefined;
        if (!report && !newSources) return;
        if (report) {
          reportFinalizedRef.current = true;
          const tail = drainStreamBuffer(aiId);
          startTransition(() => {
            setMessages((m) =>
              m.map((x) => {
                if (x.id !== aiId) return x;
                const streamed = x.content + tail;
                return { ...x, content: pickFinalContent(streamed, report) };
              }),
            );
          });
        }
        if (newSources) {
          window.setTimeout(() => {
            startTransition(() => {
              setMessages((m) =>
                m.map((x) =>
                  x.id === aiId ? { ...x, sources: newSources } : x,
                ),
              );
              setSources(newSources);
              setTab("Citations");
            });
          }, 100);
        }
      },
      undefined,
      (event: AgentProgressEvent) => {
        if (!["group_start", "sub_step", "group_end", "done"].includes(event.event)) {
          return;
        }
        progressBufferRef.current.push(event);
        // Show the first progress group immediately — waiting 800ms leaves the
        // generic "Starting research…" spinner visible during pre-flight.
        if (event.event === "group_start" || progressBufferRef.current.length >= 3) {
          flushProgressBuffer(aiId);
          return;
        }
        if (progressFlushRef.current === null) {
          progressFlushRef.current = window.setTimeout(() => flushProgressBuffer(aiId), 200);
        }
      },
      attachedFile ? [attachedFile] : undefined,
    );
    cancelStreamRef.current = cancel;
  }

  const hasConvo = messages.length > 0;

  const hiddenFileInput = (
    <input
      ref={fileRef}
      type="file"
      accept=".pdf,.docx,.doc,.txt"
      className="hidden"
      onChange={(e) => {
        const file = e.target.files?.[0] ?? null;
        setPendingFile(file);
        e.target.value = "";
      }}
    />
  );
  const derivedTitle = messages[0]?.content?.slice(0, 64) || "New thread";
  const title = sessionTitle ?? derivedTitle;

  const lastAssistantId = useMemo(() => {
    if (loadingSession) return null;
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].role === "assistant") return messages[i].id;
    }
    return null;
  }, [messages, loadingSession]);

  const handleEditMessage = useCallback(async (msgId: string, newContent: string) => {
    if (!sessionIdParam) return;
    const editedMsg = messages.find((m) => m.id === msgId);
    const fileToResend = editedMsg ? resolveUserMessageFile(editedMsg) : null;
    await deleteMessagesFrom(sessionIdParam, msgId);
    setMessages((prev) => {
      const idx = prev.findIndex((m) => m.id === msgId);
      return idx >= 0 ? prev.slice(0, idx) : prev;
    });
    setUserScrolledUp(false);
    send(newContent, fileToResend);
  }, [sessionIdParam, messages, send]);

  const handleRegenerateMessage = useCallback(async (msgId: string) => {
    if (!sessionIdParam) return;
    const idx = messages.findIndex((m) => m.id === msgId);
    if (idx < 0) return;
    const prevUser = messages.slice(0, idx).reverse().find((x) => x.role === "user");
    if (!prevUser) return;
    const fileToResend = resolveUserMessageFile(prevUser);
    await deleteMessagesFrom(sessionIdParam, msgId);
    setMessages((prev) => prev.slice(0, idx));
    setUserScrolledUp(false);
    send(resolveUserMessageText(prevUser), fileToResend);
  }, [sessionIdParam, messages, send]);

  const rotated = useMemo(() => {
    const day = Math.floor(Date.now() / (1000 * 60 * 60 * 24));
    const start = day % PROMPT_SUGGESTIONS.length;
    return [...PROMPT_SUGGESTIONS.slice(start), ...PROMPT_SUGGESTIONS.slice(0, start)].slice(0, 5);
  }, []);

  // Landing-style hero for empty state (not while a saved session is loading)
  if (!hasConvo && !loadingSession) {
    return (
      <div className="relative flex min-h-[calc(100vh-3.5rem)] flex-col">
        <LoginPromptModal open={showLoginPrompt} onClose={() => setShowLoginPrompt(false)} />
        {hiddenFileInput}
        <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col items-center justify-center px-6 pb-16 pt-10">
          <div className="mb-7 flex items-center gap-2 rounded-full border border-border bg-card px-3 py-1 text-[11px] uppercase tracking-[0.22em] text-muted-foreground">
            <Scale className="h-3 w-3 text-gold" />
            AI Legal Intelligence
          </div>

          <h1 className="text-center font-display text-[44px] leading-[1.05] text-foreground sm:text-[56px]">
            What does the law say,
            <br />
            <span className="italic text-ink/80">today?</span>
          </h1>

          <p className="mt-5 max-w-xl text-center text-[15px] leading-relaxed text-muted-foreground">
            Search statutes, judgments, contracts, compliance obligations and legal precedents — answered with verified citations.
          </p>

          <form onSubmit={(e) => { e.preventDefault(); send(input); }} className="mt-9 w-full">
            <div className="group relative rounded-2xl border border-border bg-card shadow-elegant transition focus-within:border-gold/60 focus-within:shadow-ring-gold">
              {(pendingFile || pendingText) && (
                <div className="flex flex-wrap gap-2 px-5 pt-3">
                  {pendingFile && (
                    <AttachmentCard
                      name={pendingFile.name}
                      ext={fileExtLabel(pendingFile.name)}
                      onRemove={() => setPendingFile(null)}
                    />
                  )}
                  {pendingText && (
                    <AttachmentCard
                      name="pasted_text.txt"
                      ext="TXT"
                      onRemove={() => setPendingText(null)}
                    />
                  )}
                </div>
              )}
              <textarea
                value={displayInput}
                onChange={(e) => {
                  if (voice.listening) return;
                  absorbLongInput(e.target.value);
                }}
                readOnly={voice.listening}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); } }}
                rows={3}
                placeholder={
                  voice.listening
                    ? "Listening…"
                    : pendingText
                      ? "Add a short instruction (optional)…"
                      : `Ask in ${mode} mode — laws, judgments, clauses, obligations…`
                }
                className={cn(
                  "block w-full resize-none rounded-2xl bg-transparent px-5 py-4 text-[15px] leading-relaxed text-foreground placeholder:text-muted-foreground/70 focus:outline-none",
                  voice.listening && voice.interimTranscript && "text-foreground/80",
                )}
              />
              <div className="flex items-center justify-between border-t border-border/70 px-2.5 py-2">
                <div className="flex flex-wrap items-center gap-1">
                  <button type="button" onClick={() => fileRef.current?.click()} className="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground">
                    <Paperclip className="h-3.5 w-3.5" /> Attach
                  </button>
                  <button type="button" onClick={() => navigate({ to: "/knowledge" })} className="hidden items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground sm:flex">
                    <BookOpen className="h-3.5 w-3.5" /> Knowledge
                  </button>
                  <ModeMenu mode={mode} onChange={setMode} />
                  <ProjectMenu value={projectId} onChange={handleProjectChange} />
                </div>

                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => setDeep((d) => !d)}
                    aria-pressed={deep}
                    className={cn(
                      "flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs transition",
                      deep ? "border-gold/60 bg-gold/10 text-foreground" : "border-transparent text-muted-foreground hover:bg-accent hover:text-accent-foreground",
                    )}
                  >
                    <Sparkles className={cn("h-3.5 w-3.5", deep && "text-gold")} /> Deep Research
                  </button>
                  <button
                    type="button"
                    onClick={voice.toggle}
                    className={cn(
                      "hidden h-8 w-8 place-items-center rounded-md text-muted-foreground hover:bg-accent sm:grid",
                      voice.listening && "animate-pulse bg-gold/10 text-gold ring-1 ring-gold/40",
                      voice.error && "text-destructive",
                    )}
                    aria-label="Voice input"
                    title={voice.error ?? (voice.listening ? "Stop listening" : "Voice input")}
                    aria-pressed={voice.listening}
                  >
                    <Mic className="h-4 w-4" />
                  </button>
                  {busy ? (
                    <button
                      type="button"
                      onClick={stop}
                      className="grid h-8 w-8 place-items-center rounded-md bg-primary text-primary-foreground transition hover:opacity-90"
                      aria-label="Stop generating"
                      title="Stop generating"
                    >
                      <Square className="h-3.5 w-3.5 fill-current" />
                    </button>
                  ) : (
                    <button
                      type="submit"
                      disabled={(!input.trim() && !pendingText) || voice.listening}
                      className="grid h-8 w-8 place-items-center rounded-md bg-primary text-primary-foreground transition hover:opacity-90 disabled:opacity-40"
                      aria-label="Send"
                    >
                      <ArrowUp className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>
            </div>
            {voice.listening && <VoiceListeningIndicator />}
            {voice.error && !voice.listening && (
              <p className="mt-2 flex items-center justify-center gap-1.5 text-center text-[11px] text-destructive">
                <Mic className="h-3 w-3" /> {voice.error}
              </p>
            )}
          </form>

          <div className="mt-7 flex w-full flex-col gap-2">
            <div className="text-[10px] uppercase tracking-[0.22em] text-muted-foreground">Suggested for you</div>
            <div className="flex flex-col divide-y divide-border overflow-hidden rounded-lg border border-border bg-card">
              {rotated.map((s, i) => {
                const Icon = PROMPT_ICONS[s.icon] ?? Search;
                return (
                  <button
                    key={i}
                    onClick={() => { setMode(s.mode); send(s.text); }}
                    className="group flex items-center gap-3 px-4 py-3 text-left transition hover:bg-accent/40"
                  >
                    <Icon className="h-4 w-4 text-gold/80" />
                    <span className="flex-1 text-[13.5px] text-foreground/85 group-hover:text-foreground">{s.text}</span>
                    <span className="rounded-sm border border-border px-1.5 py-px text-[9px] uppercase tracking-wider text-muted-foreground">{s.mode}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {isAuthenticated && recentSessions.length > 0 && (
            <div className="mt-7 flex w-full flex-col gap-2">
              <div className="text-[10px] uppercase tracking-[0.22em] text-muted-foreground">Recent sessions</div>
              <div className="flex flex-col divide-y divide-border overflow-hidden rounded-lg border border-border bg-card">
                {recentSessions.map((s) => (
                  <div
                    key={s.id}
                    className="group flex items-center gap-1 px-2 py-1 transition hover:bg-accent/40"
                  >
                    <button
                      type="button"
                      onClick={() => loadSession(s)}
                      disabled={loadingSession}
                      className="flex min-w-0 flex-1 items-center gap-3 px-2 py-2 text-left disabled:opacity-60"
                    >
                      <Clock className="h-4 w-4 shrink-0 text-muted-foreground/60 group-hover:text-gold/70" />
                      <span className="flex-1 truncate text-[13.5px] text-foreground/85 group-hover:text-foreground">
                        {s.title}
                      </span>
                      <span className="rounded-sm border border-border px-1.5 py-px text-[9px] uppercase tracking-wider text-muted-foreground">
                        {s.mode}
                      </span>
                    </button>
                    <button
                      type="button"
                      onClick={(e) => handleExportSession(s, e)}
                      disabled={exportingSessionId === s.id}
                      title="Download chat without opening"
                      className="grid h-8 w-8 shrink-0 place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-50"
                      aria-label="Download chat"
                    >
                      {exportingSessionId === s.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <FileDown className="h-3.5 w-3.5" />
                      )}
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          <p className="mt-8 text-center text-[11px] text-muted-foreground">
            Press <ShortcutHint className="rounded border border-border bg-card px-1 py-px font-mono text-[10px]" /> for commands · Outputs may be inaccurate. Verify citations before reliance.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-[calc(100dvh-2.5rem)] md:h-[calc(100vh-3.5rem)]">
      <LoginPromptModal open={showLoginPrompt} onClose={() => setShowLoginPrompt(false)} />
      {hiddenFileInput}
      <div className="relative flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex h-11 items-center justify-between gap-2 border-b border-border bg-background/90 px-4 backdrop-blur sm:px-5">
          <div className="flex min-w-0 flex-1 items-center gap-1.5 text-sm">
            <Link to="/research" onClick={startNew} className="hidden shrink-0 text-muted-foreground hover:text-foreground sm:inline">Research</Link>
            <ChevronRight className="hidden h-3 w-3 shrink-0 text-muted-foreground sm:inline" />
            {editingTitle ? (
              <input
                className="min-w-0 truncate rounded border border-gold/40 bg-transparent px-2 py-0.5 text-sm font-medium focus:outline-none focus:border-gold/70"
                value={sessionTitle ?? derivedTitle}
                onChange={(e) => setSessionTitle(e.target.value)}
                onBlur={async () => {
                  setEditingTitle(false);
                  if (sessionTitle && sessionIdParam) {
                    await updateTitle(sessionIdParam, sessionTitle);
                    setRecentSessions((s) => s.map((x) => x.id === sessionIdParam ? { ...x, title: sessionTitle } : x));
                  }
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") e.currentTarget.blur();
                  if (e.key === "Escape") { setEditingTitle(false); setSessionTitle(null); }
                }}
                autoFocus
              />
            ) : (
              <span
                className="group/title flex cursor-text items-center gap-1 truncate font-medium hover:text-gold/80"
                title="Click to rename"
                onClick={() => { setSessionTitle(null); setEditingTitle(true); }}
              >
                {title}
                <Pencil className="h-3 w-3 shrink-0 opacity-0 transition group-hover/title:opacity-60" />
              </span>
            )}
            <span className="ml-1 hidden shrink-0 rounded-sm border border-gold/40 px-1 py-px text-[8px] font-medium uppercase tracking-wider text-gold md:inline">
              {mode}
            </span>
          </div>
          <div className="flex shrink-0 items-center gap-0.5">
            <HeaderIconBtn icon={Plus} label="New thread" onClick={startNew} />
            <ProjectMenu
              value={projectId}
              onChange={handleProjectChange}
              variant="header"
              compact
              confirm
              itemLabel={title}
            />
            <div className="relative">
              <HeaderIconBtn
                icon={sharePending ? Loader2 : Share2}
                label="Share"
                spinning={sharePending}
                disabled={!messages.length || sharePending}
                onClick={async () => {
                  if (!sessionIdParam) return;
                  if (shareUrl) {
                    setShareOpen((o) => !o);
                    setShareCopied(false);
                    return;
                  }
                  setSharePending(true);
                  const { shareSession: shareFn } = await import("@/lib/api/sessions");
                  const token = await shareFn(sessionIdParam);
                  setSharePending(false);
                  if (token) {
                    setShareUrl(`${window.location.origin}/share/${token}`);
                    setShareOpen(true);
                  }
                }}
              />
              {shareUrl && shareOpen && (
                <div className="absolute right-0 top-10 z-50 w-72 rounded-xl border border-border bg-background p-4 shadow-lg">
                  <p className="mb-2 text-[11px] font-medium uppercase tracking-[0.15em] text-muted-foreground">Shareable link</p>
                  <div className="flex items-center gap-1.5 rounded-lg border border-border bg-muted/30 px-2 py-1.5">
                    <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-foreground">{shareUrl}</span>
                    <button
                      type="button"
                      onClick={() => { navigator.clipboard?.writeText(shareUrl); setShareCopied(true); setTimeout(() => setShareCopied(false), 1500); }}
                      className="shrink-0 rounded px-1.5 py-0.5 text-[10px] text-muted-foreground hover:bg-accent hover:text-foreground"
                    >
                      {shareCopied ? <Check className="h-3 w-3 text-emerald-500" /> : <Copy className="h-3 w-3" />}
                    </button>
                  </div>
                  <p className="mt-1.5 text-[10px] text-muted-foreground">Anyone with this link can read the conversation.</p>
                  <button
                    type="button"
                    onClick={() => setShareOpen(false)}
                    className="absolute right-3 top-3 rounded p-0.5 text-muted-foreground hover:bg-accent"
                  >×</button>
                </div>
              )}
            </div>
            <HeaderIconBtn
              icon={Brain}
              label="AI Memory"
              active={memoryPanelOpen}
              className="hidden lg:grid"
              onClick={toggleMemory}
            />
            <HeaderIconBtn
              icon={inspectorOpen ? PanelRightClose : PanelRightOpen}
              label={inspectorOpen ? "Hide inspector" : "Show inspector"}
              active={inspectorOpen}
              className="hidden lg:grid"
              onClick={toggleInspector}
            />
          </div>
        </header>

        {justMoved && (
          <div className="border-b border-gold/30 bg-gold/10 px-6 py-2 text-[12px] text-foreground">
            <Sparkles className="mr-1.5 inline h-3 w-3 text-gold" />
            {currentProject
              ? <>Moved to <span className="font-medium">{currentProject.name}</span> — citations, obligations and KB context re-linked.</>
              : <>Moved to <span className="font-medium">Independent</span> — project context detached.</>}
          </div>
        )}

        {loadingSession && loadingProgress && (
          <div className="border-b border-border bg-muted/30 px-6 py-2 text-[12px] text-muted-foreground">
            <Loader2 className="mr-1.5 inline h-3 w-3 animate-spin text-gold" />
            Loading conversation ({loadingProgress.loaded}/{loadingProgress.total} messages)…
          </div>
        )}

        <div
          ref={scrollRef}
          className="flex-1 overflow-y-auto"
          onScroll={() => {
            const el = scrollRef.current;
            if (!el) return;
            const isAtBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 100;
            setUserScrolledUp(!isAtBottom);
          }}
        >
          <div className="mx-auto w-full max-w-3xl px-6 py-8">
            {loadingSession && messages.length === 0 && (
              <div className="flex flex-col items-center justify-center gap-3 py-24 text-center text-muted-foreground">
                <Loader2 className="h-6 w-6 animate-spin text-gold" />
                <p className="text-[13px]">Loading conversation…</p>
              </div>
            )}
            {!hasConvo && !loadingSession && (
              <div className="rounded-xl border border-dashed border-border bg-card/40 p-8 text-center">
                <Sparkles className="mx-auto h-5 w-5 text-gold" />
                <p className="mt-3 font-display text-lg">Start a new line of research</p>
                <p className="mt-1 text-sm text-muted-foreground">Ask a question, or pick a prompt below to get started.</p>
                <div className="mt-5 flex flex-wrap justify-center gap-2">
                  {rotated.slice(0, 4).map((s) => (
                    <button
                      key={s.text}
                      type="button"
                      onClick={() => setInput(s.text)}
                      className="max-w-xs rounded-lg border border-border bg-card px-3 py-2 text-left text-[12px] text-muted-foreground transition hover:border-gold/40 hover:text-foreground"
                    >
                      {s.text.length > 60 ? s.text.slice(0, 57) + "…" : s.text}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="space-y-8">
              {messages.map((m, idx) => (
                <MessageBlock
                  key={m.id}
                  msg={m}
                  memoTitle={title}
                  sessionId={sessionIdParam}
                  messageIndex={idx}
                  deferFormatting={loadingSession}
                  defaultCollapsed={
                    m.role === "assistant"
                    && !m.streaming
                    && (loadingSession || m.id !== lastAssistantId)
                    && m.content.length > LARGE_MEMO_CHARS
                  }
                  isLastAssistant={!loadingSession && m.id === lastAssistantId}
                  onEdit={m.role === "user" && !busy ? handleEditMessage : undefined}
                  onRegenerate={
                    !loadingSession && m.id === lastAssistantId && !busy
                      ? handleRegenerateMessage
                      : undefined
                  }
                />
              ))}
            </div>
          </div>
        </div>

        {awaitingInput && !busy && directions.length > 0 && (
          <div className="mx-auto w-full max-w-3xl px-6 pb-2">
            <div className="rounded-xl border border-gold/30 bg-gold/5 p-4">
              <p className="mb-3 text-[12px] font-medium uppercase tracking-[0.15em] text-gold/80">
                Choose a research direction
              </p>
              <div className="flex flex-col gap-2">
                {directions.map((dir, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => { setAwaitingInput(false); setDirections([]); send(dir); }}
                    className="rounded-lg border border-border bg-card px-4 py-2.5 text-left text-[13px] text-foreground transition hover:border-gold/50 hover:bg-gold/10"
                  >
                    {dir}
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}

        {awaitingInput && !busy && directions.length === 0 && (
          <div className="mx-auto w-full max-w-3xl px-6 pb-2">
            <div className="flex items-center gap-2 rounded-xl border border-gold/30 bg-gold/5 px-4 py-3 text-[13px] text-foreground">
              <Sparkles className="h-3.5 w-3.5 shrink-0 text-gold" />
              Type your answer or clarification below to continue the research
            </div>
          </div>
        )}

        {userScrolledUp && (
          <div className="pointer-events-none absolute bottom-24 left-1/2 z-20 -translate-x-1/2">
            <button
              type="button"
              className="pointer-events-auto flex items-center gap-1.5 rounded-full border border-border bg-background px-3 py-1.5 text-[12px] text-muted-foreground shadow-lg transition hover:bg-accent hover:text-foreground"
              onClick={() => {
                setUserScrolledUp(false);
                scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
              }}
            >
              <ChevronDown className="h-3.5 w-3.5" /> Scroll to bottom
            </button>
          </div>
        )}

        <div className="border-t border-border bg-background px-6 py-4">
          <form onSubmit={(e) => { e.preventDefault(); send(input); }} className="mx-auto w-full max-w-3xl">
            <div className="group relative rounded-2xl border border-border bg-card shadow-elegant focus-within:border-gold/60 focus-within:shadow-ring-gold">
              {(pendingFile || pendingText) && (
                <div className="flex flex-wrap gap-2 px-4 pt-2.5">
                  {pendingFile && (
                    <AttachmentCard
                      name={pendingFile.name}
                      ext={fileExtLabel(pendingFile.name)}
                      onRemove={() => setPendingFile(null)}
                    />
                  )}
                  {pendingText && (
                    <AttachmentCard
                      name="pasted_text.txt"
                      ext="TXT"
                      onRemove={() => setPendingText(null)}
                    />
                  )}
                </div>
              )}
              <textarea
                value={displayInput}
                onChange={(e) => {
                  if (voice.listening) return;
                  absorbLongInput(e.target.value);
                }}
                readOnly={voice.listening}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); } }}
                rows={2}
                placeholder={
                  voice.listening
                    ? "Listening…"
                    : pendingText
                      ? "Add a short instruction (optional)…"
                      : "Ask a follow-up, or paste a clause to review…"
                }
                className={cn(
                  "block w-full resize-none rounded-2xl bg-transparent px-4 py-3 text-[14px] leading-relaxed text-foreground placeholder:text-muted-foreground/70 focus:outline-none",
                  voice.listening && voice.interimTranscript && "text-foreground/80",
                )}
              />
              <div className="flex items-center justify-between border-t border-border/70 px-2 py-1.5">
                <div className="flex flex-wrap items-center gap-1">
                  <button type="button" onClick={() => fileRef.current?.click()} className="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-accent">
                    <Paperclip className="h-3.5 w-3.5" /> PDF / DOCX
                  </button>
                  <ModeMenu mode={mode} onChange={setMode} />
                  <ProjectMenu value={projectId} onChange={handleProjectChange} confirm itemLabel={title} />
                </div>

                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => {
                      const next = !deep;
                      setDeep(next);
                      if (next && Notification.permission === "default") {
                        Notification.requestPermission().catch(() => {});
                      }
                    }}
                    aria-pressed={deep}
                    className={cn(
                      "flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs transition",
                      deep ? "border-gold/60 bg-gold/10 text-foreground" : "border-transparent text-muted-foreground hover:bg-accent",
                    )}
                  >
                    <Sparkles className={cn("h-3.5 w-3.5", deep && "text-gold")} /> Deep
                  </button>
                  <button
                    type="button"
                    onClick={voice.toggle}
                    className={cn(
                      "hidden h-8 w-8 place-items-center rounded-md text-muted-foreground hover:bg-accent sm:grid",
                      voice.listening && "animate-pulse bg-gold/10 text-gold ring-1 ring-gold/40",
                      voice.error && "text-destructive",
                    )}
                    aria-label="Voice"
                    title={voice.error ?? (voice.listening ? "Stop listening" : "Voice input")}
                    aria-pressed={voice.listening}
                  >
                    <Mic className="h-4 w-4" />
                  </button>
                  {busy ? (
                    <button
                      type="button"
                      onClick={stop}
                      className="grid h-8 w-8 place-items-center rounded-md bg-primary text-primary-foreground transition hover:opacity-90"
                      aria-label="Stop generating"
                      title="Stop generating"
                    >
                      <Square className="h-3.5 w-3.5 fill-current" />
                    </button>
                  ) : (
                    <button
                      type="submit"
                      disabled={(!input.trim() && !pendingText) || voice.listening}
                      className="grid h-8 w-8 place-items-center rounded-md bg-primary text-primary-foreground transition hover:opacity-90 disabled:opacity-40"
                      aria-label="Send"
                    >
                      <ArrowUp className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>
            </div>
            {voice.listening && <VoiceListeningIndicator />}
            {voice.error && !voice.listening && (
              <p className="mt-2 flex items-center justify-center gap-1.5 text-center text-[11px] text-destructive">
                <Mic className="h-3 w-3" /> {voice.error}
              </p>
            )}
            <p className="mt-2 text-center text-[11px] text-muted-foreground">
              Outputs may be inaccurate. Verify all citations before reliance. Human review required for filings.
            </p>
          </form>
        </div>
      </div>

      {memoryPanelOpen && (
        <MemoryPanel
          projectId={projectId ?? undefined}
          onClose={() => setMemoryPanelOpen(false)}
        />
      )}

      {inspectorOpen && (
        <aside className="hidden w-[380px] shrink-0 flex-col border-l border-border bg-card/40 lg:flex">
          <div className="border-b border-border px-5 py-4">
            <div className="text-[10px] uppercase tracking-[0.22em] text-muted-foreground">Sources & Context</div>
            <div className="mt-1 font-display text-lg">Inspector</div>
            {sources.length > 0 && (
              <div className="mt-1 text-[11px] text-muted-foreground">
                {sources.length} source{sources.length !== 1 ? "s" : ""} · {sources.filter((s) => s.metadata?.fetched).length} verified
              </div>
            )}
          </div>

          {pinned.size > 0 && (
            <div className="border-b border-border px-3 py-2">
              <div className="mb-1 px-1 text-[9px] uppercase tracking-wider text-gold">Pinned</div>
              <div className="space-y-3">
                {Array.from(pinned).map((p) => (
                  <PinnedCard key={p} tab={p} onUnpin={() => togglePin(p)} sources={sources} />
                ))}
              </div>
            </div>
          )}

          <div className="flex flex-wrap gap-1 border-b border-border px-3 py-2">
            {TABS.map((t) => {
              const Icon = t.icon;
              const active = tab === t.id;
              return (
                <button
                  key={t.id}
                  onClick={() => setTab(t.id)}
                  className={cn(
                    "flex items-center gap-1.5 rounded-md px-2 py-1 text-[10.5px] uppercase tracking-wider transition",
                    active ? "bg-gold/15 text-foreground ring-1 ring-gold/30" : "text-muted-foreground hover:bg-accent hover:text-foreground",
                  )}
                >
                  <Icon className={cn("h-3 w-3", active && "text-gold")} />
                  {t.id}
                </button>
              );
            })}
          </div>

          <div className="flex-1 overflow-y-auto px-5 py-5">
            <div className="mb-3 flex items-center justify-end">
              <button
                onClick={() => togglePin(tab)}
                className="flex items-center gap-1 rounded-md border border-border bg-background px-2 py-0.5 text-[10px] text-muted-foreground hover:border-gold/40 hover:text-foreground"
              >
                {pinned.has(tab) ? <PinOff className="h-3 w-3" /> : <Pin className="h-3 w-3" />}
                {pinned.has(tab) ? "Unpin" : "Pin section"}
              </button>
            </div>
            <TabView tab={tab} sources={sources} />
          </div>
        </aside>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Mode menu
// ---------------------------------------------------------------------------
function ModeMenu({ mode, onChange }: { mode: AiMode; onChange: (m: AiMode) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-1.5 rounded-md border border-border bg-background px-2 py-1 text-xs text-foreground hover:border-gold/50"
      >
        <Sparkles className="h-3 w-3 text-gold" /> {mode} <ChevronDown className="h-3 w-3 opacity-60" />
      </button>
      {open && (
        <div className="absolute bottom-full left-0 z-20 mb-2 w-72 overflow-hidden rounded-lg border border-border bg-card shadow-elegant">
          {AI_MODES.map((m) => (
            <button
              key={m.id}
              type="button"
              onClick={() => { onChange(m.id); setOpen(false); }}
              className={cn("flex w-full flex-col items-start gap-0.5 px-3.5 py-2 text-left hover:bg-accent/60", m.id === mode && "bg-accent/50")}
            >
              <span className="text-[12px] font-medium">{m.id}</span>
              <span className="text-[10px] text-muted-foreground">{m.hint}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Compact header icon button
// ---------------------------------------------------------------------------
function HeaderIconBtn({
  icon: Icon,
  label,
  onClick,
  disabled,
  active,
  spinning,
  className,
}: {
  icon: typeof Plus;
  label: string;
  onClick?: () => void;
  disabled?: boolean;
  active?: boolean;
  spinning?: boolean;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={label}
      aria-label={label}
      className={cn(
        "grid h-7 w-7 place-items-center rounded-md text-muted-foreground transition hover:bg-accent hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40",
        active && "bg-accent text-foreground",
        className,
      )}
    >
      <Icon className={cn("h-3.5 w-3.5", spinning && "animate-spin")} />
    </button>
  );
}

// ---------------------------------------------------------------------------
// Inspector tab views
// ---------------------------------------------------------------------------
function TabView({ tab, sources }: { tab: InspectorTab; sources: Source[] }) {
  switch (tab) {
    case "Citations": return <CitationsView sources={sources} />;
    case "Authorities": return <AuthoritiesView sources={sources} />;
    case "Obligations": return <EmptyInspector label="Obligations" />;
    case "Timeline": return <EmptyInspector label="Timeline events" />;
    case "Similar Cases": return <EmptyInspector label="Similar cases" />;
    case "Contradictions": return <EmptyInspector label="Contradictions" />;
    case "Related Contracts": return <EmptyInspector label="Related contracts" />;
    case "AI Reasoning": return <EmptyInspector label="AI reasoning steps" />;
  }
}

function PinnedCard({ tab, onUnpin, sources }: { tab: InspectorTab; onUnpin: () => void; sources: Source[] }) {
  return (
    <div className="rounded-md border border-gold/30 bg-gold/5 p-2.5">
      <div className="mb-1 flex items-center justify-between">
        <span className="text-[10px] uppercase tracking-wider text-gold">{tab}</span>
        <button onClick={onUnpin} className="text-muted-foreground hover:text-foreground"><PinOff className="h-3 w-3" /></button>
      </div>
      <div className="max-h-40 overflow-hidden text-[12px]">
        <TabView tab={tab} sources={sources} />
      </div>
    </div>
  );
}

function EmptyInspector({ label }: { label: string }) {
  return (
    <p className="py-8 text-center text-[12px] text-muted-foreground">
      {label} will appear here after a research response.
    </p>
  );
}

const SOURCE_TYPE_LABELS: Record<string, string> = {
  indiankanoon: "Indian Kanoon",
  indiacode: "India Code",
  escr: "e-SCR",
  supremecourt: "Supreme Court",
};

const SOURCES_PAGE_SIZE = 15;

function CitationsView({ sources }: { sources: Source[] }) {
  const [showAll, setShowAll] = useState(false);
  if (!sources.length) return <EmptyInspector label="Citations" />;

  const fetched = sources.filter((s) => s.metadata?.fetched);
  const snippetOnly = sources.filter((s) => !s.metadata?.fetched);

  // Cap initial render to prevent a 1000+ DOM-node blast when sources arrive.
  // Mounting all cards at once triggers synchronous layout for every element.
  const visibleFetched = showAll ? fetched : fetched.slice(0, SOURCES_PAGE_SIZE);
  const remainingSlots = SOURCES_PAGE_SIZE - visibleFetched.length;
  const visibleSnippet = showAll ? snippetOnly : snippetOnly.slice(0, Math.max(0, remainingSlots));
  const hiddenCount = sources.length - visibleFetched.length - visibleSnippet.length;

  return (
    <div className="space-y-4">
      {fetched.length > 0 && (
        <div>
          <div className="mb-2 flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-green-600">
            <span className="h-1.5 w-1.5 rounded-full bg-green-500" />
            Verified — {fetched.length} source{fetched.length !== 1 ? "s" : ""}
          </div>
          <div className="space-y-2">
            {visibleFetched.map((s, i) => <SourceCard key={i} source={s} />)}
          </div>
        </div>
      )}
      {snippetOnly.length > 0 && (
        <div>
          <div className="mb-2 flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-muted-foreground">
            <span className="h-1.5 w-1.5 rounded-full bg-muted-foreground/40" />
            Snippet only — {snippetOnly.length} source{snippetOnly.length !== 1 ? "s" : ""}
          </div>
          <div className="space-y-2">
            {visibleSnippet.map((s, i) => <SourceCard key={i} source={s} />)}
          </div>
        </div>
      )}
      {!showAll && hiddenCount > 0 && (
        <button
          onClick={() => setShowAll(true)}
          className="w-full rounded-md border border-border bg-background py-1.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground"
        >
          Show {hiddenCount} more source{hiddenCount !== 1 ? "s" : ""}
        </button>
      )}
    </div>
  );
}

function AuthoritiesView({ sources }: { sources: Source[] }) {
  const [showAll, setShowAll] = useState(false);
  if (!sources.length) return <EmptyInspector label="Authorities" />;

  const sorted = [...sources].sort((a, b) => b.score - a.score);
  const visible = showAll ? sorted : sorted.slice(0, SOURCES_PAGE_SIZE);
  const hiddenCount = sorted.length - visible.length;

  return (
    <div className="space-y-2">
      {visible.map((s, i) => (
        <div key={i} className="rounded-md border border-border bg-background p-3">
          <div className="flex items-start justify-between gap-2">
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-1.5 flex-wrap">
                <span className={cn(
                  "rounded px-1.5 py-px text-[9px] uppercase tracking-wider font-medium",
                  s.metadata?.authority_tier === "primary"
                    ? "bg-gold/15 text-gold"
                    : "bg-muted text-muted-foreground",
                )}>
                  {s.metadata?.authority_tier ?? "secondary"}
                </span>
                <span className="rounded bg-muted px-1.5 py-px text-[9px] uppercase tracking-wider text-muted-foreground">
                  {SOURCE_TYPE_LABELS[s.metadata?.source_type] ?? s.metadata?.source_type}
                </span>
              </div>
              <a
                href={s.url}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-1.5 block text-[12px] font-medium text-foreground hover:text-gold line-clamp-2"
              >
                {s.title || s.source}
              </a>
            </div>
            <div className="flex items-center gap-1 shrink-0">
              <span className="text-[10px] tabular-nums text-muted-foreground">
                {Math.round(s.score * 100)}%
              </span>
              {s.metadata?.fetched && (
                <span className="h-1.5 w-1.5 rounded-full bg-green-500" title="Fetched & verified" />
              )}
            </div>
          </div>
        </div>
      ))}
      {!showAll && hiddenCount > 0 && (
        <button
          onClick={() => setShowAll(true)}
          className="w-full rounded-md border border-border bg-background py-1.5 text-[11px] text-muted-foreground hover:bg-accent hover:text-foreground"
        >
          Show {hiddenCount} more authorit{hiddenCount !== 1 ? "ies" : "y"}
        </button>
      )}
    </div>
  );
}

function SourceCard({ source: s }: { source: Source }) {
  return (
    <div className="rounded-md border border-border bg-background p-3">
      <div className="flex items-start gap-2">
        <span className={cn(
          "mt-1 h-1.5 w-1.5 shrink-0 rounded-full",
          s.metadata?.fetched ? "bg-green-500" : "bg-muted-foreground/30",
        )} />
        <div className="flex-1 min-w-0">
          <a
            href={s.url}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-start gap-1 text-[12px] font-medium text-foreground hover:text-gold"
          >
            <span className="flex-1 line-clamp-2">{s.title || s.source}</span>
            <ExternalLink className="mt-0.5 h-3 w-3 shrink-0 opacity-50" />
          </a>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            <span className="rounded bg-muted px-1.5 py-px text-[9px] uppercase tracking-wider text-muted-foreground">
              {SOURCE_TYPE_LABELS[s.metadata?.source_type] ?? s.metadata?.source_type}
            </span>
            {s.metadata?.fetched && (
              <span className="rounded bg-green-500/10 px-1.5 py-px text-[9px] font-medium uppercase tracking-wider text-green-600">
                verified
              </span>
            )}
            <span className="text-[10px] tabular-nums text-muted-foreground">
              rel. {Math.round(s.score * 100)}%
            </span>
          </div>
          {s.content && (
            <p className="mt-1.5 line-clamp-3 text-[11px] leading-relaxed text-muted-foreground">
              {s.content}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Message block
// ---------------------------------------------------------------------------
const MessageBlock = memo(function MessageBlock({
  msg,
  memoTitle,
  sessionId,
  messageIndex = 0,
  deferFormatting = false,
  defaultCollapsed = false,
  isLastAssistant = false,
  onEdit,
  onRegenerate,
}: {
  msg: Msg;
  memoTitle: string;
  sessionId?: string;
  messageIndex?: number;
  deferFormatting?: boolean;
  defaultCollapsed?: boolean;
  isLastAssistant?: boolean;
  onEdit?: (msgId: string, newContent: string) => void;
  onRegenerate?: (msgId: string) => void;
}) {
  const [copied, setCopied] = useState(false);
  const [saved, setSaved] = useState(false);
  const [exporting, setExporting] = useState<"docx" | "pdf" | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(!defaultCollapsed);
  const [feedback, setFeedback] = useState<"up" | "down" | null>(null);
  const [editing, setEditing] = useState(false);
  const [editContent, setEditContent] = useState("");
  const [formatReady, setFormatReady] = useState(!msg.streaming);

  useEffect(() => {
    if (msg.streaming) {
      setFormatReady(false);
      return;
    }
    if (deferFormatting) {
      setFormatReady(false);
      return;
    }
    // Collapsed memos render memoPreview only — skip expensive markdown until expanded.
    if (defaultCollapsed && !expanded) {
      setFormatReady(false);
      return;
    }
    const delay = isLastAssistant
      ? 48
      : 120 + messageIndex * FORMAT_STAGGER_MS;
    const id = window.setTimeout(() => setFormatReady(true), delay);
    return () => window.clearTimeout(id);
  }, [msg.streaming, msg.id, deferFormatting, defaultCollapsed, expanded, isLastAssistant, messageIndex]);

  useEffect(() => {
    setExpanded(!defaultCollapsed);
  }, [defaultCollapsed, msg.id]);

  const isCollapsed = defaultCollapsed && !expanded && !msg.streaming;

  const exportOptions = useMemo(
    () => ({
      title: memoTitle || "Legal Research Memo",
      content: msg.content,
      sessionId,
    }),
    [memoTitle, msg.content, sessionId],
  );

  async function handleSaveMemo() {
    setExportError(null);
    try {
      await saveAsMemo(exportOptions);
      setSaved(true);
      setTimeout(() => setSaved(false), 1500);
    } catch {
      setExportError("Could not save memo");
    }
  }

  async function handleExportDocx() {
    setExportError(null);
    setExporting("docx");
    try {
      await exportDocx(exportOptions);
    } catch {
      setExportError("Could not export DOCX");
    } finally {
      setExporting(null);
    }
  }

  async function handleExportPdf() {
    setExportError(null);
    setExporting("pdf");
    try {
      await exportPdf(exportOptions);
    } catch {
      setExportError("Could not export PDF");
    } finally {
      setExporting(null);
    }
  }

  if (msg.role === "user") {
    return (
      <div className="group flex gap-3">
        <div className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-accent text-accent-foreground">
          <User className="h-4 w-4" />
        </div>
        <div className="flex-1">
          <div className="flex items-baseline gap-2 text-[11px] uppercase tracking-[0.2em] text-muted-foreground">
            <span>You</span>
            {msg.timestamp && (
              <span className="normal-case tracking-normal text-[10px] opacity-0 transition group-hover:opacity-70">
                {formatTimestamp(msg.timestamp)}
              </span>
            )}
          </div>
          {editing ? (
            <div className="mt-1">
              <textarea
                className="w-full resize-none rounded-lg border border-gold/40 bg-card px-3 py-2 text-[14px] leading-relaxed text-foreground focus:outline-none focus:border-gold/70"
                rows={3}
                value={editContent}
                onChange={(e) => setEditContent(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") setEditing(false);
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    if (editContent.trim()) { onEdit?.(msg.id, editContent.trim()); setEditing(false); }
                  }
                }}
                autoFocus
              />
              <div className="mt-1.5 flex gap-1.5">
                <button
                  type="button"
                  onClick={() => { if (editContent.trim()) { onEdit?.(msg.id, editContent.trim()); setEditing(false); } }}
                  disabled={!editContent.trim()}
                  className="rounded-md bg-primary px-3 py-1 text-[12px] text-primary-foreground hover:opacity-90 disabled:opacity-40"
                >Send</button>
                <button
                  type="button"
                  onClick={() => setEditing(false)}
                  className="rounded-md border border-border px-3 py-1 text-[12px] text-muted-foreground hover:bg-accent"
                >Cancel</button>
              </div>
            </div>
          ) : (
            <>
              {msg.content ? (
                <p className="mt-1 whitespace-pre-wrap text-[15px] leading-relaxed text-foreground">{msg.content}</p>
              ) : null}
              {msg.attachments && msg.attachments.length > 0 && (
                <div className={cn("flex flex-wrap gap-2", msg.content ? "mt-2" : "mt-1")}>
                  {msg.attachments.map((a) => (
                    <AttachmentCard key={a.id} name={a.name} ext={a.ext} />
                  ))}
                </div>
              )}
              {onEdit && (
                <button
                  type="button"
                  onClick={() => { setEditContent(resolveUserMessageText(msg)); setEditing(true); }}
                  className="mt-1 flex items-center gap-1 text-[11px] text-muted-foreground opacity-0 transition group-hover:opacity-60 hover:!opacity-100"
                >
                  <Pencil className="h-3 w-3" /> Edit
                </button>
              )}
            </>
          )}
        </div>
      </div>
    );
  }

  const showContent = Boolean(msg.content);

  return (
    <div className="group flex gap-3">
      <div className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground ring-1 ring-gold/40">
        <Sparkles className="h-4 w-4 text-gold" />
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 text-[11px] uppercase tracking-[0.2em] text-muted-foreground">
          <span>Nyaya AI</span>
          {msg.streaming && <Loader2 className="h-3 w-3 animate-spin text-gold" />}
          {msg.error && <span className="rounded-sm bg-destructive/10 px-1.5 py-px text-[9px] text-destructive">Error</span>}
          {!msg.streaming && msg.timestamp && (
            <span className="normal-case tracking-normal text-[10px] opacity-0 transition group-hover:opacity-70">
              {formatTimestamp(msg.timestamp)}
            </span>
          )}
        </div>

        {msg.streaming && (
          <AgentProgress
            events={msg.agentProgress ?? []}
            isActive
          />
        )}

        {isCollapsed ? (
          <div className="mt-3 rounded-lg border border-border/80 bg-muted/20 p-4">
            <p className="text-[13px] leading-relaxed text-muted-foreground">
              {memoPreview(msg.content)}
            </p>
            <button
              type="button"
              onClick={() => setExpanded(true)}
              className="mt-3 flex items-center gap-1.5 rounded-md border border-gold/40 bg-gold/10 px-3 py-1.5 text-[12px] font-medium text-foreground transition hover:bg-gold/15"
            >
              <ChevronDown className="h-3.5 w-3.5 text-gold" />
              Show full research ({wordCount(msg.content).toLocaleString()} words)
            </button>
          </div>
        ) : null}

        {/* Plain text while streaming (cheap); full markdown once complete. */}
        {showContent && !isCollapsed && (
          <div className="mt-3">
            {msg.streaming || !formatReady || deferFormatting ? (
              <StreamingPlainText content={msg.content} />
            ) : (
              <MarkdownRenderer content={msg.content} sources={msg.sources ?? EMPTY_SOURCES} />
            )}
            {msg.streaming && (
              <span className="ml-0.5 inline-block h-[1.05em] w-[2px] translate-y-[0.15em] animate-pulse rounded-sm bg-gold align-text-bottom" />
            )}
          </div>
        )}

        {defaultCollapsed && expanded && !msg.streaming ? (
          <button
            type="button"
            onClick={() => setExpanded(false)}
            className="mt-2 flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground"
          >
            <ChevronDown className="h-3 w-3 rotate-180" />
            Collapse
          </button>
        ) : null}

        {/* Source count badge */}
        {!msg.streaming && msg.sources?.length ? (
          <div className="mt-3 flex items-center gap-1.5 text-[11px] text-muted-foreground">
            <Quote className="h-3 w-3 text-gold/70" />
            <span>{msg.sources.length} source{msg.sources.length !== 1 ? "s" : ""} · {msg.sources.filter((s) => s.metadata?.fetched).length} verified — see Inspector</span>
          </div>
        ) : null}

        {/* Action toolbar */}
        {!msg.streaming && msg.content && !msg.error && !isCollapsed && (
          <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
            <ActionBtn
              icon={copied ? Check : Copy}
              label={copied ? "Copied" : "Copy"}
              onClick={() => {
                navigator.clipboard?.writeText(msg.content);
                setCopied(true);
                setTimeout(() => setCopied(false), 1200);
              }}
            />
            <ActionBtn
              icon={saved ? Check : Save}
              label={saved ? "Saved" : "Save as memo"}
              onClick={handleSaveMemo}
            />
            <ActionBtn
              icon={exporting === "docx" ? Loader2 : FileDown}
              label={exporting === "docx" ? "Exporting…" : "Export DOCX"}
              onClick={handleExportDocx}
              disabled={exporting !== null}
              spinning={exporting === "docx"}
            />
            <ActionBtn
              icon={exporting === "pdf" ? Loader2 : FileDown}
              label={exporting === "pdf" ? "Exporting…" : "Export PDF"}
              onClick={handleExportPdf}
              disabled={exporting !== null}
              spinning={exporting === "pdf"}
            />
            <div className="flex items-center gap-0.5 border-l border-border/60 pl-1.5 ml-0.5">
              <button
                type="button"
                title="Good response"
                onClick={async () => {
                  const next = feedback === "up" ? null : "up";
                  setFeedback(next);
                  if (next && sessionId) await submitFeedback(sessionId, msg.id, 1);
                }}
                className={cn(
                  "rounded-md p-1 transition hover:bg-accent",
                  feedback === "up" ? "text-emerald-500" : "text-muted-foreground",
                )}
              >
                <ThumbsUp className="h-3 w-3" />
              </button>
              <button
                type="button"
                title="Bad response"
                onClick={async () => {
                  const next = feedback === "down" ? null : "down";
                  setFeedback(next);
                  if (next && sessionId) await submitFeedback(sessionId, msg.id, -1);
                }}
                className={cn(
                  "rounded-md p-1 transition hover:bg-accent",
                  feedback === "down" ? "text-destructive" : "text-muted-foreground",
                )}
              >
                <ThumbsDown className="h-3 w-3" />
              </button>
            </div>
            {isLastAssistant && onRegenerate && (
              <div className="flex items-center gap-0.5 border-l border-border/60 pl-1.5 ml-0.5">
                <ActionBtn icon={RefreshCw} label="Regenerate" onClick={() => onRegenerate(msg.id)} />
              </div>
            )}
            {exportError ? (
              <span className="px-1 text-destructive">{exportError}</span>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
});

function ActionBtn({
  icon: Icon,
  label,
  onClick,
  disabled,
  spinning,
}: {
  icon: typeof Copy;
  label: string;
  onClick?: () => void;
  disabled?: boolean;
  spinning?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="flex items-center gap-1 rounded-md px-2 py-1 hover:bg-accent disabled:cursor-not-allowed disabled:opacity-50"
    >
      <Icon className={cn("h-3 w-3", spinning && "animate-spin")} /> {label}
    </button>
  );
}
