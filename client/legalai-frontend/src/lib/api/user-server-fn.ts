import { createServerFn } from "@tanstack/react-start";
import { getRequest } from "@tanstack/react-start/server";
import type { AuthUser } from "./auth";

// This handler runs inside the Node SSR process, not the browser — the FETCH
// TARGET needs an address reachable from WITHIN the docker network, not a
// relative path (there's no "current origin" for a server-side fetch). Read at
// request time (not module scope) from a runtime env var, so it's independent
// of the client bundle's build-time VITE_API_URL and never bakes in a host IP.
function internalApiUrl(): string {
  return process.env.API_INTERNAL_URL ?? "http://java-backend:8080/api/v1";
}

// logoUrl, by contrast, is returned to and rendered by the BROWSER (<img src>),
// so it must use the same public/relative prefix the browser's own fetches use —
// never the internal docker DNS name above.
const PUBLIC_API_URL = (import.meta.env.VITE_API_URL as string | undefined) ?? "/api/v1";

// Fetches the current user from the HTTP-only auth cookie on the server.
// Called in the root route loader so both server and client start with the
// same initial auth state, preventing SSR hydration mismatches.
export const getServerUser = createServerFn({ method: "GET" }).handler(
  async (): Promise<AuthUser | null> => {
    const cookie = getRequest().headers.get("cookie") ?? "";
    try {
      const res = await fetch(`${internalApiUrl()}/auth/me`, { headers: { cookie } });
      if (!res.ok) return null;
      const raw = (await res.json()) as {
        id: string;
        name: string;
        email: string;
        license: string;
        tenantName?: string;
        logoUrl?: string;
      };
      return { id: raw.id, email: raw.email, name: raw.name, license: raw.license ?? "free", tenantName: raw.tenantName, logoUrl: raw.logoUrl ? `${PUBLIC_API_URL}${raw.logoUrl}` : undefined };
    } catch {
      return null;
    }
  },
);
