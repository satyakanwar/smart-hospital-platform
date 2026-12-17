import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Assistant } from "../../components/Assistant";
import { AiNote, Dept, Empty, Feedback, PageHead, PatientPicker, Pill, Table } from "../../components/ui";
import { api } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { dateTime, day, label, time, todayISO } from "../../lib/format";
import { useAction, useApi } from "../../lib/hooks";

export function DoctorToday() {
  const { data, error, loading, reload } = useApi<any>("/appointment/v1/appointments", { date: todayISO(), limit: 100 });
  const act = useAction();
  const step = (a: any, s: string) => act.run(() => api(`/appointment/v1/appointments/${a.id}/${s}`, { body: {} })).then(reload);
  const waiting = data?.items?.filter((a: any) => a.status === "checked_in").length ?? 0;
  return (
    <>
      <PageHead title="Today's patients" intro={`${data?.total ?? 0} appointments today, ${waiting} waiting to be seen.`}
        actions={<button className="secondary" onClick={reload}>Refresh</button>} />
      <Feedback error={error ?? act.error} loading={loading} />
      <Table rows={data?.items} empty="No appointments today." cols={[
        { head: "Time", cell: (a: any) => time(a.start_at), width: "90px" },
        { head: "Department", cell: (a: any) => <Dept code={a.department_code} /> },
        { head: "Visit", cell: (a: any) => <>{label(a.visit_type)}{a.reason ? <div className="small muted">{a.reason}</div> : null}</> },
        { head: "Status", cell: (a: any) => <Pill value={a.status} /> },
        { head: "", cell: (a: any) => <div className="row">
          {a.status === "checked_in" && <button onClick={() => step(a, "start")}>Start consultation</button>}
          {a.status === "in_consultation" && <button className="secondary" onClick={() => step(a, "complete")}>Mark complete</button>}
          <Link to={`/doctor/chart?patient=${a.patient_id}`}>Open chart</Link></div> },
      ]} />
    </>
  );
}

export function PatientChart() {
  const [params, setParams] = useSearchParams();
  const patientId = params.get("patient");
  const encounterId = params.get("encounter");
  const patient = useApi<any>(patientId ? `/patient/v1/patients/${patientId}` : null);
  const summary = useApi<any>(patientId ? `/emr/v1/patients/${patientId}/summary` : null);
  const act = useAction();
  async function newEncounter() {
    const e = await act.run(() => api("/emr/v1/encounters", { body: { patient_id: patientId, type: "opd" } }));
    if (e) setParams({ patient: patientId!, encounter: e.id });
  }
  if (!patientId) return <><PageHead title="Patient chart" /><PatientPicker onPick={(p) => setParams({ patient: p.id })} /></>;
  const p = patient.data;
  return (
    <>
      <PageHead title={p ? `${p.first_name} ${p.last_name}` : "Patient chart"}
        intro={p ? `MRN ${p.mrn}, born ${p.date_of_birth}, ${p.sex}${p.blood_group ? `, blood group ${p.blood_group}` : ""}` : undefined}
        actions={<><button className="secondary" onClick={() => setParams({})}>Another patient</button>
          <button onClick={newEncounter} disabled={act.busy}>New encounter</button></>} />
      <Feedback error={patient.error ?? summary.error ?? act.error} />
      {summary.data?.allergies?.length > 0 && <div className="notice error" role="alert"><b>Allergies:</b>{" "}
        {summary.data.allergies.map((a: any) => `${a.substance} (${a.severity})`).join(", ")}</div>}
      {encounterId ? <Encounter id={encounterId} patientId={patientId} onChange={summary.reload} /> : (
        <div className="grid2">
          <div className="section"><h2>Encounters</h2>
            <Table rows={summary.data?.recent_encounters} empty="No encounters yet." cols={[
              { head: "Opened", cell: (e: any) => dateTime(e.opened_at) }, { head: "Type", cell: (e: any) => e.type.toUpperCase() },
              { head: "Status", cell: (e: any) => <Pill value={e.status} /> },
              { head: "", cell: (e: any) => <button className="link" onClick={() => setParams({ patient: patientId, encounter: e.id })}>Open</button> }]} />
          </div>
          <div className="section"><h2>Diagnoses</h2>
            {summary.data?.diagnoses?.length ? summary.data.diagnoses.map((d: any) => <p key={d.id}>{d.code} {d.description} <Pill value={d.kind} /></p>)
              : <Empty>None recorded.</Empty>}
            <h2>Allergies</h2><AllergyForm patientId={patientId} onSaved={summary.reload} />
          </div>
        </div>
      )}
    </>
  );
}

