import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { Client } from "../../api/clients";
import { listNotes, listNotesNeeded, type NoteListEntry } from "../../api/notes";
import type { AppointmentEvent } from "../../api/scheduling";
import ClientSearchSelect from "../../components/ClientSearchSelect";
import NoteEditor from "../calendar/NoteEditor";

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

function day(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" });
}

/**
 * The Session Notes tab (Phase 4): a worklist of what to write next, then
 * the practice's drafts and signed notes. Opening anything reuses the same
 * NoteEditor as the calendar — content is only ever read through that
 * audited, appointment-scoped flow, never listed here.
 */
export default function NotesPage() {
  const queryClient = useQueryClient();
  const [openApptId, setOpenApptId] = useState<number | null>(null);
  const [clientFilter, setClientFilter] = useState<Client | null>(null);
  const filterId = clientFilter?.id;

  const neededQuery = useQuery({
    queryKey: ["notes-needed", filterId],
    queryFn: () => listNotesNeeded(filterId),
  });
  const notesQuery = useQuery({
    queryKey: ["notes-list", filterId],
    queryFn: () => listNotes(filterId),
  });

  const needed = neededQuery.data ?? [];
  const notes = notesQuery.data ?? [];
  const drafts = notes.filter((n) => n.status === "DRAFT");
  const signed = notes.filter((n) => n.status === "SIGNED");
  const filterName = clientFilter ? clientFilter.display_name || clientFilter.first_name : null;

  function closeEditor() {
    setOpenApptId(null);
    // whatever the editor just wrote should be reflected in the lists
    void queryClient.invalidateQueries({ queryKey: ["notes-needed"] });
    void queryClient.invalidateQueries({ queryKey: ["notes-list"] });
  }

  return (
    <section>
      <h1>Session notes</h1>
      <p className="muted">
        One encrypted note per session. Signing locks it permanently — later
        corrections arrive as addenda beneath the note.
      </p>

      {/* Client filter: search any client (archived included) to see only
          their sessions across all three lists below */}
      <div className="toolbar">
        <div className="picker-wrap">
          <ClientSearchSelect
            includeArchived={true}
            onSelect={(c) => setClientFilter(c)}
          />
        </div>
        {filterName && (
          <span className="muted small">
            Showing only {filterName}&rsquo;s notes
          </span>
        )}
      </div>

      <div className="card">
        <h2>📝 Sessions needing a note ({needed.length})</h2>
        {neededQuery.isLoading && <p className="muted">Loading…</p>}
        {neededQuery.isError && <p className="muted">Could not load the worklist.</p>}
        {!neededQuery.isLoading && !neededQuery.isError && needed.length === 0 && (
          <p className="muted small">
            {filterName
              ? `Nothing pending for ${filterName} — every completed session has a note.`
              : "Nothing pending — every completed session already has a note."}
          </p>
        )}
        {needed.map((a: AppointmentEvent) => (
          <div className="doc-row" key={a.id}>
            <div>
              <b>{a.client_name}</b>
              <div className="muted small">
                {when(a.start_at)} · {a.duration_min} min
              </div>
            </div>
            <button className="btn-soft" onClick={() => setOpenApptId(a.id)}>
              Write note
            </button>
          </div>
        ))}
      </div>

      <div className="card">
        <h2>✍️ Drafts ({drafts.length})</h2>
        {notesQuery.data !== undefined && drafts.length === 0 && (
          <p className="muted small">
            {filterName ? `No open drafts for ${filterName}.` : "No open drafts."}
          </p>
        )}
        {drafts.map((n: NoteListEntry) => (
          <div className="doc-row" key={n.id}>
            <div>
              <b>{n.client_name}</b>
              <div className="muted small">
                Session {day(n.appointment_start_at)} · edited {when(n.updated_at)}
              </div>
            </div>
            <button className="btn-soft" onClick={() => setOpenApptId(n.appointment_id)}>
              Open draft
            </button>
          </div>
        ))}
      </div>

      <div className="card">
        <h2>🔒 Signed notes ({signed.length})</h2>
        {notesQuery.data !== undefined && signed.length === 0 && (
          <p className="muted small">
            {filterName ? `No signed notes for ${filterName} yet.` : "No signed notes yet."}
          </p>
        )}
        {signed.map((n: NoteListEntry) => (
          <div className="doc-row" key={n.id}>
            <div>
              <b>{n.client_name}</b>
              <div className="muted small">
                Session {day(n.appointment_start_at)} · signed {when(n.updated_at)}
                {n.addendum_count > 0
                  ? ` · ${n.addendum_count} addendum${n.addendum_count > 1 ? "s" : ""}`
                  : ""}
              </div>
            </div>
            <button className="btn-soft" onClick={() => setOpenApptId(n.appointment_id)}>
              Open
            </button>
          </div>
        ))}
      </div>

      {openApptId !== null && (
        <NoteEditor appointmentId={openApptId} onClose={closeEditor} />
      )}
    </section>
  );
}
