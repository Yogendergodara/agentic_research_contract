import { apiFetch, apiUpload } from "./client";

export interface DocMetadataFields {
  parties?: string;
  effectiveDate?: string;
  governingLaw?: string;
  term?: string;
  liabilityCap?: string;
  jurisdiction?: string;
}

export interface DocumentMeta {
  id: string;
  name: string;
  status: "PROCESSING" | "READY" | "ERROR";
  size: number;
  uploadedAt: string;
  pages?: number;
  type?: string;
  metadata?: DocMetadataFields;
}

export async function uploadDocument(file: File): Promise<{ id: string }> {
  const form = new FormData();
  form.append("file", file);
  // Backend returns { documentId, ... } (DocumentUploadResponse) — normalize to { id }.
  const raw = await apiUpload<{ id?: string; documentId?: string }>("/documents/upload", form);
  const id = raw.id ?? raw.documentId;
  if (!id) throw new Error("Upload succeeded but the server returned no document id.");
  return { id };
}

type DocStatus = DocumentMeta["status"];

function normalizeStatus(raw: string | undefined): DocStatus {
  const s = (raw ?? "").toUpperCase();
  if (s === "READY" || s === "PROCESSING" || s === "ERROR" || s === "UPLOADING") {
    return s === "UPLOADING" ? "PROCESSING" : s;
  }
  return "PROCESSING";
}

export async function getDocumentStatus(id: string): Promise<{ status: DocStatus }> {
  const raw = await apiFetch<{ status?: string }>(`/documents/${id}/status`);
  return { status: normalizeStatus(raw.status) };
}

export async function getDocumentMetadata(id: string): Promise<DocumentMeta> {
  const raw = await apiFetch<DocumentMeta & { status?: string }>(`/documents/${id}/metadata`);
  return { ...raw, status: normalizeStatus(raw.status) };
}

export async function deleteDocument(id: string): Promise<void> {
  return apiFetch(`/documents/${id}`, { method: "DELETE" });
}

export async function compareDocuments(ids: string[]): Promise<{ comparison: string }> {
  return apiFetch("/documents/compare", {
    method: "POST",
    body: JSON.stringify({ ids }),
  });
}
