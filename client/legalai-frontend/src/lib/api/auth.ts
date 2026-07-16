import { apiFetch } from "./client";

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8080/api/v1";

export interface LoginRequest {
  emailId: string;
  password: string;
}

export interface RegisterRequest {
  emailId: string;
  password: string;
  firstname?: string;
  lastname?: string;
  orgName?: string;
}

export interface AuthUser {
  id: string;
  email: string;
  name?: string;
  license?: string;
  tenantName?: string;
  logoUrl?: string;
}

export interface AuthResponse {
  user: AuthUser;
}

// Shape the backend actually returns (flat, no nested user object)
interface RawAuthResponse {
  id: string;
  name: string;
  email: string;
  role: string;
  license: string;
  tenantName?: string;
  logoUrl?: string;
}

function toAuthResponse(raw: RawAuthResponse): AuthResponse {
  return {
    user: {
      id: raw.id,
      email: raw.email,
      name: raw.name,
      license: raw.license ?? "free",
      tenantName: raw.tenantName,
      logoUrl: raw.logoUrl ? `${API_BASE}${raw.logoUrl}` : undefined,
    },
  };
}

export async function login(data: LoginRequest): Promise<AuthResponse> {
  const raw = await apiFetch<RawAuthResponse>("/auth/login", {
    method: "POST",
    body: JSON.stringify(data),
  });
  return toAuthResponse(raw);
}

export async function register(data: RegisterRequest): Promise<AuthResponse> {
  const raw = await apiFetch<RawAuthResponse>("/auth/register", {
    method: "POST",
    body: JSON.stringify(data),
  });
  return toAuthResponse(raw);
}

export async function logout(): Promise<void> {
  await apiFetch("/auth/logout", { method: "POST" }).catch(() => {});
}

export async function getMe(signal?: AbortSignal): Promise<AuthResponse> {
  const raw = await apiFetch<RawAuthResponse>("/auth/me", { signal });
  return toAuthResponse(raw);
}

export interface UpdateProfileRequest {
  firstname?: string;
  lastname?: string;
}

export async function updateMe(data: UpdateProfileRequest): Promise<AuthResponse> {
  const raw = await apiFetch<RawAuthResponse>("/auth/me", {
    method: "PATCH",
    body: JSON.stringify(data),
  });
  return toAuthResponse(raw);
}

export async function deleteMe(): Promise<void> {
  await apiFetch("/auth/me", { method: "DELETE" });
}
