import { useCallback, useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import type { AgentProgressEvent } from "@/lib/api/chat";

const SUB_ICONS: Record<string, string> = {
  search: "🔍",
  page: "📄",
  think: "💭",
  verify: "✅",
  write: "✍️",
};

type SubStep = {
  icon: string;
  text: string;
  url?: string;
  ts: number;
};

type StepGroup = {
  id: string;
  title: string;
  icon: string;
  summary: string | null;
  status: "running" | "done";
  expanded: boolean;
  startMs: number;
  endMs: number | null;
  subSteps: SubStep[];
};

function ElapsedTime({ startMs, endMs }: { startMs: number; endMs: number | null }) {
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    if (endMs) {
      setElapsed(Math.max(0, Math.round((endMs - startMs) / 1000)));
      return;
    }
    const id = setInterval(() => {
      setElapsed(Math.max(0, Math.round((Date.now() - startMs) / 1000)));
    }, 1000);
    return () => clearInterval(id);
  }, [startMs, endMs]);

  return <span>{elapsed}s</span>;
}

function PulsingDot() {
  return (
    <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-muted-foreground" />
  );
}

function StepGroupRow({
  group,
  onToggle,
}: {
  group: StepGroup;
  onToggle: () => void;
}) {
  const isRunning = group.status === "running";
  const hasSubSteps = group.subSteps.length > 0;

  const rowContent = (
    <>
      <span className="flex h-4 w-4 shrink-0 items-center justify-center">
        {isRunning ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />
        ) : (
          <Check className="h-3.5 w-3.5 text-emerald-500" />
        )}
      </span>
      <span className="min-w-0 flex-1 truncate font-medium text-foreground">
        {isRunning ? group.title : group.summary || group.title}
      </span>
      <span className="shrink-0 text-[11px] text-muted-foreground">
        · <ElapsedTime startMs={group.startMs} endMs={group.endMs} />
      </span>
      {hasSubSteps && (
        <ChevronDown
          className={cn(
            "h-3.5 w-3.5 shrink-0 text-muted-foreground/70 transition-transform",
            group.expanded && "rotate-180",
          )}
        />
      )}
    </>
  );

  return (
    <div
      className={cn(
        "overflow-hidden rounded-lg border transition-colors",
        isRunning ? "border-blue-500/30 bg-blue-500/5" : "border-border/70 bg-card/40",
      )}
    >
      {hasSubSteps ? (
        <button
          type="button"
          onClick={onToggle}
          className="flex w-full cursor-pointer items-center gap-2 px-3 py-2.5 text-left text-[13px] hover:bg-accent/20"
        >
          {rowContent}
        </button>
      ) : (
        <div className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px]">
          {rowContent}
        </div>
      )}

      {group.expanded && hasSubSteps && (
        <div className="space-y-1.5 border-t border-border/50 px-3 py-2 pl-9">
          {group.subSteps.map((sub, i) => {
            const isActive = isRunning && i === group.subSteps.length - 1;
            return (
              <div
                key={`${sub.ts}-${i}`}
                className={cn(
                  "flex items-start gap-2 text-[12px] leading-snug",
                  isActive ? "text-foreground" : "text-muted-foreground",
                )}
              >
                <span className="mt-0.5 w-4 shrink-0 text-center">
                  {isActive ? <PulsingDot /> : (SUB_ICONS[sub.icon] || "·")}
                </span>
                <span className="min-w-0 truncate">
                  {sub.url ? (
                    <a
                      href={sub.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-blue-500 hover:underline"
                    >
                      {sub.text}
                    </a>
                  ) : (
                    sub.text
                  )}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function AgentProgress({
  events,
  isActive = false,
}: {
  events: AgentProgressEvent[];
  isActive?: boolean;
}) {
  const [groups, setGroups] = useState<Record<string, StepGroup>>({});
  const [order, setOrder] = useState<string[]>([]);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const processedRef = useRef(0);
  const rafRef = useRef<number | null>(null);

  const handleEvent = useCallback((evt: AgentProgressEvent) => {
    if (evt.event === "group_start" && evt.group_id && evt.group_title) {
      setOrder((prev) => (prev.includes(evt.group_id!) ? prev : [...prev, evt.group_id!]));
      setGroups((prev) => ({
        ...prev,
        [evt.group_id!]: {
          id: evt.group_id!,
          title: evt.group_title!,
          icon: evt.group_icon || "search",
          summary: null,
          status: "running",
          expanded: true,
          startMs: evt.timestamp_ms ?? Date.now(),
          endMs: null,
          subSteps: [],
        },
      }));
      return;
    }

    if (evt.event === "sub_step" && evt.group_id) {
      setGroups((prev) => {
        const group = prev[evt.group_id!];
        if (!group) return prev;
        return {
          ...prev,
          [evt.group_id!]: {
            ...group,
            subSteps: [
              ...group.subSteps,
              {
                icon: evt.sub_icon || "think",
                text: evt.sub_text || "",
                url: evt.sub_url,
                ts: evt.timestamp_ms ?? Date.now(),
              },
            ],
          },
        };
      });
      return;
    }

    if (evt.event === "group_end" && evt.group_id) {
      setGroups((prev) => {
        const group = prev[evt.group_id!];
        if (!group) return prev;
        return {
          ...prev,
          [evt.group_id!]: {
            ...group,
            status: "done",
            summary: evt.group_summary || group.title,
            endMs: evt.timestamp_ms ?? Date.now(),
            expanded: false,
          },
        };
      });
    }
  }, []);

  useEffect(() => {
    if (events.length < processedRef.current) {
      processedRef.current = 0;
      setGroups({});
      setOrder([]);
      setExpanded({});
    }

    if (processedRef.current >= events.length) return;

    // Process in RAF batches — 20 events per frame keeps deep-mode event floods
    // (200+ sub_step events) from requiring 40+ RAF cycles and keeping the main
    // thread occupied across multiple seconds.
    const BATCH = 20;
    const processBatch = () => {
      const end = Math.min(processedRef.current + BATCH, events.length);
      while (processedRef.current < end) {
        handleEvent(events[processedRef.current]);
        processedRef.current += 1;
      }
      if (processedRef.current < events.length) {
        rafRef.current = requestAnimationFrame(processBatch);
      } else {
        rafRef.current = null;
      }
    };

    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    rafRef.current = requestAnimationFrame(processBatch);

    return () => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, [events, events.length, handleEvent]);

  if (order.length === 0) {
    if (!isActive) return null;
    return (
      <div className="mt-3 overflow-hidden rounded-lg border border-blue-500/30 bg-blue-500/5">
        <div className="flex items-center gap-2 px-3 py-2.5 text-[13px]">
          <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />
          <span className="font-medium text-foreground">Preparing your request…</span>
        </div>
      </div>
    );
  }

  return (
    <div className="mt-3 space-y-1.5">
      {order.map((groupId) => {
        const group = groups[groupId];
        if (!group) return null;
        const userExpanded = expanded[groupId];
        const isExpanded = group.status === "running" ? true : (userExpanded ?? false);
        return (
          <StepGroupRow
            key={groupId}
            group={{ ...group, expanded: isExpanded }}
            onToggle={() =>
              setExpanded((prev) => ({
                ...prev,
                [groupId]: !(userExpanded ?? false),
              }))
            }
          />
        );
      })}
    </div>
  );
}
