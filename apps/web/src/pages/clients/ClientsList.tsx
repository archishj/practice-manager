import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { useEffect, useState } from "react";
import { listClients } from "../../api/clients";
import { formatMinor } from "../../utils/money";

export default function ClientsList() {
  const navigate = useNavigate();
  const [search, setSearch] = useState("");
  const [debounced, setDebounced] = useState("");
  const [view, setView] = useState<"active" | "archived">("active");

  // Debounce so typing doesn't hammer the API on every keystroke
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(search), 300);
    return () => clearTimeout(timer);
  }, [search]);

  const { data: clients, isLoading } = useQuery({
    queryKey: ["clients", debounced, view],
    queryFn: () => listClients(debounced, view === "archived" ? "only" : ""),
  });

  return (
    <section>
      <h1>Clients</h1>

      <div className="toolbar">
        <input
          type="search"
          placeholder="Search by name, phone, or email…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <div className="seg">
          <button
            className={view === "active" ? "active" : ""}
            onClick={() => setView("active")}
          >
            Active
          </button>
          <button
            className={view === "archived" ? "active" : ""}
            onClick={() => setView("archived")}
          >
            Archived
          </button>
        </div>
        <button className="btn" onClick={() => navigate("/clients/new")}>
          New client
        </button>
      </div>

      <div className="card">
        {isLoading ? (
          <p className="muted">Loading…</p>
        ) : !clients || clients.length === 0 ? (
          <p className="muted">
            {view === "archived" ? "No archived clients." : "No clients match — create one?"}
          </p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Phone</th>
                <th>Email</th>
                <th>Rate</th>
                <th>UPI</th>
                <th>Consent</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {clients.map((c) => (
                <tr key={c.id}>
                  <td>
                    <Link to={`/clients/${c.id}`}>{c.display_name || c.first_name}</Link>
                    {c.archived_at && <span className="pill pill-muted">Archived</span>}
                  </td>
                  <td>{c.phone || "—"}</td>
                  <td>{c.email || "—"}</td>
                  <td>{formatMinor(c.default_rate_minor, c.default_currency)}</td>
                  <td>{c.upi_ids?.length ? c.upi_ids.map((u) => u.value).join(", ") : "—"}</td>
                  <td>
                    {c.consent_to_email || c.consent_to_text ? (
                      <span className="pill pill-ok">Yes</span>
                    ) : (
                      <span className="pill pill-warn">None</span>
                    )}
                  </td>
                  <td>
                    <Link to={`/clients/${c.id}`} className="btn-ghost">
                      Open
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