function AllergyForm({ patientId, onSaved }: { patientId: string; onSaved: () => void }) {
  const [f, setF] = useState<any>({ severity: "moderate" });
  const act = useAction();
  return (
    <form className="row" onSubmit={(e) => { e.preventDefault(); act.run(() => api(`/emr/v1/patients/${patientId}/allergies`, { body: f }), "Allergy recorded.").then(onSaved); }}>
      <label>Substance<input required minLength={2} onChange={(e) => setF({ ...f, substance: e.target.value })} /></label>
      <label>Severity<select value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value })}>
        <option>mild</option><option>moderate</option><option>severe</option></select></label>
      <button type="submit" className="secondary" disabled={act.busy}>Add allergy</button>
      <Feedback error={act.error} message={act.message} />
    </form>
  );
}

function Encounter({ id, patientId, onChange }: { id: string; patientId: string; onChange: () => void }) {
  const enc = useApi<any>(`/emr/v1/encounters/${id}`);
  const tests = useApi<any[]>("/lab/v1/tests");
  const drugs = useApi<any[]>("/pharmacy/v1/drugs");
  const act = useAction();
  const [note, setNote] = useState("");
  const [dx, setDx] = useState({ code: "", description: "" });
  const [chosenTests, setChosen] = useState<string[]>([]);
  const [rx, setRx] = useState<any[]>([]);
  const [draft, setDraft] = useState<any>(null);
  const e = enc.data;
  const open = e?.status === "open";
  const done = (msg: string) => () => { enc.reload(); onChange(); act.setMessage(msg); };
  const post = (path: string, body: any, msg: string) => act.run(() => api(path, { body })).then((r) => r && done(msg)());
  function addRx(code: string) {
    const d = drugs.data!.find((x) => x.code === code);
    if (d) setRx([...rx, { drug_code: d.code, drug_name: d.name, dose_amount: parseFloat(d.strength), dose_unit: d.dose_unit,
      frequency_per_day: 2, duration_days: 5, quantity: 10 }]);
  }
  async function aiSummary(kind: string) {
    const r = await act.run(() => api("/agents/v1/agents/clinical_docs/run", { body: { intent: "summary", params: { encounter_id: id, kind } } }));
    if (r) setDraft(r);
  }
  if (!e) return <Feedback error={enc.error} loading={enc.loading} />;
  return (
    <>
      <div className="section">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2>{e.type.toUpperCase()} encounter, {dateTime(e.opened_at)} {e.department_code && <Dept code={e.department_code} />}</h2>
          <div className="row"><Pill value={e.status} />{open && <button className="secondary" onClick={() =>
            post(`/emr/v1/encounters/${id}/close`, {}, "Encounter closed; billing has been notified.")}>Close encounter</button>}</div>
        </div>
        <Feedback error={act.error} message={act.message} />
        <h3>Vital signs</h3>
        <Table rows={e.vitals} empty="No vital signs recorded for this encounter." cols={[
          { head: "Time", cell: (v: any) => time(v.recorded_at) }, { head: "Pulse", cell: (v: any) => v.pulse_bpm ?? "-" },
          { head: "BP", cell: (v: any) => v.bp_systolic ? `${v.bp_systolic}/${v.bp_diastolic}` : "-" },
          { head: "SpO2", cell: (v: any) => v.spo2 ?? "-" }, { head: "Temp", cell: (v: any) => v.temperature_c ?? "-" },
          { head: "By", cell: (v: any) => label(v.recorded_by_role) }]} />
      </div>
      <div className="grid2">
        <div className="section">
          <h2>Notes</h2>
          {e.notes.map((n: any) => <div key={n.id} style={{ marginBottom: 10 }}>
            <p className="small muted">{label(n.note_type)}, {dateTime(n.created_at)}{n.version > 1 ? `, amended (v${n.version})` : ""}
              {n.source === "ai_approved" ? ", AI draft approved by a doctor" : ""}</p>
            <p style={{ whiteSpace: "pre-wrap" }}>{n.content}</p></div>)}
          {open && <form onSubmit={(ev) => { ev.preventDefault(); post(`/emr/v1/encounters/${id}/notes`, { note_type: "consultation", content: note }, "Note saved.").then(() => setNote("")); }}>
            <label>Consultation note<textarea value={note} onChange={(ev) => setNote(ev.target.value)} /></label>
            <button type="submit" disabled={!note.trim() || act.busy}>Save note</button></form>}
        </div>
        <div className="section">
          <h2>Diagnoses</h2>
          {e.diagnoses.map((d: any) => <p key={d.id}>{d.code} {d.description} <Pill value={d.kind} /></p>)}
          {open && <form className="row" onSubmit={(ev) => { ev.preventDefault(); post(`/emr/v1/encounters/${id}/diagnoses`, dx, "Diagnosis recorded."); }}>
            <label>ICD-10 code<input value={dx.code} onChange={(ev) => setDx({ ...dx, code: ev.target.value.toUpperCase() })} placeholder="R53.83" required /></label>
            <label style={{ flex: 1 }}>Description<input value={dx.description} onChange={(ev) => setDx({ ...dx, description: ev.target.value })} required /></label>
            <button type="submit" className="secondary">Add</button></form>}
        </div>
      </div>
      <div className="grid2">
        <div className="section">
          <h2>Lab orders</h2>
          <Table rows={e.lab_orders} empty="No tests ordered." cols={[
            { head: "Tests", cell: (o: any) => o.tests.join(", ") }, { head: "Priority", cell: (o: any) => o.priority },
            { head: "Status", cell: (o: any) => <><Pill value={o.status} /> {o.critical ? <Pill value="critical" /> : o.abnormal ? <Pill value="high" /> : null}</> },
            { head: "", cell: (o: any) => o.status === "resulted" ? <LabResult orderId={o.id} /> : null }]} />
          {open && <div style={{ marginTop: 10 }}>
            <div className="row">{tests.data?.map((t) => <label key={t.code} className="check"><input type="checkbox"
              checked={chosenTests.includes(t.code)} onChange={(ev) => setChosen(ev.target.checked ? [...chosenTests, t.code]
                : chosenTests.filter((c) => c !== t.code))} />{t.code}</label>)}</div>
            <button className="secondary" disabled={!chosenTests.length} onClick={() =>
              post(`/emr/v1/encounters/${id}/lab-orders`, { tests: chosenTests, priority: "routine" }, "Tests ordered; the lab has been notified.").then(() => setChosen([]))}>
              Order {chosenTests.length || ""} test(s)</button></div>}
        </div>
        <div className="section">
          <h2>Prescriptions</h2>
          {e.prescriptions.map((p: any) => <div key={p.id}><Pill value={p.status} /><ul>{p.items.map((i: any) =>
            <li key={i.id}>{i.drug_name} {i.dose_amount} {i.dose_unit} × {i.frequency_per_day}/day, {i.duration_days} days ({i.quantity})</li>)}</ul></div>)}
          {open && <>
            <label>Add medicine<select value="" onChange={(ev) => addRx(ev.target.value)}><option value="">Choose from formulary…</option>
              {drugs.data?.map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}</select></label>
            {rx.map((i, n) => <div key={n} className="row" style={{ marginTop: 8 }}>
              <b style={{ minWidth: 160 }}>{i.drug_name}</b>
              {(["dose_amount", "frequency_per_day", "duration_days", "quantity"] as const).map((k) =>
                <label key={k}>{label(k)}<input type="number" min={1} value={i[k]} style={{ width: 90 }}
                  onChange={(ev) => setRx(rx.map((x, j) => j === n ? { ...x, [k]: Number(ev.target.value) } : x))} /></label>)}
              <button className="link" onClick={() => setRx(rx.filter((_, j) => j !== n))}>Remove</button></div>)}
            {rx.length > 0 && <button style={{ marginTop: 10 }} onClick={() => post(`/emr/v1/encounters/${id}/prescriptions`, { items: rx },
              "Prescription sent to the pharmacy for safety checks.").then(() => setRx([]))}>Issue prescription</button>}</>}
        </div>
      </div>
      <div className="section">
        <h2>Summaries</h2>
        <p className="muted">The documentation agent drafts from what is recorded above. You review, edit and approve it in Approvals before it is saved.</p>
        <div className="row"><button className="secondary" onClick={() => aiSummary("encounter_summary")} disabled={act.busy}>Draft encounter summary</button>
          <button className="secondary" onClick={() => aiSummary("discharge_summary")} disabled={act.busy}>Draft discharge summary</button></div>
        {draft && <div className="notice attention" style={{ marginTop: 12 }}>{draft.message} <Link to="/approvals">Review in Approvals</Link><AiNote /></div>}
      </div>
    </>
  );
}

