import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { useRef, useState } from "react";
import {
  archiveClient,
  documentDownloadUrl,
  fetchClient,
  fetchDocuments,
  unarchiveClient,
  updateClient,
  uploadDocument,
  type ClientPayload,
} from "../../api/clients";
import { formatBytes, formatDate } from "../../utils/money";
import ClientForm from "./ClientForm";

const KIND_LABELS: Record<string, string> = {
  INTAKE: "Intake form",
  CONSENT: "Consent / notice",
  OTHER: "Other",
};

export default function ClientDetail() {
  const { id } = useParams();
  const queryClient = useQueryClient();
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [kind, setKind] = useState<string>("CONSENT");
  const fileRef = useRef<HTMLInputElement>(null);

  const clientQuery = useQuery({
    queryKey: ["client", id],
    queryFn: () => fetchClient(id!),
  });
  const docsQuery = useQuery({
    queryKey: ["client-docs", id],
    queryFn: () => fetchDocuments(id!),
  });

  const update = useMutation({
    mutationFn: (payload: ClientPayload) => updateClient(id!, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["client", id] });
      queryClient.invalidateQueries({ queryKey: ["clients"] });
    },
  });

  const archive = useMutation({
    mutationFn: () =>
      clientQuery.data?.archived_at ? unarchiveClient(id!) : archiveClient(id!),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["client", id] });
      queryClient.invalidateQueries({ queryKey: ["clients"] });
    },
  });

  const upload = useMutation({
    mutationFn: () => {
      const file = fileRef.current?.files?.[0];
      if (!file) throw new Error("Choose a file first.");
      return uploadDocument(id!, file, kind);
    },
    onSuccess: () => {
      setUploadError(null);
      queryClient.invalidateQueries({ queryKey: ["client-docs", id] });
      if (fileRef.current) fileRef.current.value = "";
    },
    onError: (err: Error) => setUploadError(err.message),
  });

  if (clientQuery.isLoading) return <div className="splash">Loading client…</div>;
  if (clientQuery.isError || !clientQuery.data) {
    return (
      <section>
        <h1>Client not found</h1>
        <p className="muted">This client doesn't exist in this practice.</p>
      </section>
    );
  }

  const client = clientQuery.data;
  const documents = docsQuery.data ?? [];

  return (
    <section>
      <div className="page-head">
        <h1>
          {client.display_name || client.first_name}
          {client.archived_at && <span className="pill pill-muted">Archived</span>}
        </h1>
        <button className="btn-ghost" onClick={() => archive.mutate()}>
          {client.archived_at ? "Restore (unarchive)" : "Archive"}
        </button>
      </div>

      <div className="card">
        <h2>Profile</h2>
        <ClientForm
          initial={client}
          submitLabel="Save changes"
          onSubmit={(payload) => update.mutateAsync(payload)}
        />
        {update.isSuccess && <p className="muted small">Saved.</p>}
      </div>

      <div className="card">
        <h2>Documents</h2>
        <p className="muted small">
          Stored privately under UUID names — never publicly reachable. Every download is
          authenticated and audited.
        </p>

        <div className="toolbar">
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            {Object.entries(KIND_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <input ref={fileRef} type="file" aria-label="Choose file" />
          <button className="btn" onClick={() => upload.mutate()} disabled={upload.isPending}>
            {upload.isPending ? "Uploading…" : "Upload"}
          </button>
        </div>
        {uploadError && <p className="login-error">{uploadError}</p>}

        {documents.length === 0 ? (
          <p className="muted">No documents yet.</p>
        ) : (
          documents.map((doc) => (
            <div className="doc-row" key={doc.id}>
              <div>
                <span className="pill pill-info">{KIND_LABELS[doc.kind] ?? doc.kind}</span>{" "}
                <b>{doc.original_filename}</b>
                <div className="muted small">
                  {formatBytes(doc.size)} · uploaded {formatDate(doc.uploaded_at)}
                </div>
              </div>
              <a className="btn-ghost" href={documentDownloadUrl(id!, doc.id)}>
                Download
              </a>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
