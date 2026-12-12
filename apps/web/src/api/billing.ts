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
  payment_status?: string;
  currency: Currency;
  total_minor: number;
  total_display: string;
  balance_minor?: number;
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

// ---- Phase 6: statements, payments, ledger, analytics --------------------- #

export type MatchStatus = "UNMATCHED" | "SUGGESTED" | "MATCHED" | "IGNORED";
export type PaymentMethodKind = "UPI" | "CARD" | "CASH" | "CHEQUE" | "OTHER";

export interface StatementEntry {
  id: number;
  statement_id: number;
  date: string;
  amount_minor: number;
  amount_display: string;
  currency: Currency;
  raw_narration: string;
  parsed_payer_name: string;
  parsed_upi_id: string;
  upi_reference_no: string;
  match_status: MatchStatus;
  suggested_client_id: number | null;
  suggested_client_name: string | null;
  linked_client_name: string | null;
  linked_payment_id: number | null;
}

export interface BankStatementInfo {
  id: number;
  original_filename: string;
  currency: Currency;
  metadata_lines: string[];
  date_from: string | null;
  date_to: string | null;
  entry_count: number;
  uploaded_by_name: string;
  imported_at: string;
}

export interface ImportSummary {
  already_imported: boolean;
  statement_id: number;
  imported: number;
  duplicates: number;
  auto_matched: number;
  suggested: number;
  unmatched: number;
  outside_band: number;
  reference_conflicts: number;
  skipped_debit: number;
}

export interface RescanSummary {
  checked: number;
  auto_linked: number;
  linked_to: { client: string; count: number }[];
  still_open: number;
  reference_conflicts: number;
}

export interface ImportSettings {
  min_amount: string | null;
  max_amount: string | null;
}

export interface AllocationInfo {
  id: number;
  invoice_id: number;
  invoice_number: string;
  amount_minor: number;
  invoice_balance_minor: number;
}

export interface RefundInfo {
  id: number;
  amount_minor: number;
  reason: string;
  refunded_at: string;
  allocation_id: number | null;
}

export interface PaymentRecord {
  id: number;
  client_id: number;
  client_name: string;
  amount_minor: number;
  amount_display: string;
  currency: Currency;
  method: PaymentMethodKind;
  received_at: string;
  reference_no: string;
  statement_entry_id: number | null;
  allocated_minor: number;
  unallocated_minor: number;
  refunded_minor: number;
  allocations: AllocationInfo[];
  refunds: RefundInfo[];
  created_at: string;
}

export interface LedgerRow {
  id: number;
  entry_date: string;
  type: "CHARGE" | "PAYMENT" | "REFUND" | "CREDIT" | "ADJUSTMENT";
  client_name: string | null;
  invoice_number: string | null;
  amount_minor: number;
  amount_display: string;
  currency: Currency;
  memo: string;
  running_balance_minor: number;
}

export interface ClientMoneySummary {
  balance_minor: number;
  credit_minor: number;
  outstanding_minor: number;
  covered_sessions: number;
  client_currency: Currency;
}

export interface AnalyticsInfo {
  group_by: "week" | "month";
  money_in: { period: string; inr_minor: number; usd_minor: number; count: number }[];
  outstanding: {
    client_id: number;
    client_name: string;
    currency: Currency;
    outstanding_minor: number;
    invoice_count: number;
  }[];
  by_method: { method: PaymentMethodKind; currency: Currency; total_minor: number; count: number }[];
  review_queue: number;
}

export interface ReconciliationInfo {
  currencies: Record<
    string,
    {
      payments_minor: number;
      refunds_minor: number;
      ledger_payment_minor: number;
      ledger_refund_minor: number;
      ties: boolean;
      payment_count?: number;
    }
  >;
  review_queue: number;
}

export const listStatements = () =>
  api.get<BankStatementInfo[]>("/api/billing/statements/");

export const uploadStatement = (file: File) => {
  const form = new FormData();
  form.append("file", file);
  return api.postForm<{ statement: BankStatementInfo; summary: ImportSummary }>(
    "/api/billing/statements/",
    form,
  );
};

export const listReviewEntries = (status?: string) =>
  api.get<StatementEntry[]>(
    `/api/billing/statements/entries/${status ? `?status=${status}` : ""}`,
  );

export const linkEntry = (entryId: number, clientId: number) =>
  api.post<PaymentRecord>(`/api/billing/statements/entries/${entryId}/link/`, {
    client_id: clientId,
  });

export const ignoreEntry = (entryId: number) =>
  api.post<StatementEntry>(`/api/billing/statements/entries/${entryId}/ignore/`, {});

export const listPayments = (clientId?: number) =>
  api.get<PaymentRecord[]>(`/api/billing/payments/${clientId ? `?client_id=${clientId}` : ""}`);

export const recordPayment = (payload: {
  client_id: number;
  amount_minor: number;
  currency: Currency;
  method: PaymentMethodKind;
  received_at: string;
  reference_no?: string;
}) => api.post<PaymentRecord>("/api/billing/payments/", payload);

export const allocatePayment = (
  paymentId: number,
  allocations: { invoice_id: number; amount_minor: number }[],
) =>
  api.post<PaymentRecord>(`/api/billing/payments/${paymentId}/allocate/`, { allocations });

export const refundPayment = (
  paymentId: number,
  payload: { amount_minor: number; reason: string; allocation_id?: number | null },
) => api.post<PaymentRecord>(`/api/billing/payments/${paymentId}/refund/`, payload);

export const fetchLedger = (clientId: number) =>
  api.get<{
    entries: LedgerRow[];
    closing_balances: Record<string, number>;
    summary: ClientMoneySummary;
  }>(`/api/billing/ledger/?client_id=${clientId}`);

export const fetchReconciliation = () =>
  api.get<ReconciliationInfo>("/api/billing/reconciliation/");

export const rescanEntries = () =>
  api.post<RescanSummary>("/api/billing/statements/rescan/", {});

export const fetchImportSettings = () =>
  api.get<ImportSettings>("/api/billing/import-settings/");

export const saveImportSettings = (payload: Partial<ImportSettings>) =>
  api.post<ImportSettings>("/api/billing/import-settings/", payload);

export const fetchAnalytics = (params: { months?: number; group_by?: "week" | "month" } = {}) =>
  api.get<AnalyticsInfo>(
    `/api/billing/analytics/?months=${params.months ?? 12}&group_by=${params.group_by ?? "month"}`,
  );
