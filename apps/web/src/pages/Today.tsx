import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { roomNeeded } from "../api/scheduling";

interface Health {
  status: string;
  db: string;
  version: string;
}

function whenLabel(iso: string): string {
  const when = new Date(iso);
  const now = new Date();
  const day = when.toDateString() === now.toDateString() ? "today" : when.toLocaleDateString();
  return `${day} ${when.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}`;
}

function localDateParam(iso: string): string {
  // en-CA renders as YYYY-MM-DD (local) — the day the calendar should show
  return new Intl.DateTimeFormat("en-CA").format(new Date(iso));
}

export default function Today() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ["health"],
    queryFn: () => api.get<Health>("/api/health/"),
    refetchInterval: 30_000,
  });

  const roomNeededQuery = useQuery({
    queryKey: ["room-needed"],
    queryFn: () => roomNeeded(),
    refetchInterval: 60_000,
  });
  const needed = roomNeededQuery.data ?? [];

  return (
    <section>
      <h1>Today</h1>
      <p className="muted">Your day at a glance. The real schedule lives in the Calendar.</p>

      {needed.length > 0 && (
        <div className="card room-needed-card">
          <h2>⚠️ Room needed ({needed.length})</h2>
          <p className="muted small">
            Upcoming in-person sessions with no room booked yet:
          </p>
          {needed.map((a) => (
            <div className="doc-row" key={a.id}>
              <div>
                <b>{a.client_name}</b>
                <div className="muted small">
                  {whenLabel(a.start_at)} · {a.duration_min} min
                </div>
              </div>
              <Link className="btn-ghost" to={`/calendar?date=${localDateParam(a.start_at)}`}>
                Book a room
              </Link>
            </div>
          ))}
        </div>
      )}

      <div className="card">
        <h2>System status</h2>
        {isLoading && <p>Checking API…</p>}
        {isError && (
          <p className="badge badge-danger">
            API unreachable — is the Django server running? (npm run dev proxies /api to
            http://localhost:8000)
          </p>
        )}
        {data && (
          <ul className="status-list">
            <li>
              <span className={`dot dot-${data.db === "ok" ? "ok" : "bad"}`} />
              API <b>{data.status}</b>
            </li>
            <li>
              <span className={`dot dot-${data.db === "ok" ? "ok" : "bad"}`} />
              Database <b>{data.db}</b>
            </li>
            <li>
              Version <b>{data.version}</b>
            </li>
          </ul>
        )}
      </div>
    </section>
  )
}
