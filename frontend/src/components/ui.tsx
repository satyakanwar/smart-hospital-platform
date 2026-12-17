import { useState, type ReactNode } from "react";
import { api } from "../lib/api";
import { useApi } from "../lib/hooks";
import { label } from "../lib/format";

export function PageHead({ title, intro, actions }: { title: string; intro?: string; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div><h1>{title}</h1>{intro && <p>{intro}</p>}</div>
      {actions && <div className="row">{actions}</div>}
    </div>
  );
}

export const Pill = ({ value }: { value?: string | null }) =>
  value ? <span className={`pill ${value}`}>{label(value)}</span> : null;

export function Dept({ code, name }: { code?: string; name?: string }) {
  return <span className="dept" style={{ ["--dept-color" as any]: `var(--dept-${code})` }}>{name ?? code}</span>;
}

export function Feedback({ error, message, loading }: { error?: string | null; message?: string | null; loading?: boolean }) {
  return (
    <>
      {loading && <p className="muted" role="status">Loading…</p>}
      {error && <div className="notice error" role="alert">{error}</div>}
      {message && <div className="notice ok" role="status">{message}</div>}
    </>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="muted">{children}</p>;
}

export function Table<T>({ rows, cols, empty }: {
  rows: T[] | undefined | null; empty: string;
  cols: { head: string; cell: (r: T) => ReactNode; width?: string }[];
}) {
  if (!rows?.length) return <Empty>{empty}</Empty>;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr>{cols.map((c) => <th key={c.head} style={{ width: c.width }}>{c.head}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={(r as any).id ?? i}>{cols.map((c) => <td key={c.head}>{c.cell(r)}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

export function Citations({ items }: { items?: { source: string; title: string }[] }) {
  if (!items?.length) return null;
  return <p className="small muted">Sources: {items.map((c) => `${c.title} (${c.source.split("#")[1] ?? c.source})`).join("; ")}</p>;
}

export function AiNote() {
  return <div className="ai-note">AI-generated suggestion for decision support. Staff review it where required.</div>;
}

/** Search the patient register and pick one (staff screens). */
export function PatientPicker({ onPick, label: text = "Find patient" }: { onPick: (p: any) => void; label?: string }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<any[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  async function search(e: React.FormEvent) {
    e.preventDefault();
    try { setRows((await api("/patient/v1/patients", { query: { q, limit: 10 } })).items); setErr(null); }
    catch { setErr("Patient search is unavailable right now."); }
  }
  return (
    <div className="stack">
      <form className="row" onSubmit={search}>
        <label style={{ flex: 1 }}>{text}<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name, MRN (CC100001) or phone" /></label>
        <button type="submit">Search</button>
      </form>
      {err && <div className="notice error">{err}</div>}
      {rows && <Table rows={rows} empty="No patients match that search." cols={[
        { head: "MRN", cell: (p: any) => p.mrn }, { head: "Name", cell: (p: any) => `${p.first_name} ${p.last_name}` },
        { head: "Born", cell: (p: any) => p.date_of_birth }, { head: "Phone", cell: (p: any) => p.phone_masked },
        { head: "", cell: (p: any) => <button className="secondary" onClick={() => { onPick(p); setRows(null); }}>Select</button> },
      ]} />}
    </div>
  );
}

export function useDepartments() {
  return useApi<any[]>("/staff/v1/departments");
}
