import { useState } from "react";
import { AiNote, Citations, Dept, Empty, Feedback, PageHead, PatientPicker, Pill, Table } from "../../components/ui";
import { api } from "../../lib/api";
import { dateTime, day, inr, label, time, todayISO } from "../../lib/format";
import { useAction, useApi } from "../../lib/hooks";
import { BookAppointment } from "../patient";

/* ------------------------------------------------------------------ nurse ---------------------- */
export function TriageQueue() {
  const esc = useApi<any[]>("/agents/v1/escalations");
  const act = useAction();
  const [patient, setPatient] = useState<any>(null);
  const [symptoms, setSymptoms] = useState("");
  const [result, setResult] = useState<any>(null);
  const ack = (id: string) => act.run(() => api(`/agents/v1/escalations/${id}/acknowledge`, { body: {} }), "Escalation acknowledged.").then(esc.reload);
  async function triage(e: React.FormEvent) {
    e.preventDefault();
    const r = await act.run(() => api("/agents/v1/agents/triage/run", { body: { intent: "triage", text: symptoms, params: { patient_id: patient?.id } } }));
    if (r) setResult(r);
  }
  return (
    <>
      <PageHead title="Triage queue" intro="Red-flag conversations come here first. The triage assistant suggests; you decide." />
      <Feedback error={esc.error ?? act.error} message={act.message} />
      <div className="section">
        <h2>Emergency escalations {esc.data?.length ? <span className="badge">{esc.data.length}</span> : null}</h2>
        <Table rows={esc.data} empty="No open escalations." cols={[
          { head: "Raised", cell: (e: any) => dateTime(e.created_at) }, { head: "Red flags", cell: (e: any) => e.rules.map(label).join(", ") },
          { head: "From", cell: (e: any) => label(e.channel) }, { head: "", cell: (e: any) => <button onClick={() => ack(e.id)}>Acknowledge</button> }]} />
      </div>
      <div className="section">
        <h2>Triage a patient</h2>
        {patient ? <p>Patient: <b>{patient.first_name} {patient.last_name}</b> ({patient.mrn}) <button className="link" onClick={() => setPatient(null)}>change</button></p>
          : <PatientPicker onPick={setPatient} label="Patient (optional; latest vitals are used)" />}
        <form onSubmit={triage} className="stack">
          <label>Symptoms in the patient's words<textarea value={symptoms} onChange={(e) => setSymptoms(e.target.value)} required /></label>
          <button type="submit" disabled={act.busy}>Suggest urgency and department</button>
        </form>
        {result && <div className={`notice ${result.status === "escalated" ? "error" : "attention"}`} style={{ marginTop: 12, whiteSpace: "pre-wrap" }}>
          {result.message}<Citations items={result.citations} /><AiNote /></div>}
      </div>
    </>
  );
}

export function RecordVitals() {
  const [patient, setPatient] = useState<any>(null);
  const [f, setF] = useState<any>({});
  const act = useAction();
  const encs = useApi<any[]>(patient ? "/emr/v1/encounters" : null, { patient_id: patient?.id, status: "open" });
  const num = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value === "" ? undefined : Number(e.target.value) });
  const fields: [string, string][] = [["temperature_c", "Temperature (°C)"], ["pulse_bpm", "Pulse (bpm)"], ["resp_rate", "Respiratory rate"],
    ["bp_systolic", "BP systolic"], ["bp_diastolic", "BP diastolic"], ["spo2", "SpO2 (%)"], ["weight_kg", "Weight (kg)"], ["pain_score", "Pain (0–10)"]];
  return (
    <>
      <PageHead title="Record vital signs" />
      {!patient ? <PatientPicker onPick={setPatient} /> : (
        <form className="section" onSubmit={(e) => { e.preventDefault(); act.run(() => api(`/emr/v1/patients/${patient.id}/vitals`,
          { body: { ...f, encounter_id: encs.data?.[0]?.id } }), "Vital signs saved.").then(() => setF({})); }}>
          <p><b>{patient.first_name} {patient.last_name}</b> ({patient.mrn}) {encs.data?.[0] ? `, open ${encs.data[0].type.toUpperCase()} encounter` : ", no open encounter"}
            {" "}<button type="button" className="link" onClick={() => setPatient(null)}>change patient</button></p>
          <div className="form">{fields.map(([k, t]) => <label key={k}>{t}<input type="number" step="any" value={f[k] ?? ""} onChange={num(k)} /></label>)}</div>
          <Feedback error={act.error} message={act.message} />
          <button type="submit" style={{ marginTop: 12 }} disabled={act.busy || !Object.keys(f).length}>Save vital signs</button>
        </form>
      )}
    </>
  );
}

