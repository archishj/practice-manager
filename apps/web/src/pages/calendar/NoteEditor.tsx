import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import {
  addAddendum,
  createNote,
  fetchNote,
  signNote,
  updateNote,
  type NoteTemplate,
  type SessionNote,
} from "../../api/notes";

interface Props {
  appointmentId: number;
  onClose: () => void;
}

/** The four SOAP sections stored as one JSON blob inside the encrypted content. */
interface SoapSections {
  s: string;
  o: string;
  a: string;
  p: string;
}

const EMPTY_SOAP: SoapSections = { s: "", o: "", a: "", p: "" };
const SOAP_LABELS: { key: keyof SoapSections; label: string }[] = [
  { key: "s", label: "Subjective" },
  { key: "o", label: "Objective" },
  { key: "a", label: "Assessment" },
  { key: "p", label: "Plan" },
];

function parseContent(template: NoteTemplate, content: string): SoapSections & { freeText: string } {
  if (template === "FREEFORM") {
    return { ...EMPTY_SOAP, freeText: content };
  }
  try {
    const parsed = JSON.parse(content) as Partial<SoapSections>;
    if (parsed && typeof parsed === "object") {
      return {
        s: typeof parsed.s === "string" ? parsed.s : "",
        o: typeof parsed.o === "string" ? parsed.o : "",
        a: typeof parsed.a === "string" ? parsed.a : "",
        p: typeof parsed.p === "string" ? parsed.p : "",
        freeText: "",
      };
    }
  } catch {
    // not JSON (or blank at creation) — fall through
  }
  // Unparseable SOAP content: keep the raw text visible rather than dropping it
  return { ...EMPTY_SOAP, freeText: content };
}

function serialize(template: NoteTemplate, soap: SoapSections, freeText: string): string {
  if (template === "FREEFORM") return freeText;
  return JSON.stringify(soap);
}

function soapToText(soap: SoapSections): string {
  return SOAP_LABELS.map(({ key, label }) =>
    soap[key].trim() ? `${label}:\n${soap[key].trim()}` : "",
  )
    .filter(Boolean)
    .join("\n\n");
}

type SaveState = "idle" | "saving" | "saved" | "error";

