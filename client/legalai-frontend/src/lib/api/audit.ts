import { apiFetch } from "./client";

export const AUDIT_ACTIONS = [
  "DOCUMENT_UPLOAD",
  "DOCUMENT_DELETE",
  "POLICY_UPLOAD",
  "POLICY_DELETE",
  "FOLDER_CREATE",
  "FOLDER_DELETE",
  "SOURCE_CONNECT",
  "SOURCE_DISCONNECT",
  "SOURCE_DELETE",
  "SOURCE_SYNC",
  "CHAT_QUERY",
  "USER_LOGIN",
  "USER_LOGOUT",
] as const;

export type AuditActionType = (typeof AUDIT_ACTIONS)[number];

export interface AuditLogEntry {
  id: string;
  tenantId?: string;
  userId?: number;
  userEmail?: string;
  userDisplayName?: string;
  action: string;
  resourceType?: string;
  resourceId?: string;
  resourceName?: string;
  detail?: string;
  createdAt: string;
}

export interface AuditPage {
  content: AuditLogEntry[];
  totalElements: number;
  totalPages: number;
  number: number;
  size: number;
}

export function getAuditLogs(params?: {
  page?: number;
  size?: number;
  action?: string;
  from?: string;
  to?: string;
}): Promise<AuditPage> {
  const p = new URLSearchParams();
  if (params?.page !== undefined) p.set("page", String(params.page));
  if (params?.size !== undefined) p.set("size", String(params.size));
  if (params?.action) p.set("action", params.action);
  if (params?.from) p.set("from", params.from);
  if (params?.to) p.set("to", params.to);
  return apiFetch(`/audit/logs?${p}`);
}
