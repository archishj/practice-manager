// Practice library API (user-requested, post-Phase-6): topic folders holding
// uploaded PDFs (private storage, streamed inline) and video/web links.
// Practitioner/owner territory — front desk gets 403 by policy.

import { api } from "./client";

export type ResourceKind = "PDF" | "LINK";

export interface LibraryFolder {
  id: number;
  name: string;
  item_count: number;
  created_at: string;
}

export interface LibraryItem {
  id: number;
  folder_id: number;
  folder_name: string;
  kind: ResourceKind;
  title: string;
  description: string;
  url: string;
  original_filename: string;
  content_type: string;
  size: number;
  created_at: string;
}

export const listFolders = () => api.get<LibraryFolder[]>("/api/library/folders/");

export const createFolder = (name: string) =>
  api.post<LibraryFolder>("/api/library/folders/", { name });

export const renameFolder = (id: number, name: string) =>
  api.patch<LibraryFolder>(`/api/library/folders/${id}/`, { name });

export const deleteFolder = (id: number) =>
  api.delete(`/api/library/folders/${id}/`);

export const listItems = (folderId?: number) =>
  api.get<LibraryItem[]>(`/api/library/items/${folderId ? `?folder_id=${folderId}` : ""}`);

export const createLinkItem = (payload: {
  folder_id: number;
  title: string;
  url: string;
  description?: string;
}) => api.post<LibraryItem>("/api/library/items/", payload);

export const uploadPdfItem = (
  folderId: number,
  title: string,
  file: File,
  description = "",
) => {
  const form = new FormData();
  form.append("folder_id", String(folderId));
  form.append("title", title);
  form.append("description", description);
  form.append("file", file);
  return api.postForm<LibraryItem>("/api/library/items/upload/", form);
};

export const updateItem = (
  id: number,
  payload: Partial<{ title: string; description: string; folder_id: number }>,
) => api.patch<LibraryItem>(`/api/library/items/${id}/`, payload);

export const deleteItem = (id: number) => api.delete(`/api/library/items/${id}/`);

// Same-origin session cookies ride along — opens in the browser's PDF viewer.
export const libraryFileUrl = (id: number) => `/api/library/items/${id}/file/`;
