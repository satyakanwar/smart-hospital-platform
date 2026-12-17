import { useState } from "react";
import { AiNote, Dept, Empty, Feedback, PageHead, Pill, Table, useDepartments } from "../../components/ui";
import { api } from "../../lib/api";
import { dateTime, inr, label, todayISO } from "../../lib/format";
import { useAction, useApi } from "../../lib/hooks";

export function Dashboard() {
  const occ = useApi<any>("/bed/v1/occupancy");
  const appt = useApi<any>("/appointment/v1/appointments/stats", { date: todayISO() });
  const lab = useApi<any>("/lab/v1/lab/stats");
  const ph = useApi<any>("/pharmacy/v1/pharmacy/stats");
  const bill = useApi<any>("/billing/v1/billing/stats");
  const act = useAction();
  const deps = useDepartments();
  const [brief, setBrief] = useState<any>(null);
  const pct = (x?: number) => x === undefined ? "-" : `${Math.round(x * 100)}%`;
  const figures: [string, any][] = [
    ["Bed occupancy", occ.data ? `${pct(occ.data.occupancy_ratio)} (${occ.data.occupied}/${occ.data.total_beds})` : "-"],
    ["Appointments today", appt.data?.total ?? "-"], ["Waiting now", appt.data?.waiting_now ?? "-"],
    ["Average OPD wait", appt.data?.avg_wait_minutes != null ? `${appt.data.avg_wait_minutes} min` : "-"],
    ["No-show rate", pct(appt.data?.no_show_rate)], ["Lab orders pending", lab.data?.pending ?? "-"],
    ["Lab turnaround", lab.data?.avg_turnaround_minutes != null ? `${lab.data.avg_turnaround_minutes} min` : "-"],
    ["Critical alerts late", lab.data?.critical_alerts?.late ?? 0], ["Prescriptions to verify", ph.data?.pending_verification ?? "-"],
    ["Invoices (24 h)", bill.data?.invoices_today ?? "-"], ["Collected (24 h)", bill.data ? inr(bill.data.collected_today) : "-"],
    ["Outstanding", bill.data ? inr(bill.data.outstanding) : "-"]];
  return (
    <>
      <PageHead title="Hospital dashboard" intro="Live figures from each service."
        actions={<button onClick={async () => setBrief(await act.run(() => api("/agents/v1/agents/operations/run", { body: { intent: "daily_brief" } })))}
          disabled={act.busy}>Operations brief</button>} />
      <Feedback error={act.error ?? occ.error ?? appt.error} />
      <div className="figures">{figures.map(([t, v]) => <div key={t}><b>{v}</b><span>{t}</span></div>)}</div>
      {brief && <div className="section"><h2>Operations brief</h2><pre style={{ whiteSpace: "pre-wrap", font: "inherit" }}>{brief.message}</pre>
        <details><summary>Where each figure comes from</summary><ul className="small">{brief.data.figures.map((f: any) =>
          <li key={f.label}>{f.label}: {f.source}</li>)}</ul></details><AiNote /></div>}
      <div className="grid2">
        <div className="section"><h2>Appointments by department</h2>
          {appt.data && Object.keys(appt.data.by_department).length ? Object.entries(appt.data.by_department).map(([d, n]) =>
            <p key={d}><Dept code={d} name={deps.data?.find((x) => x.code === d)?.name ?? d} />: {String(n)}</p>) : <Empty>No appointments today.</Empty>}
          <p className="small muted">By channel: {appt.data ? Object.entries(appt.data.by_channel).map(([c, n]) => `${c} ${n}`).join(", ") || "-" : "-"}</p></div>
        <div className="section"><h2>Low stock</h2>
          <Table rows={ph.data?.low_stock} empty="Nothing is below its reorder level." cols={[
            { head: "Medicine", cell: (s: any) => s.name }, { head: "On hand", cell: (s: any) => s.on_hand },
            { head: "Reorder at", cell: (s: any) => s.reorder_level }]} /></div>
      </div>
    </>
  );
}

const ROLES = ["receptionist", "doctor", "nurse", "lab_technician", "pharmacist", "billing_officer", "admin", "sre"];