export function Beds() {
  const occ = useApi<any>("/bed/v1/occupancy");
  const beds = useApi<any[]>("/bed/v1/beds");
  const adms = useApi<any[]>("/bed/v1/admissions");
  const act = useAction();
  const [admitting, setAdmitting] = useState<any>(null);
  const [transfer, setTransfer] = useState<Record<string, string>>({});
  const reload = () => { occ.reload(); beds.reload(); adms.reload(); };
  const wardOf = (id: string) => occ.data?.wards.find((w: any) => w.ward_id === id);
  const bedLabel = (id: string) => beds.data?.find((b) => b.id === id)?.label ?? id.slice(0, 6);
  const free = beds.data?.filter((b) => b.status === "available") ?? [];
  return (
    <>
      <PageHead title="Beds and admissions" intro={occ.data ? `${occ.data.occupied} of ${occ.data.total_beds} beds occupied (${Math.round(occ.data.occupancy_ratio * 100)}%).` : undefined} />
      <Feedback error={occ.error ?? act.error} message={act.message} />
      <Table rows={occ.data?.wards} empty="No wards configured." cols={[
        { head: "Ward", cell: (w: any) => w.ward_name }, { head: "Type", cell: (w: any) => label(w.ward_type) },
        { head: "Occupied", cell: (w: any) => `${w.occupied} / ${w.total}` }, { head: "Free", cell: (w: any) => w.available },
        { head: "Cleaning", cell: (w: any) => w.cleaning },
        { head: "Occupancy", cell: (w: any) => <span className={`pill ${w.occupancy_ratio >= 0.85 ? "critical" : "ok"}`}>{Math.round(w.occupancy_ratio * 100)}%</span> }]} />
      <div className="section" style={{ marginTop: 16 }}>
        <h2>Admit a patient</h2>
        {!admitting ? <PatientPicker onPick={setAdmitting} /> : (
          <form className="row" onSubmit={(e: any) => { e.preventDefault(); act.run(() => api("/bed/v1/admissions", { body: {
            patient_id: admitting.id, bed_id: e.target.bed.value, reason: e.target.reason.value || undefined } }),
            "Patient admitted; the inpatient encounter and billing were notified.").then(() => { setAdmitting(null); reload(); }); }}>
            <p style={{ width: "100%" }}>Admitting <b>{admitting.first_name} {admitting.last_name}</b></p>
            <label>Bed<select name="bed" required>{free.map((b) => <option key={b.id} value={b.id}>{wardOf(b.ward_id)?.ward_code} {b.label}</option>)}</select></label>
            <label style={{ flex: 1 }}>Reason<input name="reason" maxLength={200} /></label>
            <button type="submit" disabled={act.busy || !free.length}>Admit</button>
            <button type="button" className="secondary" onClick={() => setAdmitting(null)}>Cancel</button>
          </form>)}
      </div>
      <div className="section">
        <h2>Current admissions</h2>
        <Table rows={adms.data} empty="No current admissions." cols={[
          { head: "Admitted", cell: (a: any) => dateTime(a.admitted_at) }, { head: "Bed", cell: (a: any) => `${wardOf(a.ward_id)?.ward_code ?? ""} ${bedLabel(a.bed_id)}` },
          { head: "Patient", cell: (a: any) => a.patient_id.slice(0, 8) }, { head: "Reason", cell: (a: any) => a.reason ?? "-" },
          { head: "", cell: (a: any) => <div className="row">
            <select aria-label="Transfer to bed" value={transfer[a.id] ?? ""} onChange={(e) => setTransfer({ ...transfer, [a.id]: e.target.value })}>
              <option value="">Transfer to…</option>{free.map((b) => <option key={b.id} value={b.id}>{wardOf(b.ward_id)?.ward_code} {b.label}</option>)}</select>
            <button className="secondary" disabled={!transfer[a.id]} onClick={() => act.run(() => api(`/bed/v1/admissions/${a.id}/transfer`,
              { body: { to_bed_id: transfer[a.id] } }), "Patient transferred.").then(reload)}>Transfer</button>
            <button onClick={() => act.run(() => api(`/bed/v1/admissions/${a.id}/discharge`, { body: {} }),
              "Discharged. The bill is generated automatically.").then(reload)}>Discharge</button></div> }]} />
      </div>
      <div className="section">
        <h2>Beds being cleaned</h2>
        <Table rows={beds.data?.filter((b) => b.status === "cleaning")} empty="No beds waiting for cleaning." cols={[
          { head: "Bed", cell: (b: any) => `${wardOf(b.ward_id)?.ward_code} ${b.label}` },
          { head: "", cell: (b: any) => <button className="secondary" onClick={() => act.run(() => api(`/bed/v1/beds/${b.id}/status`,
            { method: "PUT", body: { status: "available" } })).then(reload)}>Mark ready</button> }]} />
      </div>
    </>
  );
}

