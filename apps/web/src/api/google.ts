import { api } from "./client";

export interface GoogleStatus {
  configured: boolean;
  connected: boolean;
  email: string | null;
  calendar_id: string | null;
  use_initials: boolean;
  last_synced_at: string | null;
  calendar_url: string | null;
}

export interface BusyInterval {
  start: string;
  end: string;
}

export const getGoogleStatus = () => api.get<GoogleStatus>("/api/google/status/");
export const connectGoogle = () =>
  api.post<{ auth_url: string }>("/api/google/connect/", {});
export const disconnectGoogle = () => api.post<void>("/api/google/disconnect/", {});
export const saveGoogleSettings = (payload: { use_initials?: boolean; calendar_id?: string }) =>
  api.post<{ use_initials: boolean; calendar_id: string }>("/api/google/settings/", payload);
export const fetchBusy = (start: string, end: string) =>
  api.get<BusyInterval[]>(`/api/google/busy/?start=${start}&end=${end}`);
