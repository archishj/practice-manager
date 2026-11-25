import { useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import type { Client, ClientPayload, ClientUpiId } from "../../api/clients";

interface Props {
  initial?: Client;
  submitLabel: string;
  onSubmit: (payload: ClientPayload) => Promise<unknown>;
}

/** Shared client form — used by "new client" and the detail page's editor. */
export default function ClientForm({ initial, submitLabel, onSubmit }: Props) {
  const [firstName, setFirstName] = useState(initial?.first_name ?? "");
  const [lastName, setLastName] = useState(initial?.last_name ?? "");
  const [phone, setPhone] = useState(initial?.phone ?? "");
  const [email, setEmail] = useState(initial?.email ?? "");
  const [dob, setDob] = useState(initial?.dob ?? "");
  const [emergencyName, setEmergencyName] = useState(initial?.emergency_contact_name ?? "");
  const [emergencyPhone, setEmergencyPhone] = useState(initial?.emergency_contact_phone ?? "");
  const [consentEmail, setConsentEmail] = useState(initial?.consent_to_email ?? false);
  const [consentText, setConsentText] = useState(initial?.consent_to_text ?? false);
  const [consentOnFileAt, setConsentOnFileAt] = useState(initial?.consent_on_file_at ?? "");
  const [upiIds, setUpiIds] = useState<ClientUpiId[]>(
    initial?.upi_ids?.length
      ? initial.upi_ids.map((u) => ({ id: u.id, value: u.value, label: u.label }))
      : [],
  );
  const [defaultRate, setDefaultRate] = useState(initial?.default_rate ?? "");
  const [currency, setCurrency] = useState<"INR" | "USD">(initial?.default_currency ?? "INR");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSubmit({
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        phone: phone.trim(),
        email: email.trim(),
        dob: dob || null,
        emergency_contact_name: emergencyName.trim(),
        emergency_contact_phone: emergencyPhone.trim(),
        consent_to_email: consentEmail,
        consent_to_text: consentText,
        consent_on_file_at: consentOnFileAt || null,
        upi_ids: upiIds
          .filter((u) => u.value.trim() !== "")
          .map((u) => ({ value: u.value.trim(), label: u.label.trim() })),
        default_currency: currency,
        default_rate: defaultRate === "" ? null : defaultRate,
      });
    } catch (err) {
      setError(
        err instanceof ApiError
          ? "Some fields failed validation — check and try again."
          : "Could not reach the server.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <div className="form-grid">
        <label className="field">
          <span>First name *</span>
          <input
            value={firstName}
            onChange={(e) => setFirstName(e.target.value)}
            required
            autoFocus
          />
        </label>
        <label className="field">
          <span>Last name</span>
          <input value={lastName} onChange={(e) => setLastName(e.target.value)} />
        </label>
        <label className="field">
          <span>Phone</span>
          <input value={phone} onChange={(e) => setPhone(e.target.value)} />
        </label>
        <label className="field">
          <span>Email</span>
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="field">
          <span>Date of birth</span>
          <input type="date" value={dob} onChange={(e) => setDob(e.target.value)} />
        </label>
        <label className="field">
          <span>Consent notice on file (date)</span>
          <input
            type="date"
            value={consentOnFileAt}
            onChange={(e) => setConsentOnFileAt(e.target.value)}
          />
        </label>
        <label className="field">
          <span>Emergency contact name</span>
          <input value={emergencyName} onChange={(e) => setEmergencyName(e.target.value)} />
        </label>
        <label className="field">
          <span>Emergency contact phone</span>
          <input
            value={emergencyPhone}
            onChange={(e) => setEmergencyPhone(e.target.value)}
          />
        </label>
        <label className="field">
          <span>Default session rate</span>
          <div className="rate-row">
            <select
              value={currency}
              onChange={(e) => setCurrency(e.target.value as "INR" | "USD")}
            >
              <option value="INR">₹ INR</option>
              <option value="USD">$ USD</option>
            </select>
            <input
              value={defaultRate}
              onChange={(e) => setDefaultRate(e.target.value)}
              inputMode="decimal"
              placeholder="1500.00"
            />
          </div>
        </label>
        <div className="field">
          <span>UPI IDs (payment matching — a client may have several)</span>
          {upiIds.length === 0 && (
            <p className="muted small" style={{ margin: "4px 0" }}>
              No UPI IDs yet — add the accounts they pay from.
            </p>
          )}
          {upiIds.map((u, index) => (
            <div className="rate-row" key={index} style={{ marginBottom: "6px" }}>
              <input
                value={u.value}
                onChange={(e) => {
                  const next = [...upiIds];
                  next[index] = { ...next[index], value: e.target.value };
                  setUpiIds(next);
                }}
                placeholder="name@okhdfcbank"
                aria-label={`UPI ID ${index + 1}`}
              />
              <input
                value={u.label}
                onChange={(e) => {
                  const next = [...upiIds];
                  next[index] = { ...next[index], label: e.target.value };
                  setUpiIds(next);
                }}
                placeholder="Personal / Spouse / Work"
                aria-label={`UPI ID ${index + 1} label`}
                style={{ maxWidth: "8rem" }}
              />
              <button
                type="button"
                className="icon-btn"
                aria-label={`Remove UPI ID ${index + 1}`}
                onClick={() => setUpiIds(upiIds.filter((_, i) => i !== index))}
              >
                ×
              </button>
            </div>
          ))}
          <button
            type="button"
            className="btn-ghost"
            onClick={() => setUpiIds([...upiIds, { value: "", label: "" }])}
          >
            + Add UPI ID
          </button>
        </div>
      </div>

      <div className="consent-row">
        <label className="check">
          <input
            type="checkbox"
            checked={consentEmail}
            onChange={(e) => setConsentEmail(e.target.checked)}
          />
          Consents to email
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={consentText}
            onChange={(e) => setConsentText(e.target.checked)}
          />
          Consents to SMS / WhatsApp
        </label>
      </div>

      {error && <p className="login-error">{error}</p>}
      <button className="btn" disabled={busy || firstName.trim() === ""}>
        {busy ? "Saving…" : submitLabel}
      </button>
    </form>
  );
}
