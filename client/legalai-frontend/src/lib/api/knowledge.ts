import { apiFetch, apiUpload, getApiUrl } from "./client";

export type ConnectorType = "CONFLUENCE" | "SHAREPOINT" | "GOOGLE_DRIVE" | "ONEDRIVE" | "DMS";
export type SourceStatus = "ACTIVE" | "DISCONNECTED" | "ERROR" | "PENDING";
export type SyncJobStatus =
  | "QUEUED"
  | "RUNNING"
  | "RETRYING"
  | "PARTIALLY_COMPLETED"
  | "COMPLETED"
  | "FAILED";
export type IndexStatus = "PENDING" | "INDEXED" | "SKIPPED" | "DEINDEXED" | "ERROR";
export type IndexPriority = "HIGH" | "MEDIUM" | "LOW";

export interface ConnectorSource {
  id: string;
  type: ConnectorType;
  name: string;
  status: SourceStatus;
  authorityScore: number;
  lastSyncedAt?: string;
  nextSyncAt?: string;
  docsIndexed: number;
  docsPending: number;
  docsSkipped: number;
  docsError: number;
  scopeConfigJson?: string;
  syncIntervalMinutes?: number;
}

export interface InitiateConnectRequest {
  type: ConnectorType;
  name: string;
  baseUrl?: string;
  scopeConfigJson?: string;
  maxFileSizeMb?: number;
}

export interface InitiateConnectResponse {
  oauthUrl?: string;
  registrationId: string;
  status: string;
}

export interface SyncJob {
  id: string;
  status: SyncJobStatus;
  retryCount: number;
  startedAt?: string;
  finishedAt?: string;
  documentsDiscovered: number;
  documentsIndexed: number;
  documentsSkipped: number;
  documentsDuplicate: number;
  documentsDeindexed: number;
  errorMessage?: string;
}

export interface SyncedDocument {
  id: string;
  externalId: string;
  title: string;
  url: string;
  contentType: string;
  indexStatus: IndexStatus;
  priority: IndexPriority;
  lastModifiedExternal?: string;
  lastIndexedAt?: string;
  skipReason?: string;
}

export function listSources(): Promise<ConnectorSource[]> {
  return apiFetch("/knowledge/sources");
}

export function initiateConnect(req: InitiateConnectRequest): Promise<InitiateConnectResponse> {
  return apiFetch("/knowledge/sources/connect", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export function disconnectSource(id: string): Promise<void> {
  return apiFetch(`/knowledge/sources/${id}/disconnect`, { method: "POST" });
}

export function reconnectSource(id: string): Promise<void> {
  return apiFetch(`/knowledge/sources/${id}/reconnect`, { method: "POST" });
}

export function deleteSource(id: string): Promise<void> {
  return apiFetch(`/knowledge/sources/${id}`, { method: "DELETE" });
}

export function getSourceStatus(id: string): Promise<ConnectorSource> {
  return apiFetch(`/knowledge/sources/${id}/status`);
}

export function triggerSync(id: string): Promise<{ jobId?: string; status?: string }> {
  return apiFetch(`/knowledge/sources/${id}/sync`, { method: "POST" });
}

export function listSyncJobs(id: string): Promise<SyncJob[]> {
  return apiFetch(`/knowledge/sources/${id}/jobs`);
}

export function listDocuments(
  id: string,
  page = 0,
  status?: IndexStatus,
  priority?: IndexPriority,
): Promise<SyncedDocument[]> {
  const params = new URLSearchParams({ page: String(page) });
  if (status) params.set("status", status);
  if (priority) params.set("priority", priority);
  return apiFetch(`/knowledge/sources/${id}/documents?${params}`);
}

export interface ConfluenceSpace {
  id: string;
  key: string;
  name: string;
}

export function listSpaces(sourceId: string): Promise<ConfluenceSpace[]> {
  return apiFetch(`/knowledge/sources/${sourceId}/spaces`);
}

export function updateSourceConfig(
  sourceId: string,
  config: { spaceKeys?: string[] },
): Promise<void> {
  return apiFetch(`/knowledge/sources/${sourceId}/config`, {
    method: "PATCH",
    body: JSON.stringify(config),
  });
}

export function updateSyncSchedule(sourceId: string, syncIntervalMinutes: number): Promise<void> {
  return apiFetch(`/knowledge/sources/${sourceId}/schedule`, {
    method: "PATCH",
    body: JSON.stringify({ syncIntervalMinutes }),
  });
}

export function updatePriority(
  sourceId: string,
  docId: string,
  priority: IndexPriority,
): Promise<void> {
  return apiFetch(`/knowledge/sources/${sourceId}/documents/${docId}/priority`, {
    method: "PATCH",
    body: JSON.stringify({ priority }),
  });
}

// ── Policy Library ────────────────────────────────────────────────────────────

export interface PolicyFolder {
  id: string;
  name: string;
  documentCount: number;
  createdAt: string;
}

export interface PolicyDocument {
  id: string;
  folderId: string;
  folderName: string;
  filename: string;
  contentType: string;
  sizeBytes: number;
  indexStatus: IndexStatus;
  skipReason?: string;
  lastIndexedAt?: string;
  createdAt: string;
}

export function listFolders(): Promise<PolicyFolder[]> {
  return apiFetch("/knowledge/policies/folders");
}

export function createFolder(name: string): Promise<PolicyFolder> {
  return apiFetch("/knowledge/policies/folders", {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export function deleteFolder(folderId: string): Promise<void> {
  return apiFetch(`/knowledge/policies/folders/${folderId}`, { method: "DELETE" });
}

export function listPolicyDocuments(folderId: string): Promise<PolicyDocument[]> {
  return apiFetch(`/knowledge/policies/folders/${folderId}/documents`);
}

export function uploadPolicyDocument(folderId: string, file: File): Promise<PolicyDocument> {
  const form = new FormData();
  form.append("file", file);
  return apiUpload(`/knowledge/policies/folders/${folderId}/documents`, form);
}

export function deletePolicyDocument(docId: string): Promise<void> {
  return apiFetch(`/knowledge/policies/documents/${docId}`, { method: "DELETE" });
}

export function policyDocumentUrl(docId: string, mode: "view" | "download"): string {
  return `${getApiUrl()}/knowledge/policies/documents/${docId}/${mode}`;
}
