import { useState } from "react";
import AnalyticsPanel from "./AnalyticsPanel";
import InvoicesPanel from "./InvoicesPanel";
import PaymentsPanel from "./PaymentsPanel";

type Tab = "invoices" | "payments" | "analytics";

const TABS: { key: Tab; label: string }[] = [
  { key: "invoices", label: "Invoices" },
  { key: "payments", label: "Statements & payments" },
  { key: "analytics", label: "Analytics" },
];

export default function BillingPage() {
  const [tab, setTab] = useState<Tab>("invoices");

  return (
    <section>
      <h1>Billing</h1>
      <p className="muted">
        Self-pay billing: drafts → issued (gap-free numbers) → paid, with UPI
        statement matching, an append-only ledger and reconciliation.
      </p>

      <div className="seg billing-tabs">
        {TABS.map((t) => (
          <button
            key={t.key}
            className={tab === t.key ? "active" : ""}
            onClick={() => setTab(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "invoices" && <InvoicesPanel />}
      {tab === "payments" && <PaymentsPanel />}
      {tab === "analytics" && <AnalyticsPanel />}
    </section>
  );
}
