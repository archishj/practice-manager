// Session notes API (Phase 4). Content is only present on responses for
// the author (or a break-glass view) — the server decides, not the client.

import { api } from "./client";

export type NoteStatus = "DRAFT" | "SIGNED";
export type NoteTemplate = "SOAP" | "FREEFORM";

export interface NoteAddendum {
  id: number;
  author_name: string;
  content: string;
  created_at: string;
}

export interface SessionNote {
  id: number;
  appointment_id: number;
  client_id: number;
  author_name: string;
  status: NoteStatus;
  template: NoteTemplate;
  version: number;
  signed_at: string | null;
  signed_by_name: string | null;
  addendum_count: number;
  created_at: string;
  updated_at: string;
  // Present only when the server authorized a content read
  content?: string;
  addenda?: NoteAddendum[];
}

export const fetchNote = (appointmentId: number) =>
  api.get<SessionNote>(`/api/appointments/${appointmentId}/note/`);

export const createNote = (
  appointmentId: number,
  payload: { template: NoteTemplate; content: string },
) => api.post<SessionNote>(`/api/appointments/${appointmentId}/note/`, payload);

export const updateNote = (
  noteId: number,
  payload: { version: number; content: string; template?: NoteTemplate },
) => api.patch<SessionNote>(`/api/notes/${noteId}/`, payload);

export const signNote = (noteId: number) =>
  api.post<SessionNote>(`/api/notes/${noteId}/sign/`, {});

export const addAddendum = (noteId: number, content: string) =>
  api.post<SessionNote>(`/api/notes/${noteId}/addenda/`, { content });
