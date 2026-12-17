import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { ApiError } from "../../api/client";
import {
  createFolder,
  createLinkItem,
  deleteFolder,
  deleteItem,
  libraryFileUrl,
  listFolders,
  listItems,
  renameFolder,
  uploadPdfItem,
  type LibraryFolder,
  type LibraryItem,
} from "../../api/library";
import { formatBytes, formatDate } from "../../utils/money";

function friendly(err: unknown): string {
  return err instanceof ApiError ? err.message : "Could not reach the server.";
}

/**
 * The practice library: topic folders with uploaded PDFs and video links.
 * Flat folders by design; PDFs open inline through the authenticated
 * streaming view, links open in a new tab.
 */
export default function LibraryPage() {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [newFolder, setNewFolder] = useState("");
  const [linkTitle, setLinkTitle] = useState("");
  const [linkUrl, setLinkUrl] = useState("");
  const [pdfTitle, setPdfTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const foldersQuery = useQuery({ queryKey: ["library-folders"], queryFn: listFolders });
  const folders = foldersQuery.data ?? [];
  const selected = folders.find((f) => f.id === selectedId) ?? null;

  const itemsQuery = useQuery({
    queryKey: ["library-items", selectedId],
    queryFn: () => listItems(selectedId!),
    enabled: selectedId !== null,
  });
  const items = itemsQuery.data ?? [];

  function refresh() {
    void queryClient.invalidateQueries({ queryKey: ["library-folders"] });
    void queryClient.invalidateQueries({ queryKey: ["library-items"] });
  }

  const folderCreate = useMutation({
    mutationFn: () => createFolder(newFolder.trim()),
    onSuccess: () => {
      setNewFolder("");
      setError(null);
      refresh();
    },
    onError: (err) => setError(friendly(err)),
  });

  const folderRename = useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) => renameFolder(id, name),
    onSuccess: refresh,
    onError: (err) => setError(friendly(err)),
  });

  const folderDelete = useMutation({
    mutationFn: (id: number) => deleteFolder(id),
    onSuccess: () => {
      setSelectedId(null);
      setError(null);
      refresh();
    },
    onError: (err) => setError(friendly(err)),
  });

  const linkCreate = useMutation({
    mutationFn: () =>
      createLinkItem({
        folder_id: selectedId!,
        title: linkTitle.trim(),
        url: linkUrl.trim(),
      }),
    onSuccess: () => {
      setLinkTitle("");
      setLinkUrl("");
      setError(null);
      refresh();
    },
    onError: (err) => setError(friendly(err)),
  });

  const pdfUpload = useMutation({
    mutationFn: (file: File) => uploadPdfItem(selectedId!, pdfTitle.trim() || file.name, file),
    onSuccess: () => {
      setPdfTitle("");
      setError(null);
      refresh();
    },
    onError: (err) => setError(friendly(err)),
  });

  const itemDelete = useMutation({
    mutationFn: (id: number) => deleteItem(id),
    onSuccess: refresh,
    onError: (err) => setError(friendly(err)),
  });

  return (
    <section>
      <h1>Resources</h1>
      <p className="muted">
        Your practice library: topic folders of PDFs and video links — worksheets,
        handouts, training material. One click to open, always private to the
        practice.
      </p>

      {error && <p className="banner-error" onClick={() => setError(null)}>{error}</p>}

      <div className="toolbar">
        <input
          type="search"
          placeholder="New folder name…"
          value={newFolder}
          onChange={(e) => setNewFolder(e.target.value)}
        />
        <button
          className="btn"
          onClick={() => folderCreate.mutate()}
          disabled={folderCreate.isPending || !newFolder.trim()}
        >
          + New folder
        </button>
      </div>

      {foldersQuery.isLoading && <p className="muted">Loading…</p>}

      {foldersQuery.data !== undefined && folders.length === 0 && (
        <div className="card">
          <p className="muted">
            No folders yet — create one for each topic ("Anxiety tools",
            "Worksheets", "Training videos") and start filing.
          </p>
        </div>
      )}

      <div className="folder-grid">
        {folders.map((folder: LibraryFolder) => (
          <div
            key={folder.id}
            className={`folder-card card ${selected?.id === folder.id ? "folder-active" : ""}`}
            onClick={() => setSelectedId(folder.id === selectedId ? null : folder.id)}
          >
            <b>📁 {folder.name}</b>
            <span className="muted small">
              {folder.item_count} {folder.item_count === 1 ? "item" : "items"}
            </span>
          </div>
        ))}
      </div>

      {selected && (
        <div className="card">
          <div className="modal-head">
            <h2>📁 {selected.name}</h2>
            <div className="note-head-status">
              <button
                className="btn-ghost"
                onClick={() => {
                  const name = window.prompt("Rename folder", selected.name);
                  if (name && name.trim() && name !== selected.name) {
                    folderRename.mutate({ id: selected.id, name: name.trim() });
                  }
                }}
              >
                Rename
              </button>
              <button
                className="btn-danger"
                onClick={() => folderDelete.mutate(selected.id)}
                disabled={folderDelete.isPending}
              >
                Delete folder
              </button>
            </div>
          </div>
          <p className="muted small">
            Deleting refuses while items remain — nothing vanishes by accident.
          </p>

          {items.length === 0 && <p className="muted">This folder is empty.</p>}
          {items.map((item: LibraryItem) => (
            <div className="doc-row" key={item.id}>
              <div>
                <b>
                  {item.kind === "PDF" ? "📄" : "🎬"} {item.title}
                </b>
                <div className="muted small">
                  {item.kind === "PDF"
                    ? `${item.original_filename} · ${formatBytes(item.size)} · added ${formatDate(item.created_at)}`
                    : `${item.url} · added ${formatDate(item.created_at)}`}
                  {item.description ? ` — ${item.description}` : ""}
                </div>
              </div>
              <div className="review-row-actions">
                {item.kind === "PDF" ? (
                  <a className="btn-soft" href={libraryFileUrl(item.id)} target="_blank" rel="noreferrer">
                    Open ↗
                  </a>
                ) : (
                  <a className="btn-soft" href={item.url} target="_blank" rel="noreferrer">
                    Watch ↗
                  </a>
                )}
                <button
                  className="icon-btn"
                  aria-label="Delete item"
                  onClick={() => {
                    if (window.confirm(`Delete "${item.title}"?`)) {
                      itemDelete.mutate(item.id);
                    }
                  }}
                >
                  ×
                </button>
              </div>
            </div>
          ))}

          <div className="toolbar" style={{ marginTop: "var(--space-3)" }}>
            <input
              type="search"
              placeholder="Video title…"
              value={linkTitle}
              onChange={(e) => setLinkTitle(e.target.value)}
            />
            <input
              type="search"
              placeholder="https://youtube.com/…"
              value={linkUrl}
              onChange={(e) => setLinkUrl(e.target.value)}
            />
            <button
              className="btn-soft"
              onClick={() => linkCreate.mutate()}
              disabled={linkCreate.isPending || !linkTitle.trim() || !linkUrl.trim()}
            >
              + Add video link
            </button>
          </div>

          <div className="toolbar">
            <input
              ref={fileInput}
              type="file"
              accept=".pdf,application/pdf"
              style={{ display: "none" }}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) pdfUpload.mutate(file);
                e.target.value = "";
              }}
            />
            <input
              type="search"
              placeholder="PDF title (defaults to filename)"
              value={pdfTitle}
              onChange={(e) => setPdfTitle(e.target.value)}
            />
            <button className="btn-soft" onClick={() => fileInput.current?.click()}>
              {pdfUpload.isPending ? "Uploading…" : "⬆ Add PDF"}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
