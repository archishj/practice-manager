import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { Client } from "../../api/clients";
import { fetchClient } from "../../api/clients";
import {
  createInvoice,
  listUnbilled,
  updateInvoice,
  type Currency,
  type Invoice,
  type LineSpec,
} from "../../api/billing";
import type { AppointmentEvent } from "../../api/scheduling";
import { ApiError } from "../../api/client";
import ClientSearchSelect from "../../components/ClientSearchSelect";
import { formatMinor, parseAmountToMinor, minorToAmountInput } from "../../utils/money";

interface Props {
  /** Existing draft → edit mode (client fixed, items prefilled). */
  existing?: Invoice;
  onClose: () => void;
  onSaved: (invoice: Invoice) => void;
}

interface CustomItem {
  description: string;
  quantity: string;
  unitPrice: string;
}

interface SessionRow {
  appointment_id: number;
  label: string;
  serviceDate: string;
  priceMinor: number;
  fromThisInvoice: boolean; // edit mode: line already on this draft
}

/** Compose an invoice: pick a client, tick unbilled sessions, add custom
 *  items and/or a package, then save as a draft (issue it from the detail
 *  view). Edit mode reuses the same flow for existing drafts. */
export default function NewInvoiceDialog({ existing, onClose, onSaved }: Props) {
  const editMode = existing !== undefined;
  const [client, setClient] = useState<Client | null>(null);
  const [currency, setCurrency] = useState<Currency>("INR");
  const [sessions, setSessions] = useState<SessionRow[]>([]);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [customItems, setCustomItems] = useState<CustomItem[]>([]);
  const [pkg, setPkg] = useState<{ name: string; sessions: string; price: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Create mode: the unbilled pool for the chosen client
  const unbilledQuery = useQuery({
    queryKey: ["unbilled", client?.id],
    queryFn: () => listUnbilled(client!.id),
    enabled: !editMode && client !== null,
  });

  // Default pricing/currency from the client profile
  const clientQuery = useQuery({
    queryKey: ["client", existing?.client_id ?? client?.id],
    queryFn: () => fetchClient(String(existing?.client_id ?? client!.id)),
    enabled: existing !== undefined || client !== null,
  });

  // Edit mode: rebuild rows from the draft's existing lines (the unbilled
  // pool excludes them — they are already billed onto THIS draft)
  useEffect(() => {
    if (!existing?.line_items) return;
    const rows: SessionRow[] = [];
    const customs: CustomItem[] = [];
    let packageRow: { name: string; sessions: string; price: string } | null = null;
    for (const line of existing.line_items.filter((l) => l.active)) {
      if (line.kind === "SESSION") {
        rows.push({
          appointment_id: line.appointment_id!,
          label: line.description,
          serviceDate: line.service_date ?? "",
          priceMinor: line.unit_price_minor,
          fromThisInvoice: true,
        });
      } else if (line.kind === "CUSTOM") {
        customs.push({
          description: line.description,
          quantity: String(line.quantity),
          unitPrice: minorToAmountInput(line.unit_price_minor),
        });
      } else if (line.kind === "PACKAGE") {
        packageRow = {
          name: line.description,
          sessions: String(line.quantity),
          price: minorToAmountInput(line.unit_price_minor),
        };
      }
    }
    setSessions(rows);
    setPicked(new Set(rows.map((r) => r.appointment_id)));
    setCustomItems(customs);
    setPkg(packageRow);
  }, [existing]);

  useEffect(() => {
    const profile = clientQuery.data;
    if (!profile) return;
    setCurrency(existing?.currency ?? profile.default_currency);
    if (!editMode) {
      // prefill session prices with the client's default rate once rows load
      setSessions((prev) => {
        if (prev.length > 0) return prev;
        return prev; // rows arrive via unbilledQuery below
      });
    }
  }, [clientQuery.data, existing, editMode]);

  // Unbilled rows + the client's default rate
  useEffect(() => {
    const data = unbilledQuery.data;
    if (!data || editMode) return;
    const rate = clientQuery.data?.default_rate_minor ?? null;
    const rows: SessionRow[] = data.map((a: AppointmentEvent) => ({
      appointment_id: a.id,
      label: `${new Date(a.start_at).toLocaleDateString(undefined, {
        weekday: "short",
        month: "short",
        day: "numeric",
      })} · ${a.status === "NO_SHOW" ? "no-show" : "completed"} · ${a.duration_min} min`,
      serviceDate: new Date(a.start_at).toISOString().slice(0, 10),
      priceMinor: rate ?? 0,
      fromThisInvoice: false,
    }));
    setSessions(rows);
    setPicked(new Set(rows.map((r) => r.appointment_id)));
  }, [unbilledQuery.data, clientQuery.data, editMode]);

  const rateCurrency = clientQuery.data?.default_currency;
  const rateUsable = rateCurrency === currency;

  function toggle(id: number) {
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function setPrice(id: number, input: string) {
    const minor = parseAmountToMinor(input);
    if (minor === null) return;
    setSessions((prev) => prev.map((r) => (r.appointment_id === id ? { ...r, priceMinor: minor } : r)));
  }

  function buildItems(): LineSpec[] | null {
    const items: LineSpec[] = [];
    for (const row of sessions.filter((r) => picked.has(r.appointment_id))) {
      if (row.priceMinor <= 0) {
        setError("Every session line needs a price above zero.");
        return null;
      }
      items.push({ kind: "SESSION", appointment_id: row.appointment_id, unit_price_minor: row.priceMinor });
    }
    for (const c of customItems) {
      const unit = parseAmountToMinor(c.unitPrice);
      const qty = Number(c.quantity);
      if (!c.description.trim() || unit === null || unit <= 0 || !Number.isInteger(qty) || qty < 1) {
        setError("Custom items need a description, quantity ≥ 1, and a price above zero.");
        return null;
      }
      items.push({
        kind: "CUSTOM",
        description: c.description.trim(),
        quantity: qty,
        unit_price_minor: unit,
      });
    }
    if (pkg) {
      const unit = parseAmountToMinor(pkg.price);
      const count = Number(pkg.sessions);
      if (!pkg.name.trim() || unit === null || unit <= 0 || !Number.isInteger(count) || count < 1) {
        setError("The package needs a name, a session count ≥ 1, and a per-session price above zero.");
        return null;
      }
      items.push({
        kind: "PACKAGE",
        description: pkg.name.trim(),
        sessions_total: count,
        unit_price_minor: unit,
      });
    }
    if (items.length === 0) {
      setError("An invoice needs at least one line — tick a session or add an item.");
      return null;
    }
    return items;
  }

  const totalMinor = sessions
    .filter((r) => picked.has(r.appointment_id))
    .reduce((sum, r) => sum + r.priceMinor, 0)
    + customItems.reduce((sum, c) => {
        const unit = parseAmountToMinor(c.unitPrice) ?? 0;
        return sum + unit * (Number(c.quantity) || 0);
      }, 0)
    + (pkg ? (parseAmountToMinor(pkg.price) ?? 0) * (Number(pkg.sessions) || 0) : 0);

  async function save() {
    setError(null);
    const items = buildItems();
    if (items === null) return;
    setSaving(true);
    try {
      const saved = editMode
        ? await updateInvoice(existing!.id, { items })
        : await createInvoice({ client_id: client!.id, currency, items });
      onSaved(saved);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    } finally {
      setSaving(false);
    }
  }

  const ready = editMode || client !== null;

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal invoice-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2>{editMode ? `Edit draft ${existing!.number || ""}` : "New invoice"}</h2>
          <button className="icon-btn" onClick={onClose}>
            ×
          </button>
        </div>

        {error && <p className="banner-error">{error}</p>}

        {!editMode && (
          <label className="field">
            <span>Client</span>
            <ClientSearchSelect
              includeArchived={true}
              onSelect={(c) => {
                setClient(c);
                setSessions([]);
                setPicked(new Set());
              }}
            />
          </label>
        )}
        {editMode && (
          <p className="muted small">Client: {existing!.client_name} (items below)</p>
        )}

        {ready && (
          <>
            <div className="consent-row">
              <div className="seg">
                {(["INR", "USD"] as Currency[]).map((c) => (
                  <button
                    key={c}
                    type="button"
                    className={currency === c ? "active" : ""}
                    onClick={() => setCurrency(c)}
                    disabled={editMode}
                  >
                    {c === "INR" ? "₹ INR" : "$ USD"}
                  </button>
                ))}
              </div>
              {!rateUsable && (
                <span className="muted small">
                  Client's default rate is in {rateCurrency} — enter prices manually.
                </span>
              )}
            </div>

            <div className="field">
              <span>Sessions ({picked.size} selected)</span>
              {unbilledQuery.isLoading && <p className="muted small">Loading sessions…</p>}
              {ready && sessions.length === 0 && !unbilledQuery.isLoading && (
                <p className="muted small">
                  No unbilled completed or no-show sessions for this client.
                </p>
              )}
              {sessions.length > 0 && (
                <ul className="line-editor">
                  {sessions.map((row) => (
                    <li key={row.appointment_id} className="line-edit-row">
                      <label className="check">
                        <input
                          type="checkbox"
                          checked={picked.has(row.appointment_id)}
                          onChange={() => toggle(row.appointment_id)}
                        />
                        <span>
                          {row.label}
                          <span className="muted small"> · {row.serviceDate}</span>
                        </span>
                      </label>
                      <input
                        className="price-input"
                        value={minorToAmountInput(row.priceMinor)}
                        onChange={(e) => setPrice(row.appointment_id, e.target.value)}
                        inputMode="decimal"
                      />
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="field">
              <span>Custom items</span>
              {customItems.map((item, i) => (
                <div className="line-edit-row line-edit-grid" key={i}>
                  <input
                    placeholder="Description"
                    value={item.description}
                    onChange={(e) =>
                      setCustomItems((prev) =>
                        prev.map((c, j) => (j === i ? { ...c, description: e.target.value } : c)),
                      )
                    }
                  />
                  <input
                    placeholder="Qty"
                    value={item.quantity}
                    onChange={(e) =>
                      setCustomItems((prev) =>
                        prev.map((c, j) => (j === i ? { ...c, quantity: e.target.value } : c)),
                      )
                    }
                    inputMode="numeric"
                  />
                  <input
                    placeholder="Unit price"
                    value={item.unitPrice}
                    onChange={(e) =>
                      setCustomItems((prev) =>
                        prev.map((c, j) => (j === i ? { ...c, unitPrice: e.target.value } : c)),
                      )
                    }
                    inputMode="decimal"
                  />
                  <button
                    type="button"
                    className="icon-btn"
                    onClick={() => setCustomItems((prev) => prev.filter((_, j) => j !== i))}
                  >
                    ×
                  </button>
                </div>
              ))}
              <button
                type="button"
                className="btn-ghost"
                onClick={() => setCustomItems((prev) => [...prev, { description: "", quantity: "1", unitPrice: "" }])}
              >
                + Add custom item
              </button>
            </div>

            <div className="field">
              <span>Package (optional)</span>
              {pkg === null ? (
                <button type="button" className="btn-ghost" onClick={() => setPkg({ name: "", sessions: "10", price: "" })}>
                  + Add a session package
                </button>
              ) : (
                <div className="line-edit-grid">
                  <input
                    placeholder="Package name"
                    value={pkg.name}
                    onChange={(e) => setPkg({ ...pkg, name: e.target.value })}
                  />
                  <input
                    placeholder="Sessions"
                    value={pkg.sessions}
                    onChange={(e) => setPkg({ ...pkg, sessions: e.target.value })}
                    inputMode="numeric"
                  />
                  <input
                    placeholder="Per-session price"
                    value={pkg.price}
                    onChange={(e) => setPkg({ ...pkg, price: e.target.value })}
                    inputMode="decimal"
                  />
                  <button type="button" className="icon-btn" onClick={() => setPkg(null)}>
                    ×
                  </button>
                </div>
              )}
            </div>

            <div className="invoice-total-row">
              <span className="muted">Total</span>
              <strong>{formatMinor(totalMinor, currency)}</strong>
            </div>

            <div className="btn-row">
              <button type="button" className="btn-ghost" onClick={onClose}>
                Cancel
              </button>
              <button type="button" className="btn" onClick={save} disabled={saving}>
                {saving ? "Saving…" : editMode ? "Save draft" : "Create draft"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