/* -------------------------------------------------------------- reception ---------------------- */
export function Arrivals() {
  const { data, error, loading, reload } = useApi<any>("/appointment/v1/appointments", { date: todayISO(), limit: 200 });
  const act = useAction();
  const step = (a: any, s: string, msg: string) => act.run(() => api(`/appointment/v1/appointments/${a.id}/${s}`, { body: {} }), msg).then(reload);
  return (
    <>
      <PageHead title="Today's arrivals" actions={<button className="secondary" onClick={reload}>Refresh</button>} />
      <Feedback error={error ?? act.error} loading={loading} message={act.message} />
      <Table rows={data?.items} empty="No appointments today." cols={[
        { head: "Time", cell: (a: any) => time(a.start_at) }, { head: "Department", cell: (a: any) => <Dept code={a.department_code} /> },
        { head: "Doctor", cell: (a: any) => a.doctor_name }, { head: "Patient", cell: (a: any) => a.patient_id.slice(0, 8) },
        { head: "Status", cell: (a: any) => <Pill value={a.status} /> },
        { head: "", cell: (a: any) => a.status === "booked" ? <div className="row">
          <button onClick={() => step(a, "checkin", "Checked in. The doctor's encounter is open.")}>Check in</button>
          <button className="secondary" onClick={() => step(a, "no-show", "Marked as no-show.")}>No-show</button></div> : null }]} />
    </>
  );
}

export function RegisterPatient() {
  const [f, setF] = useState<any>({ sex: "female" });
  const act = useAction();
  const [created, setCreated] = useState<any>(null);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value || undefined });
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const r = await act.run(() => api("/patient/v1/patients", { body: { ...f, consents: [
      { consent_type: "treatment", granted: true }, { consent_type: "communications", granted: !!f.comms }] } }));
    if (r) setCreated(r);
  }
  if (created) return <><PageHead title="Patient registered" />
    <div className="notice ok">{created.first_name} {created.last_name} is registered as <b>{created.mrn}</b>.</div>
    <h2>Book an appointment for {created.first_name}</h2><BookAppointment forPatientId={created.id} />
    <button className="secondary" style={{ marginTop: 16 }} onClick={() => { setCreated(null); setF({ sex: "female" }); }}>Register another patient</button></>;
  return (
    <>
      <PageHead title="Register patient" intro="The system checks for an existing record with the same name, date of birth and phone." />
      <form className="section form" onSubmit={submit}>
        <label>First name *<input required onChange={set("first_name")} /></label>
        <label>Last name *<input required onChange={set("last_name")} /></label>
        <label>Date of birth *<input type="date" required onChange={set("date_of_birth")} /></label>
        <label>Sex *<select value={f.sex} onChange={set("sex")}><option value="female">Female</option><option value="male">Male</option><option value="other">Other</option><option value="unknown">Unknown</option></select></label>
        <label>Phone *<input required onChange={set("phone")} /></label>
        <label>E-mail<input type="email" onChange={set("email")} /></label>
        <label>Insurance provider<input onChange={set("insurance_provider")} /></label>
        <label>Policy number<input onChange={set("insurance_number")} /></label>
        <label className="check wide"><input type="checkbox" onChange={(e) => setF({ ...f, comms: e.target.checked })} /> Patient agrees to SMS and e-mail reminders</label>
        <div className="wide"><Feedback error={act.error} /><button type="submit" disabled={act.busy}>Register patient</button></div>
      </form>
    </>
  );
}

