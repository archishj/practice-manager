import { api } from "./client";
import type { Client } from "./clients";

export interface Resource {
  id: number;
  type: "ROOM" | "EQUIPMENT" | "MATERIAL";
  name: string;
  capacity: number;
  requires_booking: boolean;
}

export const listResources = (type?: string) =>
  api.get<Resource[]>(`/api/resources/${type ? `?type=${type}` : ""}`);

export interface AppointmentEvent {
  id: number;
  client_id: number;
  client_name: string;
  practitioner_id: number;
  practitioner_name: string;
  mode: "ONLINE" | "OFFLINE";
  meeting_url: string;
  start_at: string;
  end_at: string;
  duration_min: number;
  status: "SCHEDULED" | "CONFIRMED" | "COMPLETED" | "CANCELED" | "NO_SHOW";
  cancel_reason: string;
  room: { id: number; name: string } | null;
  room_pending: boolean;
  series_id: number | null;
  logistics_note: string;
  version: number;
}

export interface BookingPayload {
  client_id: number;
  mode: "ONLINE" | "OFFLINE";
  start_at: string;
  duration_min: number;
  meeting_url?: string;
  room_id?: number | null;
  recurrence?: {
    byweekday: number[];
    interval?: number;
    count?: number;
    until?: string;
  };
}

// encodeURIComponent: FullCalendar's ISO strings carry the browser's UTC
// offset (e.g. +05:30) — a raw '+' would decode as a space server-side and
// the view would silently fall back to its default window.
export const listAppointments = (start: string, end: string) =>
  api.get<AppointmentEvent[]>(
    `/api/appointments/?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`,
  );

export const createAppointment = (payload: BookingPayload) =>
  api.post<AppointmentEvent>("/api/appointments/", payload);

export const updateAppointment = (
  id: number,
  payload: Partial<{ start_at: string; duration_min: number; mode: "ONLINE" | "OFFLINE"; meeting_url: string }>,
) => api.patch<AppointmentEvent>(`/api/appointments/${id}/`, payload);

export const confirmAppointment = (id: number) =>
  api.post<AppointmentEvent>(`/api/appointments/${id}/confirm/`, {});
export const completeAppointment = (id: number) =>
  api.post<AppointmentEvent>(`/api/appointments/${id}/complete/`, {});
export const noShowAppointment = (id: number) =>
  api.post<AppointmentEvent>(`/api/appointments/${id}/no-show/`, {});
export const cancelAppointment = (id: number, reason: string) =>
  api.post<AppointmentEvent>(`/api/appointments/${id}/cancel/`, { reason });
export const reopenAppointment = (id: number) =>
  api.post<AppointmentEvent & { room_note?: string | null }>(
    `/api/appointments/${id}/reopen/`,
    {},
  );
export const assignRoom = (id: number, roomId: number | null) =>
  api.post<AppointmentEvent>(`/api/appointments/${id}/room/`, { room_id: roomId });
export const forkSeries = (id: number) =>
  api.post<AppointmentEvent>(`/api/appointments/${id}/series/fork/`, {});

export const roomNeeded = () =>
  api.get<AppointmentEvent[]>("/api/appointments/room-needed/");

export type { Client };
