import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { ApiError } from "../../api/client";
import type { Client } from "../../api/clients";
import {
  allocatePayment,
  fetchImportSettings,
  ignoreEntry,
  linkEntry,
  listInvoices,
  listPayments,
  listReviewEntries,
  recordPayment,
  refundPayment,
  rescanEntries,
  uploadStatement,
  type ImportSummary,
  type Invoice,
  type PaymentRecord,
  type RescanSummary,
  type StatementEntry,
} from "../../api/billing";
import ClientSearchSelect from "../../components/ClientSearchSelect";
import { formatDate, formatMinor, parseAmountToMinor } from "../../utils/money";

function friendly(err: unknown): string {
  return err instanceof ApiError ? err.message : "Could not reach the server.";
}

/** Phase 6 surface: statement upload, the review queue, and the per-client
 *  payment index with allocate/refund + manual payments. */
export default function PaymentsPanel() {
  const queryClient = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const [importSummary, setImportSummary] = useState<ImportSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [clientFilter, setClientFilter] = useState<Client | null>(null);
  const [linkingEntry, setLinkingEntry] = useState<StatementEntry | null>(null);
  const [allocating, setAllocating] = useState<PaymentRecord | null>(null);
  const [recording, setRecording] = useState(false);
  const [refunding, setRefunding] = useState<PaymentRecord | null>(null);

  const filterId = clientFilter?.id;
  const reviewQuery = useQuery({ queryKey: ["review-entries"], queryFn: () => listReviewEntries() });
  const paymentsQuery = useQuery({
    queryKey: ["payments", filterId],
    queryFn: () => listPayments(filterId),
  });
  const bandQuery = useQuery({
    queryKey: ["import-settings"],
    queryFn: fetchImportSettings,
  });
  const [rescanResult, setRescanResult] = useState<RescanSummary | null>(null);

  function refreshAll() {
    void queryClient.invalidateQueries({ queryKey: ["review-entries"] });
    void queryClient.invalidateQueries({ queryKey: ["payments"] });
    void queryClient.invalidateQueries({ queryKey: ["invoices"] });
    void queryClient.invalidateQueries({ queryKey: ["unbilled-count"] });
    void queryClient.invalidateQueries({ queryKey: ["analytics"] });
    void queryClient.invalidateQueries({ queryKey: ["reconciliation"] });
  }

  const upload = useMutation({
    mutationFn: (file: File) => uploadStatement(file),
    onSuccess: (result) => {
      setImportSummary(result.summary);
      setError(null);
      refreshAll();
    },
    onError: (err) => setError(friendly(err)),
  });

  const link = useMutation({
    mutationFn: ({ entry, clientId }: { entry: StatementEntry; clientId: number }) =>
      linkEntry(entry.id, clientId),
    onSuccess: () => {
      setLinkingEntry(null);
      refreshAll();
    },
    onError: (err) => setError(friendly(err)),
  });

  const ignore = useMutation({
    mutationFn: (entry: StatementEntry) => ignoreEntry(entry.id),
    onSuccess: refreshAll,
    onError: (err) => setError(friendly(err)),
  });

  const rescan = useMutation({
    mutationFn: () => rescanEntries(),
    onSuccess: (summary) => {
      setRescanResult(summary);
      setError(null);
      refreshAll();
    },
    onError: (err) => setError(friendly(err)),
  });

  const entries = reviewQuery.data ?? [];
  const payments = paymentsQuery.data ?? [];
  const reviewCount = entries.length;

  return (
    <>
      {error && <p className="banner-error" onClick={() => setError(null)}>{error}</p>}
      {importSummary && (
        <p
          className={importSummary.already_imported ? "banner-warn" : "banner-ok"}
          onClick={() => setImportSummary(null)}
        >
          {importSummary.already_imported
            ? "This exact file was already imported — nothing duplicated."
            : `Imported ${importSummary.imported} entries · ${importSummary.auto_matched} auto-matched · ` +
              `${importSummary.suggested} suggested · ${importSummary.unmatched} to review` +
              (importSummary.outside_band > 0
                ? ` · ${importSummary.outside_band} outside the amount band (imported as ignored)`
                : "") +
              (importSummary.reference_conflicts > 0
                ? ` · ${importSummary.reference_conflicts} match a recorded payment's reference (left for review)`
                : "") +
              ` · ${importSummary.duplicates} duplicates skipped · ${importSummary.skipped_debit} debits ignored`}
          <span className="muted small"> (click to dismiss)</span>
        </p>
      )}

      {rescanResult && (
        <p className="banner-ok" onClick={() => setRescanResult(null)}>
          {rescanResult.checked === 0
            ? "Rescan: no open entries to check."
            : rescanResult.auto_linked === 0
              ? `Rescan: checked ${rescanResult.checked} open entries — no new UPI-id matches.` +
                (rescanResult.reference_conflicts > 0
                  ? ` ${rescanResult.reference_conflicts} reference ${
                      rescanResult.reference_conflicts === 1 ? "conflict was" : "conflicts were"
                    } skipped (reference already on a recorded payment).`
                  : "")
              : `Rescan: auto-linked ${rescanResult.auto_linked} of ${rescanResult.checked} open entries (` +
                rescanResult.linked_to
                  .map((row) => `${row.client} × ${row.count}`)
                  .join(", ") +
                ")" +
                (rescanResult.reference_conflicts > 0
                  ? ` · ${rescanResult.reference_conflicts} reference conflicts skipped`
                  : "")}
          <span className="muted small"> (click to dismiss)</span>
        </p>
      )}

      <div className="toolbar">
        <input
          ref={fileInput}
          type="file"
          accept=".xls,.xlsx"
          style={{ display: "none" }}
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) upload.mutate(file);
            e.target.value = ""; // allow re-uploading the same file later
          }}
        />
        <button
          className="btn"
          onClick={() => fileInput.current?.click()}
          disabled={upload.isPending}
        >
          {upload.isPending ? "Importing…" : "⬆ Import bank statement"}
        </button>
        <button
          className="btn-soft"
          onClick={() => rescan.mutate()}
          disabled={rescan.isPending}
          title="Re-check open entries against every client's currently registered UPI ids"
        >
          {rescan.isPending ? "Rescanning…" : "↻ Rescan for new UPI ids"}
        </button>
        {bandQuery.data && (bandQuery.data.min_amount || bandQuery.data.max_amount) && (
          <span className="badge badge-muted">
            Amount band: {bandQuery.data.min_amount ?? "any"} – {bandQuery.data.max_amount ?? "any"}{" "}
            (out-of-band imports land as ignored · set in Settings)
          </span>
        )}
        {reviewCount > 0 && (
          <span className="badge badge-info">
            {reviewCount} {reviewCount === 1 ? "entry" : "entries"} awaiting review
          </span>
        )}
        <span className="muted small">
          .xls / .xlsx — column layout is detected, account lines above the table are kept
        </span>
      </div>

      {entries.length > 0 && (
        <div className="card">
          <h2>Review queue</h2>
          <p className="muted small">
            Only exact registered-UPI matches link automatically. Suggestions and
            unknown payers wait here for your decision.
          </p>
          {entries.map((entry) => (
            <div className="review-row" key={entry.id}>
              <div className="review-row-main">
                <b>{formatMinor(entry.amount_minor, entry.currency)}</b>
                <span className="muted small"> · {formatDate(entry.date)}</span>
                <div className="muted small review-narration" title={entry.raw_narration}>
                  {entry.parsed_payer_name || "(no name parsed)"} — {entry.raw_narration}
                </div>
              </div>
              <div className="review-row-actions">
                {entry.match_status === "SUGGESTED" && entry.suggested_client_name && (
                  <span className="pill pill-info">suggests {entry.suggested_client_name}</span>
                )}
                {linkingEntry?.id === entry.id ? (
                  <div className="picker-wrap">
                    <ClientSearchSelect
                      includeArchived={true}
                      onSelect={(c) => c && link.mutate({ entry, clientId: c.id })}
                    />
                  </div>
                ) : (
                  <>
                    <button
                      className="btn-soft"
                      onClick={() => setLinkingEntry(entry)}
                      disabled={link.isPending}
                    >
                      Link to client…
                    </button>
                    <button
                      className="btn-ghost"
                      onClick={() => ignore.mutate(entry)}
                      disabled={ignore.isPending}
                    >
                      Ignore
                    </button>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="toolbar">
        <div className="picker-wrap">
          <ClientSearchSelect
            includeArchived={true}
            onSelect={(c) => setClientFilter(c)}
          />
        </div>
        {clientFilter && (
          <span className="muted small">
            Showing {clientFilter.display_name || clientFilter.first_name}&rsquo;s payments
          </span>
        )}
        <button className="btn-soft" onClick={() => setRecording(true)}>
          + Record payment
        </button>
      </div>

      <div className="card">
        {paymentsQuery.isLoading && <p className="muted">Loading…</p>}
        {paymentsQuery.data !== undefined && payments.length === 0 && (
          <p className="muted">
            {clientFilter
              ? "No payments recorded for this client yet."
              : "No payments yet — import a statement or record one manually."}
          </p>
        )}
        {payments.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Received</th>
                <th>Client</th>
                <th>Amount</th>
                <th>Method</th>
                <th>Allocated</th>
                <th>Refunded</th>
                <th>Reference</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {payments.map((p) => (
                <tr key={p.id}>
                  <td>{formatDate(p.received_at)}</td>
                  <td>{p.client_name}</td>
                  <td>{p.amount_display}</td>
                  <td>
                    <span className="pill pill-muted">{p.method}</span>
                  </td>
                  <td>
                    {formatMinor(p.allocated_minor, p.currency)}
                    {p.unallocated_minor > 0 && (
                      <span className="pill pill-ok" title="Unallocated money is client credit">
                        {formatMinor(p.unallocated_minor, p.currency)} credit
                      </span>
                    )}
                  </td>
                  <td>
                    {p.refunded_minor > 0 ? formatMinor(p.refunded_minor, p.currency) : "—"}
                  </td>
                  <td className="muted small">{p.reference_no || (p.statement_entry_id ? "statement" : "—")}</td>
                  <td>
                    {p.unallocated_minor > 0 && (
                      <button className="btn-ghost" onClick={() => setAllocating(p)}>
                        Allocate…
                      </button>
                    )}
                    <button className="btn-ghost" onClick={() => setRefunding(p)}>
                      Refund…
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {allocating && (
        <AllocateDialog
          payment={allocating}
          onClose={() => setAllocating(null)}
          onSaved={() => {
            setAllocating(null);
            refreshAll();
          }}
        />
      )}
      {refunding && (
        <RefundDialog
          payment={refunding}
          onClose={() => setRefunding(null)}
          onSaved={() => {
            setRefunding(null);
            refreshAll();
          }}
        />
      )}
      {recording && (
        <ManualPaymentDialog
          defaultClient={clientFilter}
          onClose={() => setRecording(false)}
          onSaved={() => {
            setRecording(false);
            refreshAll();
          }}
        />
      )}
    </>
  );
}

// --------------------------------------------------------------------------- //

function AllocateDialog({
  payment,
  onClose,
  onSaved,
}: {
  payment: PaymentRecord;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const invoicesQuery = useQuery({
    queryKey: ["invoices"],
    queryFn: listInvoices,
  });
  const open = (invoicesQuery.data ?? [])
    .filter((inv: Invoice) => inv.client_id === payment.client_id && inv.status === "ISSUED")
    .filter((inv: Invoice) => (inv.balance_minor ?? inv.total_minor) > 0);

  const [amounts, setAmounts] = useState<Record<number, string>>({});

  const allocate = useMutation({
    mutationFn: () => {
      const specs = open
        .map((inv) => {
          const raw = amounts[inv.id] ?? "";
          const minor = parseAmountToMinor(raw);
          return minor && minor > 0 ? { invoice_id: inv.id, amount_minor: minor } : null;
        })
        .filter((s): s is { invoice_id: number; amount_minor: number } => s !== null);
      if (specs.length === 0) {
        throw new Error("Enter at least one allocation amount.");
      }
      return allocatePayment(payment.id, specs);
    },
    onSuccess: onSaved,
    onError: (err) => setError(err instanceof ApiError ? err.message : String(err.message ?? err)),
  });

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2>Allocate {payment.amount_display}</h2>
          <button className="icon-btn" onClick={onClose}>
            ×
          </button>
        </div>
        {error && <p className="banner-error">{error}</p>}
        <p className="muted small">
          Unallocated remainder: {formatMinor(payment.unallocated_minor, payment.currency)} —
          whatever stays unallocated remains client credit.
        </p>
        {open.length === 0 && <p className="muted">No open invoices for this client.</p>}
        {open.map((inv) => (
          <div className="line-edit-row" key={inv.id}>
            <span>
              Invoice #{inv.number}
              <span className="muted small">
                {" "}· balance {formatMinor(inv.balance_minor ?? 0, inv.currency)}
              </span>
            </span>
            <input
              className="price-input"
              placeholder="Amount"
              inputMode="decimal"
              value={amounts[inv.id] ?? ""}
              onChange={(e) => setAmounts((prev) => ({ ...prev, [inv.id]: e.target.value }))}
            />
          </div>
        ))}
        <div className="btn-row">
          <button className="btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn" onClick={() => allocate.mutate()} disabled={allocate.isPending}>
            {allocate.isPending ? "Allocating…" : "Allocate"}
          </button>
        </div>
      </div>
    </div>
  );
}

function RefundDialog({
  payment,
  onClose,
  onSaved,
}: {
  payment: PaymentRecord;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [allocationId, setAllocationId] = useState<number | null>(
    payment.allocations[0]?.id ?? null,
  );
  const [error, setError] = useState<string | null>(null);

  const refund = useMutation({
    mutationFn: () => {
      const minor = parseAmountToMinor(amount);
      if (!minor || minor <= 0) throw new Error("Enter a refund amount.");
      return refundPayment(payment.id, {
        amount_minor: minor,
        reason: reason.trim(),
        allocation_id: allocationId,
      });
    },
    onSuccess: onSaved,
    onError: (err) =>
      setError(err instanceof ApiError ? err.message : String(err.message ?? err)),
  });

  const refundable = payment.amount_minor - payment.refunded_minor;

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2>Refund against {payment.amount_display}</h2>
          <button className="icon-btn" onClick={onClose}>
            ×
          </button>
        </div>
        {error && <p className="banner-error">{error}</p>}
        <p className="muted small">Refundable so far: {formatMinor(refundable, payment.currency)}</p>
        {payment.allocations.length > 0 && (
          <label className="field">
            <span>Reverse this invoice&rsquo;s allocation (optional)</span>
            <select
              value={allocationId ?? ""}
              onChange={(e) => setAllocationId(Number(e.target.value) || null)}
            >
              <option value="">Payment level (no invoice)</option>
              {payment.allocations.map((a) => (
                <option key={a.id} value={a.id}>
                  Invoice #{a.invoice_number} — {formatMinor(a.amount_minor, payment.currency)}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="field">
          <span>Amount</span>
          <input
            value={amount}
            inputMode="decimal"
            placeholder="e.g. 500.00"
            onChange={(e) => setAmount(e.target.value)}
          />
        </label>
        <label className="field">
          <span>Reason (recorded + audited)</span>
          <input value={reason} onChange={(e) => setReason(e.target.value)} />
        </label>
        <div className="btn-row">
          <button className="btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-danger" onClick={() => refund.mutate()} disabled={refund.isPending}>
            {refund.isPending ? "Refunding…" : "Refund"}
          </button>
        </div>
      </div>
    </div>
  );
}

function ManualPaymentDialog({
  defaultClient,
  onClose,
  onSaved,
}: {
  defaultClient: Client | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [client, setClient] = useState<Client | null>(defaultClient);
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<"CASH" | "CARD" | "CHEQUE" | "UPI" | "OTHER">("CASH");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [reference, setReference] = useState("");
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () => {
      const minor = parseAmountToMinor(amount);
      if (!client || !minor || minor <= 0) throw new Error("Pick a client and enter an amount.");
      return recordPayment({
        client_id: client.id,
        amount_minor: minor,
        currency: client.default_currency,
        method,
        received_at: new Date(`${date}T12:00:00`).toISOString(),
        reference_no: reference.trim(),
      });
    },
    onSuccess: onSaved,
    onError: (err) =>
      setError(err instanceof ApiError ? err.message : String(err.message ?? err)),
  });

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2>Record a payment</h2>
          <button className="icon-btn" onClick={onClose}>
            ×
          </button>
        </div>
        {error && <p className="banner-error">{error}</p>}
        <label className="field">
          <span>Client</span>
          {client ? (
            <div className="picker-selected">
              <span className="picker-selected-name">
                {client.display_name || client.first_name}
              </span>
              <button
                type="button"
                className="icon-btn"
                onClick={() => setClient(null)}
                aria-label="Change client"
              >
                ×
              </button>
            </div>
          ) : (
            <ClientSearchSelect includeArchived={true} onSelect={(c) => setClient(c)} />
          )}
        </label>
        <div className="form-grid">
          <label className="field">
            <span>Amount ({client?.default_currency ?? "INR"})</span>
            <input
              value={amount}
              inputMode="decimal"
              placeholder="1500.00"
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Method</span>
            <select value={method} onChange={(e) => setMethod(e.target.value as typeof method)}>
              <option value="CASH">Cash</option>
              <option value="UPI">UPI</option>
              <option value="CARD">Card</option>
              <option value="CHEQUE">Cheque</option>
              <option value="OTHER">Other</option>
            </select>
          </label>
          <label className="field">
            <span>Received on</span>
            <input
              type="date"
              value={date}
              onChange={(e) => setDate(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Reference (optional)</span>
            <input value={reference} onChange={(e) => setReference(e.target.value)} />
          </label>
        </div>
        <p className="muted small">
          Unallocated money becomes client credit you can apply to invoices later.
        </p>
        <div className="btn-row">
          <button className="btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn" onClick={() => save.mutate()} disabled={save.isPending}>
            {save.isPending ? "Saving…" : "Record payment"}
          </button>
        </div>
      </div>
    </div>
  );
}
