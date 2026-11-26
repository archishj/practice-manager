import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { ApiError } from "../../api/client";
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
