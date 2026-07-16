import { cn } from "@/lib/utils";

interface VoiceListeningIndicatorProps {
  className?: string;
}

/** Compact gold “Listening…” status with staggered pulse dots. */
export function VoiceListeningIndicator({ className }: VoiceListeningIndicatorProps) {
  return (
    <p
      className={cn(
        "mt-2 flex items-center justify-center gap-2 text-[11px] text-gold",
        className,
      )}
      role="status"
      aria-live="polite"
    >
      <span className="flex gap-1" aria-hidden="true">
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-gold" />
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-gold [animation-delay:150ms]" />
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-gold [animation-delay:300ms]" />
      </span>
      Listening…
    </p>
  );
}
