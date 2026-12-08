import { api } from "./client";

export interface ClientUpiId {
  id?: number;
  value: string;
  label: string;
}

export interface Client {
  id: number;
  first_name: string;
  last_name: string;
  display_name: string;
  dob: string | null;
  phone: string;
  email: string;
  emergency_contact_name: string;
  emergency_contact_phone: string;
  consent_to_email: boolean;
  consent_to_text: boolean;
  consent_on_file_at: string | null;
  upi_ids: ClientUpiId[];
  default_rate_minor: number | null;
  default_currency: "INR" | "USD";
  default_rate: string | null;
  archived_at: string | null;
  created_at: string;
}

export interface ClientPayload {
  first_name: string;
  last_name?: string;
  dob?: string | null;
  phone?: string;
  email?: string;
  emergency_contact_name?: string;
  emergency_contact_phone?: string;
  consent_to_email?: boolean;
  consent_to_text?: boolean;
  consent_on_file_at?: string | null;
  upi_ids?: { value: string; label?: string }[];
  default_currency?: "INR" | "USD";
  default_rate?: string | null;
}

export interface ClientDocument {
  id: number;
  kind: "INTAKE" | "CONSENT" | "OTHER";
  original_filename: string;
  content_type: string;
  size: number;
  uploaded_at: string;
}

export const listClients = (q: string, archived: "" | "only" | "include") =>
  api.get<Client[]>(`/api/clients/?q=${encodeURIComponent(q)}&archived=${archived}`);

export const fetchClient = (id: string) => api.get<Client>(`/api/clients/${id}/`);
export const createClient = (payload: ClientPayload) => api.post<Client>("/api/clients/", payload);
export const updateClient = (id: string, payload: ClientPayload) =>
  api.patch<Client>(`/api/clients/${id}/`, payload);
export const archiveClient = (id: string) => api.post<Client>(`/api/clients/${id}/archive/`, {});
export const unarchiveClient = (id: string) =>
  api.post<Client>(`/api/clients/${id}/unarchive/`, {});
export const fetchDocuments = (id: string) =>
  api.get<ClientDocument[]>(`/api/clients/${id}/documents/`);
export const uploadDocument = (id: string, file: File, kind: string) => {
  const form = new FormData();
  form.append("file", file);
  form.append("kind", kind);
  return api.postForm<ClientDocument>(`/api/clients/${id}/documents/`, form);
};
export const documentDownloadUrl = (clientId: string | number, docId: number) =>
  `/api/clients/${clientId}/documents/${docId}/download/`;
