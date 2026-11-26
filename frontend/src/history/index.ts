// Opens the SQLite database once and saves it into the browser's IndexedDB after every change.
// If the browser blocks storage, history still works for this visit and `persistent` is false (the UI says so).
import initSqlJs from "sql.js";
import wasmUrl from "sql.js/dist/sql-wasm.wasm?url";
import { HistoryStore } from "./store";

const DB_NAME = "fab-assistant";
const STORE = "kv";
const KEY = "chat-history-sqlite";

function idb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}
async function load(): Promise<Uint8Array | undefined> {
  const db = await idb();
  return new Promise((resolve, reject) => {
    const r = db.transaction(STORE).objectStore(STORE).get(KEY);
    r.onsuccess = () => resolve(r.result ? new Uint8Array(r.result) : undefined);
    r.onerror = () => reject(r.error);
  });
}
async function save(bytes: Uint8Array): Promise<void> {
  const db = await idb();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE, "readwrite");
    tx.objectStore(STORE).put(bytes, KEY);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

/** Rejects if a browser API never answers (some privacy modes leave IndexedDB hanging) so history can fall back to memory. */
function withTimeout<T>(p: Promise<T>, ms: number, what: string): Promise<T> {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error(`${what} timed out`)), ms);
    p.then((v) => { clearTimeout(t); resolve(v); }, (e) => { clearTimeout(t); reject(e); });
  });
}

export interface History {
  store: HistoryStore;
  /** false when the browser would not let us save: history is lost when the tab closes. */
  persistent: boolean;
}

let opening: Promise<History> | null = null;

export function getHistory(): Promise<History> {
  opening ??= (async () => {
    const SQL = await withTimeout(initSqlJs({ locateFile: () => wasmUrl }), 20_000, "Loading SQLite");
    let persistent = true;
    let saved: Uint8Array | undefined;
    try {
      saved = await withTimeout(load(), 3000, "Reading saved history");
    } catch {
      persistent = false;
    }
    let db;
    try {
      db = new SQL.Database(saved); // a damaged saved file throws: start fresh rather than break the chat
    } catch {
      db = new SQL.Database();
    }
    const h: History = {
      persistent,
      store: new HistoryStore(db, (bytes) => {
        if (!h.persistent) return;
        withTimeout(save(bytes), 5000, "Saving history").catch(() => {
          h.persistent = false;
        });
      }),
    };
    return h;
  })();
  opening.catch(() => (opening = null)); // allow a retry if loading failed
  return opening;
}

/** Tests and other storage back ends can provide their own history. */
export function setHistoryForTests(h: History | null) {
  opening = h ? Promise.resolve(h) : null;
}
