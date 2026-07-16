// Browser-side calls: relative by default so requests go back to whatever
// host:port the page was loaded from — a reverse proxy (see infra/nginx)
// forwards /api/v1 to the java-backend container. Never hardcode a host here;
// deployments with a different origin override via VITE_API_URL at build time.
const API_URL = (import.meta.env.VITE_API_URL as string | undefined) ?? "/api/v1";

export function getApiUrl() {
  return API_URL;
}

export class ApiError extends Error {
  constructor(message: string, public readonly status: number) {
    super(message);
    this.name = "ApiError";
  }
}

export async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  };

  const res = await fetch(`${API_URL}${path}`, {
    ...options,
    headers,
    credentials: "include",
  });

  if (!res.ok) {
    const body = await res.text().catch(() => "");
    let message = `HTTP ${res.status}`;
    if (body) {
      try {
        const json = JSON.parse(body) as Record<string, unknown>;
        message = (json.message ?? json.error ?? body) as string;
      } catch {
        message = body;
      }
    }
    throw new ApiError(message, res.status);
  }

  const ct = res.headers.get("content-type") ?? "";
  if (ct.includes("application/json")) return res.json() as Promise<T>;
  return res.text() as unknown as Promise<T>;
}

/** Upload a file (multipart/form-data). Browser sets Content-Type + boundary automatically. */
export async function apiUpload<T>(path: string, formData: FormData): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST",
    body: formData,
    credentials: "include",
  });

  if (!res.ok) {
    const body = await res.text().catch(() => "");
    let message = `HTTP ${res.status}`;
    if (body) {
      try {
        const json = JSON.parse(body) as Record<string, unknown>;
        message = (json.message ?? json.error ?? body) as string;
      } catch {
        message = body;
      }
    }
    throw new ApiError(message, res.status);
  }

  const ct = res.headers.get("content-type") ?? "";
  if (ct.includes("application/json")) return res.json() as Promise<T>;
  return res.text() as unknown as Promise<T>;
}
