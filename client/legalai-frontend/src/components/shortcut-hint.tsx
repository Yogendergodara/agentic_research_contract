import { useEffect, useState } from "react";

/**
 * Renders the command-palette keyboard shortcut with the modifier key that
 * matches the user's OS: "Ctrl K" on Windows/Linux (where Ctrl+K opens the
 * palette) and "⌘K" on macOS.
 *
 * Defaults to "Ctrl" during SSR and first paint — most users are on Windows —
 * and upgrades to "⌘" after mount only when a Mac is detected, so the label is
 * always accurate without causing a hydration mismatch.
 */
export function ShortcutHint({
  letter = "K",
  className,
}: {
  letter?: string;
  className?: string;
}) {
  const [isMac, setIsMac] = useState(false);

  useEffect(() => {
    const platform =
      (navigator as { userAgentData?: { platform?: string } }).userAgentData?.platform ||
      navigator.platform ||
      navigator.userAgent ||
      "";
    setIsMac(/mac|iphone|ipad|ipod/i.test(platform));
  }, []);

  return <kbd className={className}>{isMac ? `⌘${letter}` : `Ctrl ${letter}`}</kbd>;
}
