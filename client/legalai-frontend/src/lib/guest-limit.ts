import { useState } from "react";

const STORAGE_KEY = "guest_query_count";
export const GUEST_QUERY_LIMIT = 5;

function readStoredCount(): number {
  if (typeof localStorage === "undefined") return 0;
  const parsed = parseInt(localStorage.getItem(STORAGE_KEY) ?? "0", 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
}

/** Clear the guest counter (e.g. after successful login). */
export function resetGuestQueryCount() {
  if (typeof localStorage === "undefined") return;
  localStorage.removeItem(STORAGE_KEY);
}

export function useGuestLimit() {
  const [count, setCount] = useState<number>(() => readStoredCount());

  function increment() {
    // Read from storage so rapid submits cannot under-count via a stale closure.
    const next = readStoredCount() + 1;
    localStorage.setItem(STORAGE_KEY, String(next));
    setCount(next);
    return next;
  }

  function reset() {
    resetGuestQueryCount();
    setCount(0);
  }

  /** Sync local counter to the cap (e.g. when the backend reports GUEST_LIMIT_REACHED). */
  function markReached() {
    localStorage.setItem(STORAGE_KEY, String(GUEST_QUERY_LIMIT));
    setCount(GUEST_QUERY_LIMIT);
  }

  return {
    count,
    remaining: Math.max(0, GUEST_QUERY_LIMIT - count),
    limitReached: count >= GUEST_QUERY_LIMIT,
    increment,
    reset,
    markReached,
  };
}