export default function NoteEditor({ appointmentId, onClose }: Props) {
  const [note, setNote] = useState<SessionNote | null>(null);
  const [noNote, setNoNote] = useState(false);
  const [template, setTemplate] = useState<NoteTemplate>("SOAP");
  const [soap, setSoap] = useState<SoapSections>(EMPTY_SOAP);
  const [freeText, setFreeText] = useState("");
  const [saveState, setSaveState] = useState<SaveState>("idle");
  const [conflict, setConflict] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [addendumText, setAddendumText] = useState("");

  const lastSerialized = useRef("");
  const saveInFlight = useRef(false);

  const noteQuery = useQuery({
    queryKey: ["note", appointmentId],
    queryFn: () => fetchNote(appointmentId),
    retry: false,
  });

  // Hydrate the editor whenever fresh note data arrives (load / reload / sign)
  useEffect(() => {
    if (noteQuery.data) {
      const data = noteQuery.data;
      setNoNote(false);
      setNote(data);
      setTemplate(data.template);
      const parsed = parseContent(data.template, data.content ?? "");
      setSoap(parsed);
      setFreeText(parsed.freeText);
      lastSerialized.current = serialize(data.template, parsed, parsed.freeText);
      setConflict(false);
    } else if (
      noteQuery.isError &&
      noteQuery.error instanceof ApiError &&
      noteQuery.error.status === 404
    ) {
      setNoNote(true);
    }
  }, [noteQuery.data, noteQuery.isError, noteQuery.error]);

  const dirty = (content: string) => content !== lastSerialized.current;

  // Draft autosave: debounce edits, PATCH with the expected version, and stop
  // the moment another window has moved the note forward (409 → reload flow)
  useEffect(() => {
    if (!note || note.status !== "DRAFT" || conflict || saveInFlight.current) return;
    const content = serialize(template, soap, freeText);
    if (!dirty(content)) return;

    const timer = setTimeout(async () => {
      saveInFlight.current = true;
      setSaveState("saving");
      try {
        const fresh = await updateNote(note.id, { version: note.version, content, template });
        lastSerialized.current = content;
        setNote((prev) =>
          prev ? { ...prev, version: fresh.version, updated_at: fresh.updated_at } : fresh,
        );
        setSaveState("saved");
      } catch (err) {
        if (err instanceof ApiError && err.status === 409) {
          setConflict(true); // edited elsewhere — only a reload resolves this
        } else {
          setSaveState("error");
          setActionError(err instanceof ApiError ? err.message : "Could not reach the server.");
        }
      } finally {
        saveInFlight.current = false;
      }
    }, 1000);
    return () => clearTimeout(timer);
  }, [note, template, soap, freeText, conflict]);

  const create = useMutation({
    mutationFn: () =>
      createNote(appointmentId, { template, content: serialize(template, soap, freeText) }),
    onSuccess: (fresh) => {
      setNote(fresh);
      lastSerialized.current = serialize(fresh.template, soap, freeText);
      setSaveState("saved");
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? err.message : "Could not reach the server."),
  });

  // Signing flushes unsaved edits first so the locked content is complete
  async function sign() {
    if (!note) return;
    if (
      !window.confirm(
        "Signing permanently locks this note. Later corrections are added as addenda. Sign?",
      )
    ) {
      return;
    }
    setActionError(null);
    try {
      if (dirty(serialize(template, soap, freeText))) {
        const fresh = await updateNote(note.id, {
          version: note.version,
          content: serialize(template, soap, freeText),
          template,
        });
        lastSerialized.current = serialize(template, soap, freeText);
        const signed = await signNote(fresh.id);
        setNote(signed);
      } else {
        const signed = await signNote(note.id);
        setNote(signed);
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setConflict(true);
      } else {
        setActionError(err instanceof ApiError ? err.message : "Could not reach the server.");
      }
    }
  }

  const addendum = useMutation({
    mutationFn: () => addAddendum(note!.id, addendumText.trim()),
    onSuccess: (fresh) => {
      setNote(fresh);
      setAddendumText("");
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? err.message : "Could not reach the server."),
  });

  // Template switch converts the field content instead of dropping it
  function switchTemplate(target: NoteTemplate) {
    if (target === template) return;
    if (target === "FREEFORM") {
      setFreeText(soapToText(soap));
      setSoap(EMPTY_SOAP);
    } else {
      setSoap({ ...EMPTY_SOAP, s: freeText });
      setFreeText("");
    }
    setTemplate(target);
  }

  const editable = note?.status === "DRAFT" && !conflict;
  const savedAt = note ? new Date(note.updated_at).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "";

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal note-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2>Session note</h2>
          <div className="note-head-status">
            {note && (
              <span className={`pill ${note.status === "DRAFT" ? "pill-warn" : "pill-ok"}`}>
                {note.status === "DRAFT" ? "Draft" : "Signed"}
              </span>
            )}
            {saveState === "saving" && <span className="muted small">saving…</span>}
            {saveState === "saved" && note?.status === "DRAFT" && (
              <span className="muted small">saved {savedAt}</span>
            )}
            <button className="icon-btn" onClick={onClose}>
              ×
            </button>
          </div>
        </div>

        {conflict && (
          <div className="banner-error">
            This note was changed in another window — your copy is stale.
            <button
              className="btn-ghost"
              onClick={() => {
                setConflict(false);
                noteQuery.refetch();
              }}
            >
              Reload note
            </button>
          </div>
        )}
        {actionError && <p className="banner-error">{actionError}</p>}

        {noteQuery.isLoading && <p className="muted">Loading…</p>}

        {noteQuery.isError &&
          !(noteQuery.error instanceof ApiError && noteQuery.error.status === 404) && (
            <p className="banner-error">
              {noteQuery.error instanceof ApiError
                ? noteQuery.error.message
                : "Could not load the note."}
            </p>
          )}

        {(noNote || note) && (
          <>
            {/* Template picker — locked once signed */}
            <div className="consent-row">
              <div className="seg">
                <button
                  type="button"
                  className={template === "SOAP" ? "active" : ""}
                  onClick={() => switchTemplate("SOAP")}
                  disabled={note?.status === "SIGNED"}
                >
                  SOAP
                </button>
                <button
                  type="button"
                  className={template === "FREEFORM" ? "active" : ""}
                  onClick={() => switchTemplate("FREEFORM")}
                  disabled={note?.status === "SIGNED"}
                >
                  Free-form
                </button>
              </div>
            </div>

            {template === "SOAP" ? (
              <div className="note-soap">
                {SOAP_LABELS.map(({ key, label }) => (
                  <label className="field" key={key}>
                    <span>{label}</span>
                    {editable ? (
                      <textarea
                        rows={key === "s" || key === "a" ? 4 : 2}
                        value={soap[key]}
                        onChange={(e) => setSoap((prev) => ({ ...prev, [key]: e.target.value }))}
                      />
                    ) : (
                      <p className="note-read">{soap[key] || "—"}</p>
                    )}
                  </label>
                ))}
                {note?.status === "SIGNED" && !soap.s && !soap.o && !soap.a && !soap.p && freeText && (
                  <p className="note-read">{freeText}</p>
                )}
              </div>
            ) : (
              <label className="field">
                <span>Note</span>
                {editable ? (
                  <textarea
                    className="note-freeform"
                    rows={10}
                    value={freeText}
                    onChange={(e) => setFreeText(e.target.value)}
                  />
                ) : (
                  <p className="note-read">{freeText || "—"}</p>
                )}
              </label>
            )}

            {noNote && (
              <div className="btn-row">
                <button
                  className="btn"
                  onClick={() => create.mutate()}
                  disabled={create.isPending}
                >
                  {create.isPending ? "Creating…" : "Create draft"}
                </button>
                <span className="muted small">Drafts autosave as you type.</span>
              </div>
            )}

            {note?.status === "DRAFT" && !noNote && (
              <div className="btn-row">
                <button className="btn" onClick={sign} disabled={conflict}>
                  Sign &amp; lock
                </button>
                <span className="muted small">
                  Signing makes the note immutable; fix-ups become addenda.
                </span>
              </div>
            )}

            {note?.status === "SIGNED" && (
              <div className="note-signed-meta">
                Signed by {note.signed_by_name || note.author_name}
                {note.signed_at
                  ? ` on ${new Date(note.signed_at).toLocaleString(undefined, {
                      dateStyle: "medium",
                      timeStyle: "short",
                    })}`
                  : ""}
              </div>
            )}

            {note?.status === "SIGNED" && (
              <div className="note-addenda">
                <h3>Addenda</h3>
                {(note.addenda ?? []).length === 0 && (
                  <p className="muted small">No corrections recorded.</p>
                )}
                {(note.addenda ?? []).map((a) => (
                  <div className="note-addendum" key={a.id}>
                    <div className="note-addendum-head">
                      <strong>{a.author_name}</strong>
                      <span className="muted small">
                        {new Date(a.created_at).toLocaleString(undefined, {
                          dateStyle: "medium",
                          timeStyle: "short",
                        })}
                      </span>
                    </div>
                    <p className="note-read">{a.content}</p>
                  </div>
                ))}
                <div className="note-addendum-compose">
                  <textarea
                    rows={2}
                    placeholder="Add a correction (appended beneath the signed note)…"
                    value={addendumText}
                    onChange={(e) => setAddendumText(e.target.value)}
                  />
                  <button
                    className="btn-soft"
                    onClick={() => addendum.mutate()}
                    disabled={addendum.isPending || !addendumText.trim()}
                  >
                    {addendum.isPending ? "Adding…" : "Add addendum"}
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
