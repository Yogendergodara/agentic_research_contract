import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useMemo, useRef, useState } from "react";
import {
  ArrowUp,
  Paperclip,
  Sparkles,
  Scale,
  BookOpen,
  Mic,
  ChevronDown,
  Shield,
  FileSignature,
  FileText,
  GitCompare,
  Search,
} from "lucide-react";
import { AI_MODES, PROMPT_SUGGESTIONS, type AiMode } from "@/lib/mock-data";
import { cn } from "@/lib/utils";
import { CommandPalette } from "@/components/command-palette";
import { ShortcutHint } from "@/components/shortcut-hint";
import { VoiceListeningIndicator } from "@/components/voice-listening-indicator";
import { useVoiceInput } from "@/lib/use-voice-input";
import { setPendingAttach, setPendingTextAttach } from "@/lib/pending-attach";
import { AttachmentCard, fileExtLabel, isLongTextInput } from "@/components/attachment-card";

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "Nyaya AI — Search laws, judgments, contracts" },
      { name: "description", content: "Ask anything across statutes, judgments, regulations and contracts. AI-native legal research with verified citations." },
    ],
  }),
  component: Landing,
});

const PROMPT_ICONS: Record<string, typeof Search> = {
  shield: Shield,
  draft: FileSignature,
  review: FileText,
  compare: GitCompare,
  book: BookOpen,
  scale: Scale,
};

