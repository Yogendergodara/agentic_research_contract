import { getApiUrl } from "./api/client";

/**
 * Report a client-side error: always to the console, and best-effort to the
 * backend (/client-errors) so crashes are visible in server logs rather than
 * dying silently in the user's browser. Reporting must never throw.
 */
export function reportError(error: unknown, context: Record<string, unknown> = {}) {
  if (typeof window === "undefined") return;
  console.error("[LexisAI]", error, context);
  try {
    const err = error instanceof Error ? error : new Error(String(error));
    const payload = JSON.stringify({
      message: (err.message || "unknown error").slice(0, 2000),
      stack: (err.stack ?? "").slice(0, 4000),
      url: window.location.href.slice(0, 500),
      context: JSON.stringify(context).slice(0, 1000),
    });
    void fetch(`${getApiUrl()}/client-errors`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: payload,
      // keepalive lets the report survive page unloads/navigation after a crash
      keepalive: true,
    }).catch(() => {});
  } catch {
    // Never let error reporting cause another error.
  }
}
