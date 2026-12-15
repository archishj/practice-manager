import FullCalendar from "@fullcalendar/react";
import dayGridPlugin from "@fullcalendar/daygrid";
import interactionPlugin from "@fullcalendar/interaction";
import timeGridPlugin from "@fullcalendar/timegrid";
import type { EventDropArg, EventInput } from "@fullcalendar/core";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { fetchMe } from "../../api/auth";
import { fetchBusy, getGoogleStatus, type BusyInterval } from "../../api/google";
import {
  listAppointments,
  listResources,
  updateAppointment,
  type AppointmentEvent,
} from "../../api/scheduling";
import AppointmentModal from "./AppointmentModal";
import BookingDialog from "./BookingDialog";

function toFcEvent(a: AppointmentEvent): EventInput {
  const roomPart =
    a.mode === "ONLINE" ? "💻 online" : a.room ? `🚪 ${a.room.name}` : "⚠️ room needed";
  return {
    id: String(a.id),
    title: `${a.client_name} · ${roomPart}`,
    // Date objects: absolute instants, displayed in the viewer's local time
    // (the practice runs in IST; the practitioner's browser is the viewer).
    start: new Date(a.start_at),
    end: new Date(a.end_at),
    classNames: [`ev-${a.status.toLowerCase()}`],
    extendedProps: { appointment: a },
  };
}

export default function CalendarPage() {
  const calendarRef = useRef<FullCalendar>(null);
  const [bookingStart, setBookingStart] = useState<Date | null>(null);
  const [selected, setSelected] = useState<AppointmentEvent | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [searchParams] = useSearchParams();

  const meQuery = useQuery({ queryKey: ["me"], queryFn: fetchMe, staleTime: 60_000 });
  const roomsQuery = useQuery({
    queryKey: ["rooms"],
    queryFn: () => listResources("ROOM"),
  });
  const googleStatusQuery = useQuery({
    queryKey: ["google-status"],
    queryFn: () => getGoogleStatus(),
    staleTime: 60_000,
  });

  // Deep link: /calendar?date=YYYY-MM-DD opens on that exact day
  // (the Today page's "Book a room" card uses this).
  const deepLinkDate = searchParams.get("date");
  const ready = meQuery.data !== undefined;
  useEffect(() => {
    if (ready && deepLinkDate) {
      const api = calendarRef.current?.getApi();
      api?.gotoDate(deepLinkDate);
    }
  }, [ready, deepLinkDate]);

  const refresh = () => calendarRef.current?.getApi().refetchEvents();

  // Mount the calendar only once `me` is resolved (auth context needed for
  // the toolbar defaults). FC displays in the viewer's local time — for the
  // solo practitioner that is the practice timezone.
  if (!meQuery.data) {
    return <div className="splash">Loading calendar…</div>;
  }

  function handleDrop(info: EventDropArg) {
    const appointment = info.event.extendedProps.appointment as AppointmentEvent;
    const startAt = info.event.start?.toISOString();
    if (!startAt) return;
    updateAppointment(appointment.id, { start_at: startAt })
      .then(refresh)
      .catch((err: unknown) => {
        info.revert();
        setError(
          err instanceof ApiError
            ? "Couldn't move the session — the slot was taken."
            : "Couldn't reach the server.",
        );
      });
  }

  return (
    <section>
      <div className="page-head">
        <h1>Calendar</h1>
        <div className="btn-row">
          {googleStatusQuery.data?.connected && googleStatusQuery.data.calendar_url && (
            <a
              className="btn-ghost"
              href={googleStatusQuery.data.calendar_url}
              target="_blank"
              rel="noreferrer"
            >
              Open in Google Calendar ↗
            </a>
          )}
          <button
            className="btn"
            onClick={() => {
              const next = new Date();
              next.setMinutes(0, 0, 0);
              next.setHours(next.getHours() + 1);
              setBookingStart(next);
            }}
          >
            New session
          </button>
        </div>
      </div>

      {error && (
        <p className="banner-error" onClick={() => setError(null)}>
          {error} <span className="muted small">(click to dismiss)</span>
        </p>
      )}

      <div className="calendar-wrap card">
        <FullCalendar
          ref={calendarRef}
          plugins={[timeGridPlugin, dayGridPlugin, interactionPlugin]}
          initialView="timeGridWeek"
          headerToolbar={{ left: "prev,next today", center: "title", right: "timeGridWeek,timeGridDay" }}
          allDaySlot={false}
          nowIndicator
          slotMinTime="07:00"
          slotMaxTime="22:00"
          height="78vh"
          selectable
          select={(info) => {
            if (!info.allDay) setBookingStart(info.start);
            calendarRef.current?.getApi().unselect();
          }}
          editable
          events={(fetchInfo, success, failure) => {
            // appointments + Google busy overlay (soft "personal" blocks —
            // times only, never titles; warn on overlap, never block)
            Promise.all([
              listAppointments(fetchInfo.startStr, fetchInfo.endStr),
              fetchBusy(fetchInfo.startStr, fetchInfo.endStr).catch(() => [] as BusyInterval[]),
            ])
              .then(([appointments, busy]) =>
                success([
                  ...appointments.map(toFcEvent),
                  ...busy.map((b) => ({
                    id: `busy-${b.start}`,
                    groupId: "google-busy",
                    start: b.start,
                    end: b.end,
                    display: "background" as const,
                    classNames: ["ev-busy"],
                    // prevent clicks from removing the block
                    overlap: true,
                  })),
                ]),
              )
              .catch(failure);
          }}
          eventClick={(info) => {
            // Google busy blocks are non-interactive — swallow the click
            if (info.event.groupId === "google-busy") {
              info.jsEvent.preventDefault();
              return;
            }
            setSelected(info.event.extendedProps.appointment as AppointmentEvent);
            info.jsEvent.preventDefault();
          }}
          eventDrop={(info) => {
            // busy blocks can't be dragged
            if (info.event.groupId === "google-busy") {
              info.revert();
              return;
            }
            handleDrop(info);
          }}
        />
      </div>

      {googleStatusQuery.data?.connected && (
        <p className="muted small">
          <span className="legend-swatch">▨</span> Hatched blocks are personal time from your
          Google calendar — busy times only; event titles never leave Google. Booking over
          them asks for confirmation but never blocks.
        </p>
      )}

      {bookingStart && (
        <BookingDialog
          defaultStart={bookingStart}
          rooms={roomsQuery.data ?? []}
          onClose={() => setBookingStart(null)}
          onSaved={() => {
            setBookingStart(null);
            refresh();
          }}
        />
      )}

      {selected && (
        <AppointmentModal
          appointment={selected}
          rooms={roomsQuery.data ?? []}
          onClose={() => setSelected(null)}
          onChanged={() => {
            refresh();
          }}
        />
      )}
    </section>
  );
}
