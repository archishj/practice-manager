import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import {
  fetchImportSettings,
  saveImportSettings,
  type ImportSettings,
} from "../../api/billing";
import {
  connectGoogle,
  disconnectGoogle,
  getGoogleStatus,
  saveGoogleSettings,
} from "../../api/google";
import { formatDate } from "../../utils/money";

function bannerFor(param: string | null): { tone: "ok" | "warn" | "error"; text: string } | null {
  switch (param) {
    case "connected":
      return { tone: "ok", text: "Google Calendar connected — sessions will now mirror automatically." };
    case "error":
      return { tone: "error", text: "Google connection failed. Please try again." };
    case "no-refresh-token":
      return {
        tone: "warn",
        text: "Google didn't issue a refresh token. Disconnect (if partially connected) and connect again.",
      };
    default:
      return null;
  }
}

export default function SettingsPage() {
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const banner = bannerFor(searchParams.get("google"));

  const statusQuery = useQuery({
    queryKey: ["google-status"],
    queryFn: () => getGoogleStatus(),
  });

  const bandQuery = useQuery({
    queryKey: ["import-settings"],
    queryFn: fetchImportSettings,
  });
  const [minAmount, setMinAmount] = useState("");
  const [maxAmount, setMaxAmount] = useState("");
  const [bandMessage, setBandMessage] = useState<string | null>(null);
  useEffect(() => {
    if (bandQuery.data) {
      setMinAmount(bandQuery.data.min_amount ?? "");
      setMaxAmount(bandQuery.data.max_amount ?? "");
    }
  }, [bandQuery.data]);

  const saveBand = useMutation({
    mutationFn: (payload: Partial<ImportSettings>) => saveImportSettings(payload),
    onSuccess: (fresh) => {
      setBandMessage("Amount band saved — the next import applies it.");
      setMinAmount(fresh.min_amount ?? "");
      setMaxAmount(fresh.max_amount ?? "");
      void queryClient.invalidateQueries({ queryKey: ["import-settings"] });
    },
    onError: (err) =>
      setBandMessage(err instanceof ApiError ? err.message : "Could not save the band."),
  });

  const connect = useMutation({
    mutationFn: () => connectGoogle(),
    onSuccess: ({ auth_url }) => {
      window.location.href = auth_url; // full-page redirect: Google needs it
    },
  });

  const disconnect = useMutation({
    mutationFn: () => disconnectGoogle(),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["google-status"] }),
  });

  const settings = useMutation({
    mutationFn: (payload: { use_initials?: boolean }) => saveGoogleSettings(payload),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["google-status"] }),
  });

  if (statusQuery.isLoading) return <div className="splash">Loading settings…</div>;
  const status = statusQuery.data;

  return (
    <section>
      <h1>Settings</h1>

      <div className="card">
        <h2>Google Calendar</h2>
        <p className="muted small">
          One-way sync: every session mirrors to your Google Calendar (room in the
          location, meeting link for online). Your Google busy times appear as soft
          "personal" blocks while booking — they warn, never block.
        </p>

        {banner && <p className={`banner-${banner.tone}`}>{banner.text}</p>}

        {!status?.configured && (
          <p className="banner-warn">
            Not configured yet: create a Google Cloud OAuth client (see README —
            "Google Calendar setup") and put GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET
            in your .env, then restart the stack.
          </p>
        )}

        {status?.configured && !status.connected && (
          <div className="btn-row">
            <button
              className="btn"
              onClick={() => connect.mutate()}
              disabled={connect.isPending}
            >
              {connect.isPending ? "Redirecting…" : "Connect Google Calendar"}
            </button>
            {connect.isError && (
              <span className="muted small">
                {connect.error instanceof ApiError ? connect.error.message : "Failed."}
              </span>
            )}
          </div>
        )}

        {status?.connected && (
          <>
            <dl className="detail-grid">
              <dt>Account</dt>
              <dd>{status.email}</dd>
              <dt>Calendar</dt>
              <dd>{status.calendar_id === "primary" ? "Primary calendar" : status.calendar_id}</dd>
              <dt>Last synced</dt>
              <dd>{formatDate(status.last_synced_at)}</dd>
            </dl>

            <label className="check" style={{ marginBottom: "var(--space-4)" }}>
              <input
                type="checkbox"
                checked={status.use_initials}
                onChange={(e) => settings.mutate({ use_initials: e.target.checked })}
              />
              Use client initials in Google event titles (privacy-friendly)
            </label>

            <div className="btn-row">
              <button
                className="btn-danger"
                onClick={() => {
                  if (window.confirm("Disconnect Google Calendar? Mirrored events stay in Google.")) {
                    disconnect.mutate();
                  }
                }}
                disabled={disconnect.isPending}
              >
                {disconnect.isPending ? "Disconnecting…" : "Disconnect"}
              </button>
            </div>
          </>
        )}
      </div>

      <div className="card">
        <h2>Statement import</h2>
        <p className="muted small">
          Optional amount band for bank-statement scans: credits outside the
          band are still imported (the record matches your bank statement) but
          land as ignored, so the review queue stays focused on
          practice-plausible amounts.
        </p>
        {bandMessage && <p className="banner-ok">{bandMessage}</p>}
        {saveBand.isError && !bandMessage && (
          <p className="banner-error">
            {saveBand.error instanceof ApiError ? saveBand.error.message : "Could not save."}
          </p>
        )}
        <div className="form-grid">
          <label className="field">
            <span>Minimum amount (blank = no floor)</span>
            <input
              value={minAmount}
              inputMode="decimal"
              placeholder="e.g. 500.00"
              onChange={(e) => setMinAmount(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Maximum amount (blank = no ceiling)</span>
            <input
              value={maxAmount}
              inputMode="decimal"
              placeholder="e.g. 5000.00"
              onChange={(e) => setMaxAmount(e.target.value)}
            />
          </label>
        </div>
        <div className="btn-row">
          <button
            className="btn-soft"
            onClick={() =>
              saveBand.mutate({
                min_amount: minAmount.trim() || null,
                max_amount: maxAmount.trim() || null,
              })
            }
            disabled={saveBand.isPending}
          >
            {saveBand.isPending ? "Saving…" : "Save amount band"}
          </button>
        </div>
      </div>

      <div className="card">
        <h2>Practice defaults</h2>
        <p className="muted">
          Timezone, currency, session buffers, and cancellation policy land here in
          Phase 7. Your practice already runs on defaults: Asia/Kolkata, INR, 10-minute
          cleanup buffer.
        </p>
      </div>
    </section>
  );
}