export function BookForPatient() {
  const [patient, setPatient] = useState<any>(null);
  return (
    <>
      <PageHead title="Book for a patient" />
      {!patient ? <PatientPicker onPick={setPatient} /> : <>
        <p>Booking for <b>{patient.first_name} {patient.last_name}</b> ({patient.mrn}) <button className="link" onClick={() => setPatient(null)}>change</button></p>
        <BookAppointment forPatientId={patient.id} /></>}
    </>
  );
}

/* -------------------------------------------------------------------- lab ---------------------- */
export function LabWorklist() {
  const [status, setStatus] = useState("ordered,collected");
  const { data, error, loading, reload } = useApi<any[]>("/lab/v1/lab/orders", { status });
  const tests = useApi<any[]>("/lab/v1/tests");
  const act = useAction();
  const [values, setValues] = useState<Record<string, Record<string, string>>>({});
  const range = (code: string) => tests.data?.find((t) => t.code === code);
  async function submit(o: any) {
    const results = o.tests.map((t: string) => ({ test_code: t, value: Number(values[o.id]?.[t]) }));
    await act.run(() => api(`/lab/v1/lab/orders/${o.id}/results`, { body: { results } }), "Results saved. Critical values alert the doctor at once.");
    reload();
  }
  return (
    <>
      <PageHead title="Lab worklist" intro="Stat and urgent orders are listed first."
        actions={<label>Show<select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="ordered,collected">To do</option><option value="resulted">Resulted</option></select></label>} />
      <Feedback error={error ?? act.error} loading={loading} message={act.message} />
      {data && !data.length && <Empty>The worklist is empty.</Empty>}
      {data?.map((o) => (
        <div className="section" key={o.id}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h3>Order {o.id.slice(0, 8)}: {o.tests.join(", ")}</h3>
            <div className="row"><Pill value={o.priority === "routine" ? "normal" : "critical"} /> {label(o.priority)} <Pill value={o.status} /></div>
          </div>
          <p className="small muted">Ordered {dateTime(o.ordered_at)}</p>
          {o.status === "ordered" && <button className="secondary" onClick={() => act.run(() => api(`/lab/v1/lab/orders/${o.id}/collect`, { body: {} })).then(reload)}>Sample collected</button>}
          {o.status === "collected" && <form className="row" onSubmit={(e) => { e.preventDefault(); submit(o); }}>
            {o.tests.map((t: string) => { const r = range(t); return (
              <label key={t}>{t} ({r?.unit}, range {r?.ref_low}–{r?.ref_high})<input type="number" step="any" required
                onChange={(e) => setValues({ ...values, [o.id]: { ...values[o.id], [t]: e.target.value } })} /></label>); })}
            <button type="submit" disabled={act.busy}>Save results</button></form>}
          {o.status === "resulted" && <Table rows={o.results} empty="" cols={[{ head: "Test", cell: (r: any) => r.test_name },
            { head: "Value", cell: (r: any) => `${r.value} ${r.unit}` }, { head: "Flag", cell: (r: any) => <Pill value={r.flag} /> }]} />}
        </div>
      ))}
    </>
  );
}

/* --------------------------------------------------------------- pharmacy ---------------------- */
export function PharmacyQueue() {
  const { data, error, loading, reload } = useApi<any[]>("/pharmacy/v1/pharmacy/queue");
  return (
    <>
      <PageHead title="Prescriptions" intro="Check each warning. Approving with open warnings needs a recorded reason."
        actions={<button className="secondary" onClick={reload}>Refresh</button>} />
      <Feedback error={error} loading={loading} />
      {data && !data.length && <Empty>No prescriptions are waiting.</Empty>}
      {data?.map((q) => <QueueItem key={q.prescription_id} q={q} onDone={reload} />)}
    </>
  );
}