function Landing() {
  const navigate = useNavigate();
  const fileRef = useRef<HTMLInputElement>(null);
  const [q, setQ] = useState("");
  const [mode, setMode] = useState<AiMode>("Research");
  const [deep, setDeep] = useState(false);
  const [modeOpen, setModeOpen] = useState(false);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [pendingText, setPendingText] = useState<string | null>(null);

  const voice = useVoiceInput((text) => setQ((prev) => (prev ? `${prev} ${text}` : text)));

  const rotated = useMemo(() => {
    const day = Math.floor(Date.now() / (1000 * 60 * 60 * 24));
    const start = day % PROMPT_SUGGESTIONS.length;
    return [...PROMPT_SUGGESTIONS.slice(start), ...PROMPT_SUGGESTIONS.slice(0, start)].slice(0, 5);
  }, []);

  const displayQ =
    voice.listening && voice.interimTranscript
      ? `${q}${q ? " " : ""}${voice.interimTranscript}`
      : q;

  function absorbLongInput(next: string) {
    if (!isLongTextInput(next)) {
      setQ(next);
      return;
    }
    setPendingText((prev) => (prev ? `${prev}\n\n${next.trim()}` : next.trim()));
    setQ("");
  }

  const submit = (text: string, withMode = mode) => {
    if (voice.listening) return;
    const prompt = text.trim();
    if (!prompt && !pendingText) return;
    if (pendingFile) {
      setPendingAttach(pendingFile);
    }
    if (pendingText) {
      setPendingTextAttach(pendingText);
    }
    const qParam = prompt || (pendingText ? "Analyze the attached text" : "");
    navigate({ to: "/research", search: { q: qParam, mode: withMode, deep: deep ? 1 : 0 } as never });
  };

  function handleAttachClick() {
    fileRef.current?.click();
  }

  return (
    <div className="relative flex min-h-screen flex-col">
      <CommandPalette />
      <input
        ref={fileRef}
        type="file"
        accept=".pdf,.docx,.doc,.txt"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0] ?? null;
          setPendingFile(file);
          if (file) setPendingAttach(file);
          e.target.value = "";
        }}
      />
      <header className="flex items-center justify-between px-8 py-5">
        <div className="text-[11px] uppercase tracking-[0.3em] text-muted-foreground">
          India · Global · Enterprise
        </div>
        <div className="flex items-center gap-3 text-sm">
          <button type="button" onClick={() => navigate({ to: "/login" })} className="text-muted-foreground hover:text-foreground">Sign in</button>
          <button type="button" onClick={() => navigate({ to: "/login" })} className="rounded-md bg-primary px-4 py-2 text-primary-foreground hover:opacity-90">
            Start free
          </button>
        </div>
      </header>

      <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col items-center justify-center px-6 pb-24">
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

        <form
          onSubmit={(e) => { e.preventDefault(); submit(q); }}
          className="mt-9 w-full"
        >
          <div className="group relative rounded-2xl border border-border bg-card shadow-elegant transition focus-within:border-gold/60 focus-within:shadow-ring-gold">
            {(pendingFile || pendingText) && (
              <div className="flex flex-wrap gap-2 px-5 pt-3">
                {pendingFile && (
                  <AttachmentCard
                    name={pendingFile.name}
                    ext={fileExtLabel(pendingFile.name)}
                    onRemove={() => {
                      setPendingFile(null);
                      setPendingAttach(null);
                    }}
                  />
                )}
                {pendingText && (
                  <AttachmentCard
                    name="pasted_text.txt"
                    ext="TXT"
                    onRemove={() => {
                      setPendingText(null);
                      setPendingTextAttach(null);
                    }}
                  />
                )}
              </div>
            )}
            <textarea
              value={displayQ}
              onChange={(e) => {
                if (voice.listening) return;
                absorbLongInput(e.target.value);
              }}
              readOnly={voice.listening}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(q); }
              }}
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
              <div className="flex items-center gap-1">
                <button type="button" onClick={handleAttachClick} className="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground">
                  <Paperclip className="h-3.5 w-3.5" /> Attach
                </button>
                <button type="button" onClick={() => navigate({ to: "/knowledge" })} className="hidden items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground sm:flex">
                  <BookOpen className="h-3.5 w-3.5" /> Knowledge
                </button>
                <div className="relative">
                  <button
                    type="button"
                    onClick={() => setModeOpen((o) => !o)}
                    className="flex items-center gap-1.5 rounded-md border border-border bg-background px-2.5 py-1.5 text-xs text-foreground hover:border-gold/50"
                  >
                    <Sparkles className="h-3.5 w-3.5 text-gold" />
                    <span>{mode}</span>
                    <ChevronDown className="h-3 w-3 opacity-60" />
                  </button>
                  {modeOpen && (
                    <div className="absolute bottom-full left-0 z-30 mb-2 w-72 overflow-hidden rounded-lg border border-border bg-card shadow-elegant">
                      {AI_MODES.map((m) => (
                        <button
                          key={m.id}
                          type="button"
                          onClick={() => { setMode(m.id); setModeOpen(false); }}
                          className={cn(
                            "flex w-full flex-col items-start gap-0.5 px-3.5 py-2.5 text-left hover:bg-accent/60",
                            m.id === mode && "bg-accent/50",
                          )}
                        >
                          <span className="text-[13px] font-medium">{m.id}</span>
                          <span className="text-[11px] text-muted-foreground">{m.hint}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => setDeep((d) => !d)}
                  className={cn(
                    "flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs transition",
                    deep
                      ? "border-gold/60 bg-gold/10 text-foreground"
                      : "border-transparent text-muted-foreground hover:bg-accent hover:text-accent-foreground",
                  )}
                  aria-pressed={deep}
                >
                  <Sparkles className={cn("h-3.5 w-3.5", deep ? "text-gold" : "")} /> Deep Research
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
                <button
                  type="submit"
                  className="grid h-8 w-8 place-items-center rounded-md bg-primary text-primary-foreground transition hover:opacity-90 disabled:opacity-40"
                  disabled={(!q.trim() && !pendingText) || voice.listening}
                  aria-label="Search"
                >
                  <ArrowUp className="h-4 w-4" />
                </button>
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
                  type="button"
                  onClick={() => { setMode(s.mode); submit(s.text, s.mode); }}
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

        <p className="mt-8 text-center text-[11px] text-muted-foreground">
          3 free queries remaining · Press <ShortcutHint className="rounded border border-border bg-card px-1 py-px font-mono text-[10px]" /> for commands
        </p>
      </div>

      <footer className="border-t border-border px-8 py-5 text-[11px] text-muted-foreground">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span>© Nyaya AI · AI Legal Intelligence Platform</span>
          <span className="flex items-center gap-4">
            <span>SOC 2 · ISO 27001</span>
            <span>DPDP-ready</span>
            <span>SSO / SAML</span>
          </span>
        </div>
      </footer>
    </div>
  );
}