function LabResult({ orderId }: { orderId: string }) {
  const [rows, setRows] = useState<any[] | null>(null);
  if (!rows) return <button className="link" onClick={async () => setRows((await api(`/lab/v1/lab/orders/${orderId}`)).results)}>Show results</button>;
  return <ul className="small">{rows.map((r) => <li key={r.id}>{r.test_code} {r.value} {r.unit} <Pill value={r.flag} /></li>)}</ul>;
}

export function CriticalAlerts() {
  const { data, error, loading, reload } = useApi<any[]>("/lab/v1/lab/alerts");
  const act = useAction();
  const ack = (a: any) => act.run(() => api(`/lab/v1/lab/alerts/${a.id}/acknowledge`, { body: {} }), "Acknowledged.").then(reload);
  const open = data?.filter((a) => a.status !== "acknowledged").length ?? 0;
  return (
    <>
      <PageHead title="Critical results" intro={open ? `${open} critical result(s) need your acknowledgement.` : "All critical results are acknowledged."}
        actions={<button className="secondary" onClick={reload}>Refresh</button>} />
      <Feedback error={error ?? act.error} loading={loading} message={act.message} />
      <Table rows={data} empty="No critical results." cols={[
        { head: "Detected", cell: (a: any) => dateTime(a.detected_at) }, { head: "Test", cell: (a: any) => a.test_code },
        { head: "Flag", cell: (a: any) => <Pill value={a.flag} /> }, { head: "Status", cell: (a: any) => <Pill value={a.status} /> },
        { head: "", cell: (a: any) => <div className="row">
          {a.status !== "acknowledged" && <button onClick={() => ack(a)}>Acknowledge</button>}
          <Link to={`/doctor/chart?patient=${a.patient_id}`}>Open chart</Link></div> }]} />
      <p className="small muted">The lab results agent prepares a patient-friendly explanation for each critical result. Release it from Approvals.</p>
    </>
  );
}

export function StaffAssistant() {
  const { user } = useAuth();
  const s: Record<string, string[]> = {
    doctor: ["Summarise encounter <paste encounter id>", "Review lab result <paste order id>", "Patient reports itchy rash for a week"],
    admin: ["Give me today's operations brief"],
  };
  return (
    <>
      <PageHead title="Assistant" intro="Ask in plain language. Drafts that change records go to Approvals first." />
      <Assistant intro="How can I help? I can triage symptoms, draft summaries from the record and review lab results."
        suggestions={s[user!.role] ?? []} />
    </>
  );
}

export { day };
