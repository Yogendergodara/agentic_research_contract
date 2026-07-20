import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useState, memo, useMemo } from "react";
import { Sparkles, Loader2, User, Scale } from "lucide-react";
import { getSharedMessages, type SessionMessage } from "@/lib/api/sessions";
import { AttachmentCard, hydrateUserMessageDisplay } from "@/components/attachment-card";

export const Route = createFileRoute("/share/$token")({
  head: () => ({ meta: [{ title: "Shared Research — Nyaya AI" }] }),
  component: SharedSession,
});

// ---------------------------------------------------------------------------
// Minimal inline markdown renderer for the read-only view
// ---------------------------------------------------------------------------
function renderText(text: string): React.ReactNode {
  const parts: React.ReactNode[] = [];
  let last = 0;
  let k = 0;
  const re = /(\*\*([^*]+)\*\*)|(`([^`]+)`)/g;
  let m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    if (m[1]) parts.push(<strong key={k++}>{m[2]}</strong>);
    else if (m[3]) parts.push(<code key={k++} className="rounded bg-muted/60 px-1 font-mono text-[12px]">{m[4]}</code>);
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

const SharedMarkdown = memo(function SharedMarkdown({ content }: { content: string }) {
  return (
    <div className="max-w-none">
      {content.split("\n").map((line, i) => {
        if (line.startsWith("## ")) return <h2 key={i} className="mt-5 mb-2 font-semibold text-[16px] text-foreground">{line.slice(3)}</h2>;
        if (line.startsWith("### ")) return <h3 key={i} className="mt-4 mb-1 font-semibold text-[14px] text-foreground">{line.slice(4)}</h3>;
        if (line.startsWith("- ") || line.startsWith("* ")) return (
          <div key={i} className="flex gap-2 my-1 text-[14px] text-foreground">
            <span className="mt-[6px] h-1.5 w-1.5 shrink-0 rounded-full bg-gold/70" />
            <span>{renderText(line.slice(2))}</span>
          </div>
        );
        if (line.trim() === "") return <div key={i} className="h-2" />;
        return <p key={i} className="my-1.5 text-[14px] leading-relaxed text-foreground">{renderText(line)}</p>;
      })}
    </div>
  );
});

// ---------------------------------------------------------------------------
// Main shared session view
// ---------------------------------------------------------------------------
function SharedSession() {
  const { token } = Route.useParams();
  const [messages, setMessages] = useState<SessionMessage[]>([]);
  const [loading, setLoading] = useState(true);
  const [notFound, setNotFound] = useState(false);

  useEffect(() => {
    getSharedMessages(token).then((msgs) => {
      setLoading(false);
      if (!msgs.length) setNotFound(true);
      else setMessages(msgs);
    });
  }, [token]);

  const title = useMemo(() => messages[0]?.content?.slice(0, 64) || "Shared Research", [messages]);

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-background">
        <Loader2 className="h-6 w-6 animate-spin text-gold" />
      </div>
    );
  }

  if (notFound) {
    return (
      <div className="flex h-screen flex-col items-center justify-center gap-3 bg-background text-center">
        <Scale className="h-8 w-8 text-muted-foreground" />
        <p className="text-lg font-medium text-foreground">Link expired or not found</p>
        <p className="text-sm text-muted-foreground">This share link may have been revoked or doesn't exist.</p>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-background">
      <header className="sticky top-0 z-10 flex h-14 items-center justify-between border-b border-border bg-background/90 px-6 backdrop-blur">
        <div className="flex items-center gap-2 text-sm">
          <Scale className="h-4 w-4 text-gold" />
          <span className="font-display font-semibold text-foreground">Nyaya AI</span>
          <span className="text-muted-foreground">·</span>
          <span className="truncate text-muted-foreground">{title}</span>
        </div>
        <span className="rounded-full border border-border px-2.5 py-0.5 text-[10px] uppercase tracking-wider text-muted-foreground">Read-only</span>
      </header>

      <main className="mx-auto max-w-3xl px-6 py-8">
        <div className="space-y-8">
          {messages.map((m) => (
            <div key={m.id} className="flex gap-3">
              <div className={`grid h-8 w-8 shrink-0 place-items-center rounded-full ${
                m.role === "user"
                  ? "bg-accent text-accent-foreground"
                  : "bg-primary text-primary-foreground ring-1 ring-gold/40"
              }`}>
                {m.role === "user"
                  ? <User className="h-4 w-4" />
                  : <Sparkles className="h-4 w-4 text-gold" />}
              </div>
              <div className="flex-1 min-w-0">
                <div className="text-[11px] uppercase tracking-[0.2em] text-muted-foreground mb-1">
                  {m.role === "user" ? "User" : "Nyaya AI"}
                </div>
                {m.role === "user" ? (() => {
                  const { content, attachments } = hydrateUserMessageDisplay(m.content, m.id);
                  return (
                    <>
                      {content ? (
                        <p className="whitespace-pre-wrap text-[15px] leading-relaxed text-foreground">{content}</p>
                      ) : null}
                      {attachments.length > 0 && (
                        <div className={content ? "mt-2 flex flex-wrap gap-2" : "flex flex-wrap gap-2"}>
                          {attachments.map((a) => (
                            <AttachmentCard key={a.id} name={a.name} ext={a.ext} />
                          ))}
                        </div>
                      )}
                    </>
                  );
                })() : <SharedMarkdown content={m.content} />}
              </div>
            </div>
          ))}
        </div>

        <div className="mt-12 flex items-center justify-center gap-2 text-[11px] text-muted-foreground">
          <Scale className="h-3 w-3 text-gold" />
          Powered by <span className="font-medium text-foreground">Nyaya AI</span> — AI Legal Intelligence
        </div>
      </main>
    </div>
  );
}
