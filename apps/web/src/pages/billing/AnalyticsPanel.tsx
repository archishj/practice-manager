import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  fetchAnalytics,
  fetchReconciliation,
  type AnalyticsInfo,
} from "../../api/billing";
import BarChart from "../../components/BarChart";
import { formatMinor } from "../../utils/money";

function periodLabel(iso: string, groupBy: "week" | "month"): string {
  const d = new Date(iso);
  if (groupBy === "week") {
    return d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
  }
  return d.toLocaleDateString(undefined, { month: "short" });
}

/** Money-in analytics: weekly/monthly bars, reconciliation trust strip,
 *  outstanding balances, method mix. */
export default function AnalyticsPanel() {
  const [groupBy, setGroupBy] = useState<"week" | "month">("month");
  const analyticsQuery = useQuery({
    queryKey: ["analytics", groupBy],
    queryFn: () => fetchAnalytics({ months: 12, group_by: groupBy }),
  });
  const reconQuery = useQuery({
    queryKey: ["reconciliation"],
    queryFn: fetchReconciliation,
  });

  const data: AnalyticsInfo | undefined = analyticsQuery.data;
  const recon = reconQuery.data;
  const inrBars = (data?.money_in ?? []).map((b) => ({
    label: periodLabel(b.period, groupBy),
    value: b.inr_minor,
  }));
  const usdBars = (data?.money_in ?? []).map((b) => ({
    label: periodLabel(b.period, groupBy),
    value: b.usd_minor,
  }));
  const hasUsd = usdBars.some((b) => b.value > 0);

  return (
    <>
      <div className="toolbar">
        <div className="seg">
          {(["month", "week"] as const).map((option) => (
            <button
              key={option}
              className={groupBy === option ? "active" : ""}
              onClick={() => setGroupBy(option)}
            >
              {option === "month" ? "Monthly" : "Weekly"}
            </button>
          ))}
        </div>
        <span className="muted small">Last 12 {groupBy === "month" ? "months" : "weeks-ish"} · received payments only</span>
      </div>

      <div className="card">
        <h2>Money in (₹)</h2>
        {analyticsQuery.isLoading && <p className="muted">Loading…</p>}
        {data !== undefined && inrBars.length === 0 && (
          <p className="muted">No payments recorded yet.</p>
        )}
        {inrBars.length > 0 && (
          <BarChart bars={inrBars} formatValue={(v) => formatMinor(v, "INR")} />
        )}
      </div>

      {hasUsd && (
        <div className="card">
          <h2>Money in ($)</h2>
          <BarChart bars={usdBars} formatValue={(v) => formatMinor(v, "USD")} />
        </div>
      )}

      {recon && (
        <div className="card">
          <h2>Reconciliation</h2>
          <p className="muted small">
            The ledger is append-only; this tie-out proves every payment and refund
            landed on it exactly once.
          </p>
          {Object.entries(recon.currencies).length === 0 && (
            <p className="muted">Nothing recorded yet.</p>
          )}
          {Object.entries(recon.currencies).map(([currency, row]) => (
            <div className="review-row" key={currency}>
              <span>
                <b>{currency}</b>
                <span className="muted small">
                  {" "}· payments {formatMinor(row.payments_minor, currency as "INR" | "USD")}
                  {" "}· refunds {formatMinor(row.refunds_minor, currency as "INR" | "USD")}
                </span>
              </span>
              <span className={`pill ${row.ties ? "pill-ok" : "pill-warn"}`}>
                {row.ties ? "ties ✓" : "drift detected"}
              </span>
            </div>
          ))}
          {recon.review_queue > 0 && (
            <p className="muted small">{recon.review_queue} statement entries await review.</p>
          )}
        </div>
      )}

      <div className="card">
        <h2>Outstanding balances</h2>
        {(data?.outstanding ?? []).length === 0 && <p className="muted">Nothing outstanding.</p>}
        {(data?.outstanding ?? []).length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Client</th>
                <th>Outstanding</th>
                <th>Invoices</th>
              </tr>
            </thead>
            <tbody>
              {(data?.outstanding ?? []).map((row) => (
                <tr key={`${row.client_id}-${row.currency}`}>
                  <td>{row.client_name}</td>
                  <td>{formatMinor(row.outstanding_minor, row.currency)}</td>
                  <td>{row.invoice_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <h2>How clients pay</h2>
        {(data?.by_method ?? []).length === 0 && <p className="muted">No payments yet.</p>}
        {(data?.by_method ?? []).length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Method</th>
                <th>Total</th>
                <th>Payments</th>
              </tr>
            </thead>
            <tbody>
              {(data?.by_method ?? []).map((row) => (
                <tr key={`${row.method}-${row.currency}`}>
                  <td>
                    <span className="pill pill-muted">{row.method}</span>
                  </td>
                  <td>{formatMinor(row.total_minor, row.currency)}</td>
                  <td>{row.count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <h2>Worth adding next</h2>
        <ul className="muted small analytics-ideas">
          <li>
            <b>Revenue concentration</b> — top clients by money in; spots dependency
            on a few payers early.
          </li>
          <li>
            <b>Receivables aging</b> — outstanding balances bucketed 0–30 / 30–60 /
            60+ days by invoice due date.
          </li>
          <li>
            <b>Sessions → invoiced → collected funnel</b> — where money leaks
            between completed sessions and bank credit.
          </li>
          <li>
            <b>No-show rate trend</b> — weeks where cancellations spike against
            revenue.
          </li>
          <li>
            <b>Payment latency</b> — average days from invoice issue to full
            allocation.
          </li>
          <li>
            <b>Day-of-week/hour revenue heat</b> — which calendar slots actually
            earn.
          </li>
          <li>
            <b>Package redemption pace</b> — sessions_used over time per package,
            with expiry nudges.
          </li>
        </ul>
      </div>
    </>
  );
}