export function Users() {
  const [role, setRole] = useState("");
  const { data, error, reload } = useApi<any>("/identity/v1/users", { role, limit: 200 });
  const act = useAction();
  const [f, setF] = useState<any>({ role: "nurse" });
  const toggle = (u: any) => act.run(() => api(`/identity/v1/users/${u.id}`, { method: "PATCH", body: { active: !u.active } }),
    u.active ? "Account disabled and its sessions revoked." : "Account enabled.").then(reload);
  return (
    <>
      <PageHead title="Users and roles" intro="Patients create their own accounts; staff accounts are created here."
        actions={<label>Role<select value={role} onChange={(e) => setRole(e.target.value)}><option value="">All</option>
          {["patient", ...ROLES].map((r) => <option key={r} value={r}>{label(r)}</option>)}</select></label>} />
      <Feedback error={error ?? act.error} message={act.message} />
      <form className="section form" onSubmit={(e) => { e.preventDefault(); act.run(() => api("/identity/v1/users", { body: f }), "Account created.").then(reload); }}>
        <label>Name<input required onChange={(e) => setF({ ...f, display_name: e.target.value })} /></label>
        <label>Username<input required onChange={(e) => setF({ ...f, username: e.target.value })} /></label>
        <label>Temporary password<input type="password" minLength={10} required onChange={(e) => setF({ ...f, password: e.target.value })} /></label>
        <label>Role<select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>{ROLES.map((r) => <option key={r} value={r}>{label(r)}</option>)}</select></label>
        <label>Staff record ID (doctors)<input onChange={(e) => setF({ ...f, staff_id: e.target.value || undefined })} /></label>
        <div><button type="submit">Create account</button></div>
      </form>
      <Table rows={data?.items} empty="No users." cols={[
        { head: "Name", cell: (u: any) => u.display_name }, { head: "Username", cell: (u: any) => u.username },
        { head: "Role", cell: (u: any) => label(u.role) }, { head: "Last sign-in", cell: (u: any) => dateTime(u.last_login_at) },
        { head: "", cell: (u: any) => <button className="secondary" onClick={() => toggle(u)}>{u.active ? "Disable" : "Enable"}</button> }]} />
    </>
  );
}

