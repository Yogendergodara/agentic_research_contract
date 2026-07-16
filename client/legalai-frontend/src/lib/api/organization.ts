import { apiFetch, apiUpload } from "./client";

export interface Member {
  id: number;
  firstname: string;
  lastname: string;
  email: string;
  license: string;
  isYou: boolean;
}

export function listMembers(): Promise<Member[]> {
  return apiFetch("/organization/members");
}

export function addMember(email: string): Promise<Member> {
  return apiFetch("/organization/members", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export function removeMember(userId: number): Promise<void> {
  return apiFetch(`/organization/members/${userId}`, { method: "DELETE" });
}

export function uploadLogo(file: File): Promise<void> {
  const form = new FormData();
  form.append("file", file);
  return apiUpload("/organization/logo", form);
}

export function removeLogo(): Promise<void> {
  return apiFetch("/organization/logo", { method: "DELETE" });
}
