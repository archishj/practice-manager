import { useMutation } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ApiError } from "../../api/client";
import {
  assignRoom,
  cancelAppointment,
  completeAppointment,
  confirmAppointment,
  forkSeries,
  noShowAppointment,
  reopenAppointment,
  updateAppointment,
  type AppointmentEvent,
  type Resource,
} from "../../api/scheduling";
import { formatDate } from "../../utils/money";
import NoteEditor from "./NoteEditor";

interface Props {
  appointment: AppointmentEvent;
  rooms: Resource[];
  onClose: () => void;
  onChanged: () => void;
}

export default function AppointmentModal({ appointment, rooms, onClose, onChanged }: Props) {
  // Local copy: mode/link edits update this in place (no jarring close/reopen)
  const [current, setCurrent] = useState(appointment);
  useEffect(() => setCurrent(appointment), [appointment]);

  const [roomId, setRoomId] = useState<string>(appointment.room ? String(appointment.room.id) : "");
  const [cancelMode, setCancelMode] = useState(false);
  const [reason, setReason] = useState("");
  const [meetingUrl, setMeetingUrl] = useState(appointment.meeting_url);
  const [roomNote, setRoomNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showNote, setShowNote] = useState(false);

  const active = current.status === "SCHEDULED" || current.status === "CONFIRMED";
  const when = new Date(current.start_at);

  const friendlyError = (err: unknown) =>
    setError(err instanceof ApiError ? err.message : "Could not reach the server.");

  // Status/room/fork actions: apply → refresh calendar → close
  const mutationDefaults = {
    onSuccess: () => {
      onChanged();
      onClose();
    },
    onError: friendlyError,
  };

  const confirm = useMutation({ mutationFn: () => confirmAppointment(current.id), ...mutationDefaults });
  const complete = useMutation({ mutationFn: () => completeAppointment(current.id), ...mutationDefaults });
  const noShow = useMutation({ mutationFn: () => noShowAppointment(current.id), ...mutationDefaults });
  const cancel = useMutation({
    mutationFn: () => cancelAppointment(current.id, reason),
    ...mutationDefaults,
  });
  const room = useMutation({
    mutationFn: () => assignRoom(current.id, roomId ? Number(roomId) : null),
    ...mutationDefaults,
  });
  const fork = useMutation({ mutationFn: () => forkSeries(current.id), ...mutationDefaults });

  // Reopen a canceled/no-show/completed session: updates in place so the
  // room outcome (re-booked or taken meanwhile) is visible immediately.
  const reopen = useMutation({
    mutationFn: () => reopenAppointment(current.id),
    onSuccess: (fresh) => {
      setError(null);
      setRoomNote(fresh.room_note ?? null);
      setCurrent(fresh);
      onChanged();
    },
    onError: friendlyError,
  });

  // Mode + meeting link: apply → update in place (modal stays open)
  const mode = useMutation({
    mutationFn: (target: "ONLINE" | "OFFLINE") => updateAppointment(current.id, { mode: target }),
    onSuccess: (fresh) => {
      setError(null);
      setCurrent(fresh);
      onChanged();
    },
    onError: friendlyError,
  });
  const link = useMutation({
    mutationFn: () => updateAppointment(current.id, { meeting_url: meetingUrl.trim() }),
    onSuccess: (fresh) => {
      setError(null);
      setCurrent(fresh);
      onChanged();
    },
    onError: friendlyError,
  });

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2>{current.client_name}</h2>
          <button className="icon-btn" onClick={onClose}>
            ×
          </button>
        </div>

        {error && <p className="banner-error">{error}</p>}

        <dl className="detail-grid">
          <dt>When</dt>
          <dd>
            {formatDate(current.start_at)} ·{" "}
            {when.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })} (
            {current.duration_min} min)
          </dd>
          <dt>Status</dt>
          <dd>
            <span className={`pill pill-status-${current.status.toLowerCase()}`}>
              {current.status.replace("_", " ")}
            </span>
            {current.series_id ? <span className="pill pill-muted">Recurring</span> : null}
          </dd>
          <dt>Room</dt>
          <dd>
            {current.mode === "ONLINE"
              ? "—"
              : current.room
                ? current.room.name
                : "⚠️ Room needed"}
          </dd>
          {current.cancel_reason ? (
            <>
              <dt>Cancel reason</dt>
              <dd>{current.cancel_reason}</dd>
            </>
          ) : null}
        </dl>

        {active && (
          <>
            {/* Delivery mode — switching to online frees a booked room;
                switching back to in-person makes it roomPending again */}
            <div className="toolbar">
              <div className="seg">
                <button
                  type="button"
                  className={current.mode === "OFFLINE" ? "active" : ""}
                  onClick={() => current.mode !== "OFFLINE" && mode.mutate("OFFLINE")}
                  disabled={mode.isPending}
                >
                  🚪 In person
                </button>
                <button
                  type="button"
                  className={current.mode === "ONLINE" ? "active" : ""}
                  onClick={() => current.mode !== "ONLINE" && mode.mutate("ONLINE")}
                  disabled={mode.isPending}
                >
                  💻 Online
                </button>
              </div>
              {mode.isPending && <span className="muted small">switching…</span>}
            </div>

            {current.mode === "ONLINE" && (
              <div className="toolbar">
                <input
                  value={meetingUrl}
                  onChange={(e) => setMeetingUrl(e.target.value)}
                  placeholder="https://meet.google.com/…"
                />
                <button className="btn-soft" onClick={() => link.mutate()} disabled={link.isPending}>
                  {link.isPending ? "Saving…" : "Save link"}
                </button>
              </div>
            )}

            {current.mode === "OFFLINE" && (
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
                  {current.room ? "Change room" : "Book room"}
                </button>
                {current.room && (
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
          </>
        )}

        {roomNote && <p className="muted small">{roomNote}</p>}

        {/* Session notes (Phase 4) — available whatever the session's status:
            drafts usually follow a completed session, but notes may be started
            earlier and are kept for canceled/no-show sessions too */}
        <div className="btn-row">
          <button className="btn-soft" onClick={() => setShowNote(true)}>
            📝 Session note
          </button>
        </div>

        {showNote && (
          <NoteEditor appointmentId={current.id} onClose={() => setShowNote(false)} />
        )}

        {current.mode === "ONLINE" && current.meeting_url && (
          <p className="muted small">
            Meeting link:{" "}
            <a href={current.meeting_url} target="_blank" rel="noreferrer">
              {current.meeting_url}
            </a>
          </p>
        )}

        {!active && (
          <div className="btn-row">
            <button
              className="btn-soft"
              onClick={() => reopen.mutate()}
              disabled={reopen.isPending}
            >
              {reopen.isPending ? "Reopening…" : "Reopen (back to scheduled)"}
            </button>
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
              {current.status === "SCHEDULED" && (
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

        {active && current.series_id && (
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
