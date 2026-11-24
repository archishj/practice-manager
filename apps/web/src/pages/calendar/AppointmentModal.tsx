import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError } from "../../api/client";
import {
  assignRoom,
  cancelAppointment,
  completeAppointment,
  confirmAppointment,
  forkSeries,
  noShowAppointment,
  type AppointmentEvent,
  type Resource,
} from "../../api/scheduling";
import { formatDate } from "../../utils/money";

interface Props {
  appointment: AppointmentEvent;
  rooms: Resource[];
  onClose: () => void;
  onChanged: () => void;
}

export default function AppointmentModal({ appointment, rooms, onClose, onChanged }: Props) {
  const [roomId, setRoomId] = useState<string>(
    appointment.room ? String(appointment.room.id) : "",
  );
  const [cancelMode, setCancelMode] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const mutationDefaults = {
    onSuccess: () => {
      onChanged();
      onClose();
    },
    onError: (err: unknown) =>
      setError(err instanceof ApiError ? err.message : "Could not reach the server."),
  };

  const confirm = useMutation({ mutationFn: () => confirmAppointment(appointment.id), ...mutationDefaults });
  const complete = useMutation({ mutationFn: () => completeAppointment(appointment.id), ...mutationDefaults });
  const noShow = useMutation({ mutationFn: () => noShowAppointment(appointment.id), ...mutationDefaults });
  const cancel = useMutation({
    mutationFn: () => cancelAppointment(appointment.id, reason),
    ...mutationDefaults,
  });
  const room = useMutation({
    mutationFn: () => assignRoom(appointment.id, roomId ? Number(roomId) : null),
    ...mutationDefaults,
  });
  const fork = useMutation({ mutationFn: () => forkSeries(appointment.id), ...mutationDefaults });

  const active = appointment.status === "SCHEDULED" || appointment.status === "CONFIRMED";
  const when = new Date(appointment.start_at);

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2>{appointment.client_name}</h2>
          <button className="icon-btn" onClick={onClose}>
            ×
          </button>
        </div>

        {error && <p className="banner-error">{error}</p>}

        <dl className="detail-grid">
          <dt>When</dt>
          <dd>
            {formatDate(appointment.start_at)} ·{" "}
            {when.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })} (
            {appointment.duration_min} min)
          </dd>
          <dt>Mode</dt>
          <dd>{appointment.mode === "ONLINE" ? "💻 Online" : "🚪 In person"}</dd>
          <dt>Status</dt>
          <dd>
            <span className={`pill pill-status-${appointment.status.toLowerCase()}`}>
              {appointment.status.replace("_", " ")}
            </span>
            {appointment.series_id ? (
              <span className="pill pill-muted">Recurring</span>
            ) : null}
          </dd>
          <dt>Room</dt>
          <dd>
            {appointment.mode === "ONLINE"
              ? "—"
              : appointment.room
                ? appointment.room.name
                : "⚠️ Room needed"}
          </dd>
          {appointment.mode === "ONLINE" && appointment.meeting_url ? (
            <>
              <dt>Link</dt>
              <dd>
                <a href={appointment.meeting_url} target="_blank" rel="noreferrer">
                  Open meeting
                </a>
              </dd>
            </>
          ) : null}
          {appointment.cancel_reason ? (
            <>
              <dt>Cancel reason</dt>
              <dd>{appointment.cancel_reason}</dd>
            </>
          ) : null}
        </dl>

        {active && appointment.mode === "OFFLINE" && (
          <div className="toolbar">
            <select value={roomId} onChange={(e) => setRoomId(e.target.value)}>
              <option value="">— no room —</option>
              {rooms.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
            <button className="btn-soft" onClick={() => room.mutate()} disabled={room.isPending}>
              {appointment.room ? "Change room" : "Book room"}
            </button>
            {appointment.room && (
              <button
                className="btn-ghost"
                onClick={() => {
                  setRoomId("");
                  room.mutate();
                }}
              >
                Free the room
              </button>
            )}
          </div>
        )}

        {cancelMode && active ? (
          <div className="toolbar">
            <input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Reason (recorded + audited)"
              autoFocus
            />
            <button
              className="btn btn-danger"
              onClick={() => cancel.mutate()}
              disabled={cancel.isPending || !reason.trim()}
            >
              Confirm cancellation
            </button>
            <button className="btn-ghost" onClick={() => setCancelMode(false)}>
              Back
            </button>
          </div>
        ) : (
          active && (
            <div className="btn-row">
              {appointment.status === "SCHEDULED" && (
                <button className="btn-soft" onClick={() => confirm.mutate()} disabled={confirm.isPending}>
                  Confirm
                </button>
              )}
              <button className="btn-soft" onClick={() => complete.mutate()} disabled={complete.isPending}>
                Complete
              </button>
              <button className="btn-soft" onClick={() => noShow.mutate()} disabled={noShow.isPending}>
                No-show
              </button>
              <button className="btn-danger" onClick={() => setCancelMode(true)}>
                Cancel…
              </button>
            </div>
          )
        )}

        {active && appointment.series_id && (
          <div className="btn-row">
            <button className="btn-ghost" onClick={() => fork.mutate()} disabled={fork.isPending}>
              Edit this and following → new series
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
