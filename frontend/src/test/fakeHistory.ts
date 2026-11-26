// A tiny in-memory stand-in for the SQLite history, for tests that are not about storage (so the real WebAssembly database is not loaded in jsdom).
import type { History } from "@/history";

export function fakeHistory(persistent = true): History {
  const convs: { id: string; title: string; created_at: string; updated_at: string; message_count: number }[] = [];
  const msgs = new Map<string, any[]>();
  const store = {
    listConversations: () => [...convs].reverse(),
    createConversation: (title: string) => {
      const c = { id: crypto.randomUUID(), title: title.slice(0, 60), created_at: new Date().toISOString(), updated_at: new Date().toISOString(), message_count: 0 };
      convs.push(c);
      msgs.set(c.id, []);
      return c;
    },
    getMessages: (id: string) => msgs.get(id) ?? [],
    addMessage: (id: string, m: any) => {
      msgs.get(id)?.push({ ...m, id: msgs.get(id)!.length + 1, conversation_id: id, created_at: new Date().toISOString() });
      const c = convs.find((x) => x.id === id);
      if (c) c.message_count++;
    },
    deleteConversation: (id: string) => void convs.splice(convs.findIndex((c) => c.id === id), 1),
    clearAll: () => void convs.splice(0),
    renameConversation: () => {},
  };
  return { store: store as unknown as History["store"], persistent };
}
