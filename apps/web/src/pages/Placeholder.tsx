import { useLocation } from "react-router-dom";

interface PageInfo {
  title: string;
  phase: number;
  blurb: string;
}

const PAGES: Record<string, PageInfo> = {
  "/calendar": {
    title: "Calendar",
    phase: 3,
    blurb: "Appointments, recurring series, conflict-checked rooms, buffers, and no-shows.",
  },
  "/clients": {
    title: "Clients",
    phase: 2,
    blurb: "Client records, consent flags, and private document storage.",
  },
  "/notes": {
    title: "Session Notes",
    phase: 4,
    blurb: "Encrypted drafts, signing, addenda — every access audited.",
  },
  "/billing": {
    title: "Billing",
    phase: 5,
    blurb: "Invoices from sessions, packages, payments, and the append-only ledger.",
  },
  "/resources": {
    title: "Resources",
    phase: 3,
    blurb: "Rooms, equipment, availability windows and blackouts.",
  },
  "/settings": {
    title: "Settings",
    phase: 7,
    blurb: "Practice defaults: timezone, currency, buffers, cancellation policy.",
  },
};

export default function Placeholder() {
  const { pathname } = useLocation();
  const info: PageInfo = PAGES[pathname] ?? {
    title: "Page not found",
    phase: 0,
    blurb: "This page does not exist yet.",
  };

  return (
    <section>
      <h1>{info.title}</h1>
      <div className="card">
        <span className={`badge ${info.phase ? "badge-info" : "badge-muted"}`}>
          {info.phase ? `Scheduled for Phase ${info.phase}` : "Unplanned"}
        </span>
        <p className="muted">{info.blurb}</p>
      </div>
    </section>
  );
}
