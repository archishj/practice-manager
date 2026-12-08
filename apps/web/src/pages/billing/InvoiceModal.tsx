import { useEffect, useState } from "react";
import {
  fetchInvoice,
  issueInvoice,
  invoicePdfUrl,
  voidInvoice,
  type Invoice,
} from "../../api/billing";
import { ApiError } from "../../api/client";
import { formatDate, formatMinor } from "../../utils/money";
import NewInvoiceDialog from "./NewInvoiceDialog";

interface Props {
  invoiceId: number;
  onClose: () => void;
  onChanged: () => void;
}

export default function InvoiceModal({ invoiceId, onClose, onChanged }: Props) {
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [editing, setEditing] = useState(false);
  const [voiding, setVoiding] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetchInvoice(invoiceId)
      .then((fresh) => !cancelled && setInvoice(fresh))
      .catch((err: unknown) =>
        setError(err instanceof ApiError ? err.message : "Could not load the invoice."),
      );
    return () => {
      cancelled = true;
    };
  }, [invoiceId]);

  const friendly = (err: unknown) =>
    setError(err instanceof ApiError ? err.message : "Could not reach the server.");

  async function run(action: () => Promise<Invoice>) {
    setError(null);
    setBusy(true);
    try {
      const fresh = await action();
      setInvoice(fresh);
      onChanged();
    } catch (err) {
      friendly(err);
    } finally {
      setBusy(false);
    }
  }

  if (!invoice) {
    return (
      <div className="modal-overlay" onClick={onClose}>
        <div className="modal" onClick={(e) => e.stopPropagation()}>
          {error ? <p className="banner-error">{error}</p> : <p className="muted">Loading…</p>}
        </div>
      </div>
    );
  }

  const draft = invoice.status === "DRAFT";
  const voided = invoice.status === "VOID";

  return (
    <>
      <div className="modal-overlay" onClick={onClose}>
        <div className="modal invoice-modal" onClick={(e) => e.stopPropagation()}>
          <div className="modal-head">
            <h2>
              Invoice {invoice.number ? `#${invoice.number}` : "(draft)"}
              <span className={`pill pill-status-${invoice.status.toLowerCase()}`}>
                {invoice.status}
              </span>
            </h2>
            <button className="icon-btn" onClick={onClose}>
              ×
            </button>
          </div>

          {error && <p className="banner-error">{error}</p>}

          {invoice.has_canceled_sessions && !voided && (
            <p className="banner-warn">
              ⚠️ A session on this invoice was canceled after billing. Keep the
              invoice as is, void it (reason recorded), or credit it when
              payments land in Phase 6.
            </p>
          )}

          <dl className="detail-grid">
            <dt>Client</dt>
            <dd>{invoice.client_name}</dd>
            <dt>Issued</dt>
            <dd>{formatDate(invoice.issue_date)}</dd>
            <dt>Due</dt>
            <dd>{formatDate(invoice.due_date)}</dd>
            {voided && (
              <>
                <dt>Voided</dt>
                <dd>
                  {invoice.voided_at ? formatDate(invoice.voided_at) : "—"}
                  {invoice.void_reason ? ` — ${invoice.void_reason}` : ""}
                </dd>
              </>
            )}
          </dl>

          <table className="table">
            <thead>
              <tr>
                <th>Description</th>
                <th>Service date</th>
                <th>Qty</th>
                <th>Unit</th>
                <th>Amount</th>
              </tr>
            </thead>
            <tbody>
              {(invoice.line_items ?? []).map((line) => (
                <tr key={line.id} className={line.active ? "" : "muted"}>
                  <td>
                    {line.description}
                    {line.kind === "PACKAGE" && <span className="pill pill-muted">Package</span>}
                  </td>
                  <td>{line.service_date ?? "—"}</td>
                  <td>{line.quantity}</td>
                  <td>{formatMinor(line.unit_price_minor, invoice.currency)}</td>
                  <td>{formatMinor(line.total_minor, invoice.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className="invoice-total-row">
            <span className="muted">Total</span>
            <strong>{invoice.total_display}</strong>
          </div>

          {voiding && !voided ? (
            <div className="toolbar">
              <input
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Reason (recorded + audited)"
                autoFocus
              />
              <button
                className="btn btn-danger"
                disabled={busy || !reason.trim()}
                onClick={() => run(() => voidInvoice(invoice.id, reason.trim()))}
              >
                {busy ? "Voiding…" : "Confirm void"}
              </button>
              <button className="btn-ghost" onClick={() => setVoiding(false)}>
                Back
              </button>
            </div>
          ) : (
            <div className="btn-row">
              <a className="btn-ghost" href={invoicePdfUrl(invoice.id)}>
                ⬇ Download PDF
              </a>
              {draft && (
                <button className="btn-soft" onClick={() => setEditing(true)}>
                  Edit items
                </button>
              )}
              {draft && (
                <button
                  className="btn"
                  disabled={busy}
                  onClick={() => {
                    if (
                      window.confirm(
                        "Issuing assigns a permanent invoice number and locks the draft. Issue now?",
                      )
                    ) {
                      run(() => issueInvoice(invoice.id));
                    }
                  }}
                >
                  {busy ? "Issuing…" : "Issue invoice"}
                </button>
              )}
              {!voided && (
                <button className="btn-danger" onClick={() => setVoiding(true)}>
                  Void…
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {editing && (
        <NewInvoiceDialog
          existing={invoice}
          onClose={() => setEditing(false)}
          onSaved={(fresh) => {
            setEditing(false);
            setInvoice(fresh);
            onChanged();
          }}
        />
      )}
    </>
  );
}
