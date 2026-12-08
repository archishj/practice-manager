import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { listClients, type Client } from "../api/clients";

interface Props {
  /** Called with the chosen client, or null when the choice is cleared. */
  onSelect: (client: Client | null) => void;
  /** Include archived clients in results (notes outlive archiving — the
   *  Session Notes tab must find them; the booking dialog keeps the
   *  active-only default). */
  includeArchived?: boolean;
}

/**
 * Shared searchable client picker (booking dialog + Session Notes tab).
 * Server-side search (same `q` param as the Clients page), debounced like
 * ClientsList, keyboard-navigable.
 */
export default function ClientSearchSelect({ onSelect, includeArchived = false }: Props) {
  const [selected, setSelected] = useState<Client | null>(null);
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  // Debounce so typing doesn't hammer the API on every keystroke
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(query), 300);
    return () => clearTimeout(timer);
  }, [query]);

  // Close the list when clicking anywhere outside this component
  useEffect(() => {
    function onDocMouseDown(e: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", onDocMouseDown);
    return () => document.removeEventListener("mousedown", onDocMouseDown);
  }, []);

  const results = useQuery({
    queryKey: ["clients", "search", debounced, includeArchived],
    queryFn: () => listClients(debounced, includeArchived ? "include" : ""),
    enabled: open && !selected,
  });

  const clients = results.data ?? [];
  const listOpen = open && !selected;

  function choose(client: Client) {
    setSelected(client);
    setOpen(false);
    setQuery("");
    setDebounced("");
    onSelect(client);
  }

  function clear() {
    setSelected(null);
    setActiveIndex(0);
    setOpen(true);
    onSelect(null);
    // Refocus the search input so typing a new name just works
    requestAnimationFrame(() => inputRef.current?.focus());
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (!listOpen) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((i) => Math.min(i + 1, clients.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const client = clients[activeIndex];
      if (client) choose(client);
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      setOpen(false);
    }
  }

  if (selected) {
    return (
      <div className="picker-selected" ref={rootRef}>
        <span className="picker-selected-name">
          {selected.display_name || selected.first_name}
        </span>
        <button type="button" className="icon-btn" onClick={clear} aria-label="Change client">
          ×
        </button>
      </div>
    );
  }

  return (
    <div className="picker" ref={rootRef}>
      <input
        ref={inputRef}
        type="search"
        role="combobox"
        aria-expanded={listOpen}
        aria-controls="client-picker-list"
        placeholder="Search clients by name, phone, or email…"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setActiveIndex(0);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
      />
      {listOpen && (
        <ul id="client-picker-list" role="listbox" className="picker-list">
          {results.isLoading ? (
            <li className="picker-meta">Searching…</li>
          ) : clients.length === 0 ? (
            <li className="picker-meta">
              {debounced ? "No clients match." : "No clients yet."}
            </li>
          ) : (
            clients.map((c, i) => (
              <li
                key={c.id}
                role="option"
                aria-selected={i === activeIndex}
                className={i === activeIndex ? "picker-option active" : "picker-option"}
                onMouseEnter={() => setActiveIndex(i)}
                onClick={() => choose(c)}
              >
                <span className="picker-option-name">
                  {c.display_name || c.first_name}
                  {c.archived_at && <span className="pill pill-muted">Archived</span>}
                </span>
                <span className="picker-option-meta">
                  {[c.phone, c.email].filter(Boolean).join(" · ") || "no contact info"}
                </span>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
