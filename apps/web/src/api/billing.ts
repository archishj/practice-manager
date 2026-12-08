// Billing API (Phase 5). Money crosses the wire as integer minor units;
// *_display strings carry the server's Indian-grouped rendering.
// The billing role is the intended audience (practitioners/front desk get 403).

import { api } from "./client";
import type { AppointmentEvent } from "./scheduling";

export type InvoiceStatus = "DRAFT" | "ISSUED" | "PARTIAL" | "PAID" | "VOID";
export type LineKind = "SESSION" | "PACKAGE" | "CUSTOM";
export type Currency = "INR" | "USD";

export interface InvoiceLine {
  id: number;
  kind: LineKind;
  appointment_id: number | null;
  package_purchase_id: number | null;
  description: string;
  service_date: string | null;
  quantity: number;
  unit_price_minor: number;
  total_minor: number;
  total_display: string;
  active: boolean;
}

export interface Invoice {
  id: number;
  number: string;
  client_id: number;
  client_name: string;
  status: InvoiceStatus;
  currency: Currency;
  total_minor: number;
  total_display: string;
  issue_date: string | null;
  due_date: string | null;
  has_canceled_sessions: boolean;
  created_at: string;
  updated_at: string;
  // detail payload only
  subtotal_minor?: number;
  subtotal_display?: string;
  voided_at?: string | null;
  void_reason?: string;
  line_items?: InvoiceLine[];
}

export interface PackagePurchase {
  id: number;
  client_id: number;
  client_name: string;
  name: string;
  sessions_total: number;
  sessions_used: number;
  sessions_remaining: number;
  unit_price_minor: number;
  total_minor: number;
  currency: Currency;
  invoice_id: number | null;
  created_at: string;
}

export interface LineSpec {
  kind: LineKind;
  appointment_id?: number;
  description?: string;
  quantity?: number;
  unit_price_minor?: number;
  sessions_total?: number;
}

export const listInvoices = () => api.get<Invoice[]>("/api/billing/invoices/");

export const fetchInvoice = (id: number) => api.get<Invoice>(`/api/billing/invoices/${id}/`);

export const createInvoice = (payload: { client_id: number; currency?: Currency; items: LineSpec[] }) =>
  api.post<Invoice>("/api/billing/invoices/", payload);

export const updateInvoice = (id: number, payload: { items: LineSpec[] }) =>
  api.patch<Invoice>(`/api/billing/invoices/${id}/`, payload);

export const issueInvoice = (id: number) =>
  api.post<Invoice>(`/api/billing/invoices/${id}/issue/`, {});

export const voidInvoice = (id: number, reason: string) =>
  api.post<Invoice>(`/api/billing/invoices/${id}/void/`, { reason });

export const listUnbilled = (clientId?: number) =>
  api.get<AppointmentEvent[]>(`/api/billing/unbilled/${clientId ? `?client_id=${clientId}` : ""}`);

export const listPackages = () => api.get<PackagePurchase[]>("/api/billing/packages/");

// Same-origin session cookies ride along, exactly like document downloads.
export const invoicePdfUrl = (id: number) => `/api/billing/invoices/${id}/pdf/`;
