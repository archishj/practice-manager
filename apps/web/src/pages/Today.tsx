import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";

interface Health {
  status: string;
  db: string;
  version: string;
}

export default function Today() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ["health"],
    queryFn: () => api.get<Health>("/api/health/"),
    refetchInterval: 30_000,
  });

  return (
    <section>
      <h1>Today</h1>
      <p className="muted">Your day at a glance. The real schedule lands in Phase 3.</p>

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
  );
}
