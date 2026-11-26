import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import { listClients } from "../../api/clients";
import { fetchBusy, type BusyInterval } from "../../api/google";
import {
  createAppointment,
  type BookingPayload,
  type Resource,
} from "../../api/scheduling";

const DURATIONS = [30, 45, 50, 60, 75, 90];

interface Props {
  defaultStart: Date;
  rooms: Resource[];
  onClose: () => void;
  onSaved: () => void;
}

export default function BookingDialog({ defaultStart, rooms, onClose, onSaved }: Props) {
  const [clientId, setClientId] = useState("");
  const [mode, setMode] = useState<"ONLINE" | "OFFLINE">("OFFLINE");
  const [date, setDate] = useState(defaultStart.toISOString().slice(0, 10));
  const [time, setTime] = useState(
    `${String(defaultStart.getHours()).padStart(2, "0")}:${String(defaultStart.getMinutes()).padStart(2, "0")}`,
  );
  const [duration, setDuration] = useState(50);
  const [roomId, setRoomId] = useState<string>("");
  const [repeat, setRepeat] = useState(false);
  const [meetingUrl, setMeetingUrl] = useState("");
  const [error, setError] = useState<string | null>(null);

  const clientsQuery = useQuery({
    queryKey: ["clients", "booking"],
    queryFn: () => listClients("", ""),
  });

  useEffect(() => {
    const list = clientsQuery.data;
    if (!clientId && list && list.length > 0) {
      setClientId(String(list[0].id));
    }
  }, [clientsQuery.data, clientId]);

  const create = useMutation({
    mutationFn: (payload: BookingPayload) => createAppointment(payload),
    onSuccess: onSaved,
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const start = new Date(`${date}T${time}`);
    if (Number.isNaN(start.getTime())) {
      setError("Pick a valid date and time.");
      return;
    }
    const end = new Date(start.getTime() + duration * 60_000);
    const payload: BookingPayload = {
      client_id: Number(clientId),
      mode,
      start_at: start.toISOString(),
      duration_min: duration,
    };
    if (mode === "ONLINE" && meetingUrl.trim()) payload.meeting_url = meetingUrl.trim();
    if (mode === "OFFLINE" && roomId) payload.room_id = Number(roomId);
    if (repeat) {
      payload.recurrence = {
        byweekday: [(start.getDay() + 6) % 7], // JS Sun=0 → Mon-based 0..6
        count: 26,
      };
    }
    // Google busy overlay: soft warning on overlap — never a hard block
    fetchBusy(start.toISOString(), end.toISOString())
      .catch(() => [] as BusyInterval[])
      .then((busy) => {
        const overlaps = busy.some(
          (b) => new Date(b.end) > start && new Date(b.start) < end,
        );
        if (overlaps && !window.confirm("This overlaps personal time on your Google calendar. Book anyway?")) {
          return;
        }
        create.mutate(payload);
      });
  }

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2>Book a session</h2>
          <button className="icon-btn" onClick={onClose}>
            ×
          </button>
        </div>

        {error && <p className="banner-error">{error}</p>}
        {create.isError && !error && (
          <p className="banner-error">
            {create.error instanceof ApiError
              ? create.error.message
              : "Could not reach the server."}
          </p>
        )}

        <form onSubmit={submit}>
          <label className="field">
            <span>Client</span>
            <select value={clientId} onChange={(e) => setClientId(e.target.value)} required>
              <option value="" disabled>
                Choose a client…
              </option>
              {(clientsQuery.data ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.display_name || c.first_name}
                </option>
              ))}
            </select>
          </label>

          <div className="consent-row">
            <div className="seg">
              <button
                type="button"
                className={mode === "OFFLINE" ? "active" : ""}
                onClick={() => setMode("OFFLINE")}
              >
                🚪 In person
              </button>
              <button
                type="button"
                className={mode === "ONLINE" ? "active" : ""}
                onClick={() => setMode("ONLINE")}
              >
                💻 Online
              </button>
            </div>
          </div>

          <div className="form-grid">
            <label className="field">
              <span>Date</span>
              <input type="date" value={date} onChange={(e) => setDate(e.target.value)} required />
            </label>
            <label className="field">
              <span>Time</span>
              <input type="time" value={time} onChange={(e) => setTime(e.target.value)} required />
            </label>
            <label className="field">
              <span>Duration (min)</span>
              <select value={duration} onChange={(e) => setDuration(Number(e.target.value))}>
                {DURATIONS.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </label>
            {mode === "OFFLINE" ? (
              <label className="field">
                <span>Room (assign later if unsure)</span>
                <select value={roomId} onChange={(e) => setRoomId(e.target.value)}>
                  <option value="">— assign later —</option>
                  {rooms.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <label className="field">
                <span>Meeting link</span>
                <input
                  value={meetingUrl}
                  onChange={(e) => setMeetingUrl(e.target.value)}
                  placeholder="https://meet.google.com/…"
                />
              </label>
            )}
          </div>

          <label className="check">
            <input type="checkbox" checked={repeat} onChange={(e) => setRepeat(e.target.checked)} />
            Repeat weekly on this weekday (26 sessions)
          </label>

          <div className="btn-row">
            <button type="button" className="btn-ghost" onClick={onClose}>
              Cancel
            </button>
            <button className="btn" disabled={create.isPending || !clientId}>
              {create.isPending ? "Booking…" : "Book session"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