function QueueItem({ q, onDone }: { q: any; onDone: () => void }) {
  const adv = useApi<any[]>("/agents/v1/advisories", { subject: `prescription:${q.prescription_id}` });
  const act = useAction();
  const [reason, setReason] = useState("");
  const [review, setReview] = useState<any>(null);
  const open = q.safety_warnings.filter((w: any) => ["major", "moderate"].includes(w.severity));
  const verify = (decision: string) => act.run(() => api(`/pharmacy/v1/pharmacy/queue/${q.prescription_id}/verify`,
    { body: { decision, override_reason: reason || undefined } })).then((r) => r && onDone());
  return (
    <div className="section">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h3>Prescription {q.prescription_id.slice(0, 8)}</h3><Pill value={q.status} /></div>
      <p className="small muted">Received {dateTime(q.received_at)}</p>
      <ul>{q.items.map((i: any, n: number) => <li key={n}>{i.drug_code}: {i.dose_amount} {i.dose_unit} × {i.frequency_per_day}/day, quantity {i.quantity}</li>)}</ul>
      {q.safety_warnings.length > 0 && <Table rows={q.safety_warnings} empty="" cols={[
        { head: "Severity", cell: (w: any) => <Pill value={w.severity} /> }, { head: "Type", cell: (w: any) => label(w.type) },
        { head: "Warning", cell: (w: any) => w.message }, { head: "Source", cell: (w: any) => <span className="small">{w.source}</span> }]} />}
      {adv.data?.[0] && <div className="notice" style={{ whiteSpace: "pre-wrap", marginTop: 10 }}>{adv.data[0].message}<Citations items={adv.data[0].citations} /><AiNote /></div>}
      {review && <div className="notice attention" style={{ whiteSpace: "pre-wrap" }}>{review.message}<Citations items={review.citations} /><AiNote /></div>}
      <Feedback error={act.error} />
      <div className="row" style={{ marginTop: 10 }}>
        <button className="secondary" onClick={async () => setReview(await act.run(() => api("/agents/v1/agents/pharmacy_safety/run",
          { body: { intent: "review_prescription", params: { prescription_id: q.prescription_id } } })))}>AI safety review</button>
        {q.status === "pending_verification" && <>
          <label style={{ flex: 1 }}>{open.length ? "Override reason (required to approve)" : "Note (optional)"}<input value={reason} onChange={(e) => setReason(e.target.value)} /></label>
          <button disabled={act.busy || (open.length > 0 && reason.length < 5)} onClick={() => verify("approve")}>Approve</button>
          <button className="secondary" onClick={() => verify("reject")}>Reject</button></>}
        {q.status === "verified" && <button onClick={() => act.run(() => api(`/pharmacy/v1/pharmacy/queue/${q.prescription_id}/dispense`, { body: {} })).then((r) => r && onDone())}>Dispense</button>}
      </div>
    </div>
  );
}

export function Stock() {
  const { data, error, reload } = useApi<any[]>("/pharmacy/v1/stock");
  const act = useAction();
  return (
    <>
      <PageHead title="Stock" />
      <Feedback error={error ?? act.error} message={act.message} />
      <form className="section row" onSubmit={(e: any) => { e.preventDefault(); const t = e.target; act.run(() => api("/pharmacy/v1/stock/receive", { body: {
        drug_code: t.drug.value, batch_no: t.batch.value, quantity: Number(t.qty.value), expiry_date: t.expiry.value } }), "Stock received.").then(reload); }}>
        <label>Medicine<select name="drug">{data?.map((d) => <option key={d.drug_code} value={d.drug_code}>{d.name}</option>)}</select></label>
        <label>Batch<input name="batch" required /></label><label>Quantity<input name="qty" type="number" min={1} required /></label>
        <label>Expiry<input name="expiry" type="date" required /></label><button type="submit">Receive stock</button>
      </form>
      <Table rows={data} empty="No medicines in the formulary." cols={[
        { head: "Medicine", cell: (s: any) => s.name }, { head: "On hand", cell: (s: any) => s.on_hand },
        { head: "Reorder level", cell: (s: any) => s.reorder_level },
        { head: "", cell: (s: any) => s.below_reorder ? <Pill value="low" /> : <Pill value="ok" /> },
        { head: "Nearest expiry", cell: (s: any) => s.nearest_expiry ?? "-" }]} />
    </>
  );
}

