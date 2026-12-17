import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../lib/api";
import { AiNote, Citations } from "./ui";

type Msg = { role: "user" | "assistant"; text: string; status?: string; citations?: any[] };
const KEY = "citycare.conversation";

export function Assistant({ intro, suggestions }: { intro: string; suggestions: string[] }) {
  const [msgs, setMsgs] = useState<Msg[]>([{ role: "assistant", text: intro }]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const conv = useRef<string | null>(sessionStorage.getItem(KEY));
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs]);

  async function send(message: string) {
    if (!message.trim()) return;
    setMsgs((m) => [...m, { role: "user", text: message }]);
    setText("");
    setBusy(true);
    try {
      const r = await api("/agents/v1/chat", { body: { message, conversation_id: conv.current ?? undefined } });
      conv.current = r.conversation_id;
      sessionStorage.setItem(KEY, r.conversation_id);
      setMsgs((m) => [...m, { role: "assistant", text: r.message, status: r.status, citations: r.citations }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", status: "failed", text: errorText(e) +
        " For urgent symptoms go to the Emergency Department or call 108." }]);
    } finally { setBusy(false); }
  }
  function reset() { sessionStorage.removeItem(KEY); conv.current = null; setMsgs([{ role: "assistant", text: intro }]); }

  return (
    <div className="section">
      <div className="chat" aria-live="polite">
        {msgs.map((m, i) => (
          <div key={i} className={`msg ${m.role} ${m.status === "escalated" ? "escalated" : ""}`}>
            {m.text}
            {m.role === "assistant" && i > 0 && <><Citations items={m.citations} /><AiNote /></>}
          </div>
        ))}
        {busy && <div className="msg assistant muted">Working on it…</div>}
        <div ref={end} />
      </div>
      <form className="row" style={{ marginTop: 14 }} onSubmit={(e) => { e.preventDefault(); send(text); }}>
        <label style={{ flex: 1 }}>Your message
          <input value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} disabled={busy} />
        </label>
        <button type="submit" disabled={busy || !text.trim()}>Send</button>
        <button type="button" className="secondary" onClick={reset}>New conversation</button>
      </form>
      <div className="row" style={{ marginTop: 10 }}>
        {suggestions.map((s) => <button key={s} className="link" onClick={() => send(s)} disabled={busy}>{s}</button>)}
      </div>
    </div>
  );
}