export function Doctors() {
  const deps = useDepartments();
  const docs = useApi<any[]>("/staff/v1/doctors");
  const act = useAction();
  const [doc, setDoc] = useState<any>({});
  const [days, setDays] = useState(14);
  const weekday = (d: number) => ({ weekday: d, start_time: "09:00", end_time: "13:00", slot_minutes: 15 });
  return (
    <>
      <PageHead title="Departments and doctors"
        actions={<><label>Days ahead<input type="number" min={1} max={60} value={days} onChange={(e) => setDays(Number(e.target.value))} style={{ width: 80 }} /></label>
          <button onClick={() => act.run(() => api("/staff/v1/slots/generate", { body: { from_date: todayISO(), days } })).then((r) =>
            r && act.setMessage(`${r.created} new slots published.`))}>Publish slots</button></>} />
      <Feedback error={act.error ?? docs.error} message={act.message} />
      <div className="grid2">
        <form className="section stack" onSubmit={(e: any) => { e.preventDefault(); act.run(() => api("/staff/v1/departments", { body: {
          code: e.target.code.value.toUpperCase(), name: e.target.name.value, location: e.target.loc.value || undefined } }), "Department added.").then(deps.reload); }}>
          <h2>Add a department</h2>
          <label>Code<input name="code" required pattern="[A-Za-z0-9_]{2,20}" /></label><label>Name<input name="name" required /></label>
          <label>Location<input name="loc" /></label><button type="submit">Add department</button>
        </form>
        <form className="section stack" onSubmit={(e) => { e.preventDefault(); act.run(async () => {
          const d = await api("/staff/v1/staff", { body: { ...doc, kind: "doctor" } });
          await api(`/staff/v1/doctors/${d.id}/schedule`, { method: "PUT", body: [0, 1, 2, 3, 4, 5].map(weekday) });
          return d; }, "Doctor added with a Monday–Saturday 9:00–13:00 schedule. Publish slots to open bookings.").then(docs.reload); }}>
          <h2>Add a doctor</h2>
          <label>First name<input required onChange={(e) => setDoc({ ...doc, first_name: e.target.value })} /></label>
          <label>Last name<input required onChange={(e) => setDoc({ ...doc, last_name: e.target.value })} /></label>
          <label>Department<select required onChange={(e) => setDoc({ ...doc, department_id: e.target.value })}><option value="">Choose…</option>
            {deps.data?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
          <label>Consultation fee (INR)<input type="number" onChange={(e) => setDoc({ ...doc, consultation_fee: Number(e.target.value) })} /></label>
          <button type="submit">Add doctor</button>
        </form>
      </div>
      <Table rows={docs.data} empty="No doctors yet." cols={[
        { head: "Doctor", cell: (d: any) => `Dr ${d.first_name} ${d.last_name}` },
        { head: "Department", cell: (d: any) => { const dep = deps.data?.find((x) => x.id === d.department_id); return <Dept code={dep?.code} name={dep?.name} />; } },
        { head: "Fee", cell: (d: any) => inr(d.consultation_fee) }, { head: "Staff record ID", cell: (d: any) => <code className="small">{d.id}</code> }]} />
    </>
  );
}

export function Agents() {
  const agents = useApi<any[]>("/agents/v1/agents");
  const stats = useApi<any>("/agents/v1/agent-stats", { hours: 24 });
  const rows = agents.data?.map((a) => ({ ...a, ...(stats.data?.agents?.[a.agent] ?? {}), approvals: stats.data?.approvals?.[a.agent] }));
  return (
    <>
      <PageHead title="AI agents" intro="Health and performance over the last 24 hours. Detailed charts are in the Agents and LLM dashboard in Azure Monitor." />
      <Feedback error={agents.error ?? stats.error} />
      <Table rows={rows} empty="No agents registered." cols={[
        { head: "Agent", cell: (a: any) => <>{a.card?.name ?? label(a.agent)}<div className="small muted">{a.card?.description}</div></> },
        { head: "Status", cell: (a: any) => <Pill value={a.status === "up" ? "ok" : "failed"} /> },
        { head: "Runs", cell: (a: any) => a.runs ?? 0 }, { head: "Success", cell: (a: any) => a.success_rate != null ? `${Math.round(a.success_rate * 100)}%` : "-" },
        { head: "Average time", cell: (a: any) => a.avg_ms != null ? `${Math.round(a.avg_ms)} ms` : "-" },
        { head: "Approvals", cell: (a: any) => a.approvals ? Object.entries(a.approvals).map(([k, v]) => `${k} ${v}`).join(", ") : "-" }]} />
      {stats.data && <p className="small muted">Runs stopped by guardrails or escalated to staff: {stats.data.guardrail_or_escalation_runs}</p>}
    </>
  );
}

const SERVICES = ["appointment", "emr", "lab", "pharmacy", "billing", "notification", "staff", "agents"];

export function SystemHealth() {
  return (
    <>
      <PageHead title="System health" intro="Event backlogs and dead-lettered messages per service. Replay a message after fixing its cause." />
      {SERVICES.map((s) => <ServiceMessaging key={s} service={s} />)}
    </>
  );
}

function ServiceMessaging({ service }: { service: string }) {
  const m = useApi<any>(`/${service}/v1/ops/messaging`);
  const dl = useApi<any[]>(`/${service}/v1/ops/dead-letters`);
  const act = useAction();
  const redrive = (id: string) => act.run(() => api(`/${service}/v1/ops/dead-letters/${id}/redrive`, { body: {} }), "Message replayed.").then(() => { dl.reload(); m.reload(); });
  return (
    <div className="section">
      <div className="row" style={{ justifyContent: "space-between" }}><h2>{label(service)} service</h2>
        <Pill value={m.error ? "failed" : "ok"} /></div>
      <Feedback error={m.error ?? act.error} message={act.message} />
      {m.data && <p className="small">Outbox backlog {m.data.outbox_backlog}. {m.data.subscriptions.map((s: any) =>
        `${s.topic}: ${s.active} waiting, ${s.dead_lettered} dead-lettered, oldest ${Math.round(s.oldest_age_s)} s`).join("; ") || "No subscriptions."}</p>}
      {!!dl.data?.length && <Table rows={dl.data} empty="" cols={[
        { head: "Event", cell: (d: any) => d.event_type }, { head: "Reason", cell: (d: any) => d.dead_letter_reason },
        { head: "Detail", cell: (d: any) => <span className="small">{d.dead_letter_description}</span> },
        { head: "", cell: (d: any) => <button className="secondary" onClick={() => redrive(d.message_id)}>Replay</button> }]} />}
    </div>
  );
}

export function Knowledge() {
  const act = useAction();
  const [res, setRes] = useState<any>(null);
  async function upload(e: any) {
    e.preventDefault();
    const form = new FormData();
    form.append("file", e.target.file.files[0]);
    const r = await act.run(() => api(`/agents/v1/knowledge/documents?audience=${e.target.audience.value}&doc_type=${e.target.doc_type.value}`, { form }));
    if (r) setRes(r);
  }
  return (
    <>
      <PageHead title="Knowledge base" intro="Approved documents the assistant may quote. Text that tries to instruct the assistant is quarantined, not indexed." />
      <form className="section form" onSubmit={upload}>
        <label>Document (.md, .txt or .pdf)<input name="file" type="file" accept=".md,.txt,.pdf" required /></label>
        <label>Who may see it<select name="audience"><option value="public">Patients and staff</option><option value="staff">All staff</option>
          <option value="clinical">Clinical staff</option><option value="billing">Billing staff</option></select></label>
        <label>Type<select name="doc_type"><option>policy</option><option>faq</option><option>triage_protocol</option>
          <option>medication_reference</option><option>lab_guidance</option><option>tariff</option><option>insurance_rules</option></select></label>
        <div><button type="submit" disabled={act.busy}>Upload and index</button>{" "}
          <button type="button" className="secondary" onClick={async () => setRes(await act.run(() => api("/agents/v1/knowledge/ingest", { body: {} })))}>Re-index all</button></div>
      </form>
      <Feedback error={act.error} />
      {res && <div className="notice ok">Indexed {res.chunks} passages from {res.documents} documents.
        {res.quarantined?.length ? ` Quarantined: ${res.quarantined.join("; ")}` : ""}</div>}
    </>
  );
}
