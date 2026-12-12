import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { listInvoices, listPackages, listUnbilled, type Invoice } from "../../api/billing";
import { formatDate, formatMinor } from "../../utils/money";
import InvoiceModal from "./InvoiceModal";
import NewInvoiceDialog from "./NewInvoiceDialog";

/** The invoice list + creation flow (Phase 5 surface, now one Billing tab). */
export default function InvoicesPanel() {
  const [creating, setCreating] = useState(false);
  const [openId, setOpenId] = useState<number | null>(null);

  const invoicesQuery = useQuery({ queryKey: ["invoices"], queryFn: listInvoices });
  const unbilledQuery = useQuery({ queryKey: ["unbilled-count"], queryFn: () => listUnbilled() });
  const packagesQuery = useQuery({ queryKey: ["packages"], queryFn: listPackages });

  const invoices = invoicesQuery.data ?? [];
  const packages = packagesQuery.data ?? [];
  const unbilledCount = unbilledQuery.data?.length ?? 0;

  return (
    <>
      <div className="toolbar">
        {unbilledCount > 0 && (
          <span className="badge badge-info">
            {unbilledCount} completed {unbilledCount === 1 ? "session" : "sessions"} waiting to
            be invoiced
          </span>
        )}
        <button className="btn" onClick={() => setCreating(true)}>
          New invoice
        </button>
      </div>

      <div className="card">
        {invoicesQuery.isLoading && <p className="muted">Loading…</p>}
        {invoicesQuery.data !== undefined && invoices.length === 0 && (
          <p className="muted">
            No invoices yet — pick a client, tick their completed sessions, and
            create your first draft.
          </p>
        )}
        {invoices.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Invoice</th>
                <th>Client</th>
                <th>Status</th>
                <th>Total</th>
                <th>Issued</th>
                <th>Due</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {invoices.map((inv: Invoice) => (
                <tr
                  key={inv.id}
                  className={inv.status === "VOID" ? "muted" : ""}
                  onClick={() => setOpenId(inv.id)}
                  style={{ cursor: "pointer" }}
                >
                  <td>
                    {inv.number ? `#${inv.number}` : "Draft"}
                    {inv.has_canceled_sessions && (
                      <span
                        className="pill pill-warn"
                        title="A session on this invoice was canceled"
                      >
                        ⚠ canceled session
                      </span>
                    )}
                  </td>
                  <td>{inv.client_name}</td>
                  <td>
                    <span className={`pill pill-status-${inv.status.toLowerCase()}`}>
                      {inv.status}
                    </span>
                    {inv.status === "ISSUED" && inv.payment_status && (
                      <span className={`pill pill-status-${inv.payment_status.toLowerCase()}`}>
                        {inv.payment_status}
                      </span>
                    )}
                  </td>
                  <td>{inv.total_display}</td>
                  <td>{formatDate(inv.issue_date)}</td>
                  <td>{formatDate(inv.due_date)}</td>
                  <td>
                    <button className="btn-ghost" onClick={() => setOpenId(inv.id)}>
                      Open
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {packages.length > 0 && (
        <div className="card">
          <h2>Packages</h2>
          <table className="table">
            <thead>
              <tr>
                <th>Client</th>
                <th>Package</th>
                <th>Sessions</th>
                <th>Unit</th>
                <th>Total</th>
              </tr>
            </thead>
            <tbody>
              {packages.map((p) => (
                <tr key={p.id}>
                  <td>{p.client_name}</td>
                  <td>{p.name}</td>
                  <td>
                    {p.sessions_used}/{p.sessions_total}
                    <span className="pill pill-muted">{p.sessions_remaining} left</span>
                  </td>
                  <td>{formatMinor(p.unit_price_minor, p.currency)}</td>
                  <td>{formatMinor(p.total_minor, p.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {creating && (
        <NewInvoiceDialog
          onClose={() => setCreating(false)}
          onSaved={(invoice) => {
            setCreating(false);
            invoicesQuery.refetch();
            setOpenId(invoice.id); // land straight on the fresh draft
          }}
        />
      )}

      {openId !== null && (
        <InvoiceModal
          invoiceId={openId}
          onClose={() => {
            setOpenId(null);
            invoicesQuery.refetch();
            packagesQuery.refetch();
            unbilledQuery.refetch();
          }}
          onChanged={() => {
            invoicesQuery.refetch();
            unbilledQuery.refetch();
          }}
        />
      )}
    </>
  );
}