/* ---------------------------------------------------------------- billing ---------------------- */
export function Invoices() {
  const [patient, setPatient] = useState<any>(null);
  const charges = useApi<any[]>(patient ? "/billing/v1/charges" : null, { patient_id: patient?.id });
  const invoices = useApi<any[]>("/billing/v1/invoices", patient ? { patient_id: patient.id } : { status: "issued,partially_paid" });
  const act = useAction();
  const invoice = () => act.run(() => api("/billing/v1/invoices", { body: { patient_id: patient.id } }), "Invoice generated.").then(() => { charges.reload(); invoices.reload(); });
  const pay = (inv: any, method: string) => act.run(() => api(`/billing/v1/invoices/${inv.id}/payments`, { body: { amount: inv.balance, method } }), "Payment recorded.").then(invoices.reload);
  return (
    <>
      <PageHead title="Invoices" intro={patient ? `${patient.first_name} ${patient.last_name} (${patient.mrn})` : "Unpaid invoices across the hospital."}
        actions={patient && <button className="secondary" onClick={() => setPatient(null)}>All unpaid invoices</button>} />
      <Feedback error={act.error ?? invoices.error} message={act.message} />
      {!patient && <div className="section"><PatientPicker onPick={setPatient} label="Open a patient's account" /></div>}
      {patient && <div className="section"><h2>Charges not yet invoiced</h2>
        <Table rows={charges.data} empty="No open charges." cols={[{ head: "Added", cell: (c: any) => dateTime(c.created_at) },
          { head: "Item", cell: (c: any) => c.description }, { head: "Qty", cell: (c: any) => c.quantity },
          { head: "Amount", cell: (c: any) => inr(c.amount) }, { head: "Insurance", cell: (c: any) => c.insurance_covered ? "Covered" : "Not covered" }]} />
        {!!charges.data?.length && <button style={{ marginTop: 10 }} onClick={invoice} disabled={act.busy}>Generate invoice</button>}</div>}
      <Table rows={invoices.data} empty="No invoices." cols={[
        { head: "Invoice", cell: (i: any) => i.invoice_number }, { head: "Issued", cell: (i: any) => day(i.issued_at) },
        { head: "Type", cell: (i: any) => i.type.toUpperCase() }, { head: "Total", cell: (i: any) => inr(i.total) },
        { head: "Balance", cell: (i: any) => inr(i.balance) }, { head: "Status", cell: (i: any) => <Pill value={i.status} /> },
        { head: "", cell: (i: any) => i.balance > 0 ? <div className="row"><button className="secondary" onClick={() => pay(i, "upi")}>Paid by UPI</button>
          <button className="secondary" onClick={() => pay(i, "card")}>Paid by card</button></div> : null }]} />
    </>
  );
}

const DOCS = ["invoice", "prescription", "id_proof", "insurance_card", "discharge_summary", "admission_note", "lab_reports", "preauthorisation"];

export function Claims() {
  const invoices = useApi<any[]>("/billing/v1/invoices");
  const [inv, setInv] = useState("");
  const [docs, setDocs] = useState<string[]>(["invoice", "id_proof", "insurance_card"]);
  const act = useAction();
  const [res, setRes] = useState<any>(null);
  const check = async () => setRes(await act.run(() => api("/agents/v1/agents/billing_insurance/run",
    { body: { intent: "claim_precheck", params: { invoice_id: inv, documents: docs } } })));
  return (
    <>
      <PageHead title="Insurance claims" intro="Pre-check a claim before submission. Submitting a ready claim needs your approval." />
      <div className="section">
        <label>Invoice<select value={inv} onChange={(e) => setInv(e.target.value)}><option value="">Choose…</option>
          {invoices.data?.map((i) => <option key={i.id} value={i.id}>{i.invoice_number}, {i.type.toUpperCase()}, {inr(i.total)}</option>)}</select></label>
        <fieldset style={{ border: "none", padding: 0, marginTop: 10 }}><legend>Documents received</legend>
          <div className="row">{DOCS.map((d) => <label key={d} className="check"><input type="checkbox" checked={docs.includes(d)}
            onChange={(e) => setDocs(e.target.checked ? [...docs, d] : docs.filter((x) => x !== d))} />{label(d)}</label>)}</div></fieldset>
        <button style={{ marginTop: 10 }} disabled={!inv || act.busy} onClick={check}>Run pre-check</button>
      </div>
      <Feedback error={act.error} />
      {res && <div className={`notice ${res.status === "needs_approval" ? "ok" : "attention"}`} style={{ whiteSpace: "pre-wrap" }}>
        {res.message}{res.status === "needs_approval" && <p><a href="/approvals">Approve submission in Approvals</a></p>}<Citations items={res.citations} /><AiNote /></div>}
    </>
  );
}
