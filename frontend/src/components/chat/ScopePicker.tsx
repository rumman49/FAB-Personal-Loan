import { useEffect, useState } from "react";
import { api } from "@/api";
import { useChat } from "@/chat/ChatContext";
import type { DocumentRecord } from "@/api/types";

const ALL = "__all_uploaded__";

/**
 * Chooses what questions are answered from: the built-in FAB Key Facts Statement (default) or the uploaded documents.
 * The two are never mixed in one question (the backend refuses mixed scopes). Hidden when nothing has been uploaded.
 */
export function ScopePicker() {
  const { scopeIds, setScopeIds, busy } = useChat();
  const [docs, setDocs] = useState<DocumentRecord[]>([]);
  useEffect(() => {
    let live = true;
    api.documents().then(
      (r) => live && setDocs(r.data.filter((d) => !d.builtin && d.searchable)),
      () => undefined, // the library being unavailable just hides the picker; the built-in document still works
    );
    return () => {
      live = false;
    };
  }, []);
  // A document that was deleted since it was chosen falls back to the built-in document.
  useEffect(() => {
    if (docs.length && scopeIds.some((id) => !docs.some((d) => d.document_id === id))) setScopeIds([]);
  }, [docs, scopeIds, setScopeIds]);
  if (docs.length === 0) return null;
  const value = scopeIds.length === 0 ? "" : scopeIds.length === docs.length && docs.length > 1 ? ALL : scopeIds[0];
  return (
    <div className="mb-2 flex items-center gap-2 text-xs text-muted">
      <label htmlFor="scope">Answer from</label>
      <select
        id="scope"
        value={value}
        disabled={busy}
        onChange={(e) => setScopeIds(e.target.value === "" ? [] : e.target.value === ALL ? docs.map((d) => d.document_id) : [e.target.value])}
        className="h-8 min-w-0 max-w-full flex-1 rounded-md border border-line bg-surface px-2 text-xs text-ink sm:max-w-sm"
      >
        <option value="">FAB Key Facts Statement (built in)</option>
        {docs.length > 1 && <option value={ALL}>All uploaded documents ({docs.length})</option>}
        {docs.map((d) => (
          <option key={d.document_id} value={d.document_id}>
            {d.name} ({d.version})
          </option>
        ))}
      </select>
    </div>
  );
}
