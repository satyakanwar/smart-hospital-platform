import { useState } from "react";
import { Link } from "react-router-dom";
import { Assistant } from "../../components/Assistant";
import { AiNote, Dept, Empty, Feedback, PageHead, Pill, Table, useDepartments } from "../../components/ui";
import { api } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { dateTime, day, inr, label, plusDaysISO } from "../../lib/format";
import { useAction, useApi } from "../../lib/hooks";

export function PatientHome() {
  const { user } = useAuth();
  // Only active bookings: cancelled future appointments must not hide the real next visit.
  const appts = useApi<any>("/appointment/v1/appointments", { upcoming: true, status: "booked", limit: 3 });
  const bills = useApi<any[]>("/billing/v1/invoices");
  const due = bills.data?.filter((b) => b.balance > 0) ?? [];
  const next = appts.data?.items?.filter((a: any) => a.status === "booked")[0];
  return (
    <>
      <PageHead title={`Hello, ${user!.display_name.split(" ")[0]}`} />
      {next ? (
        <div className="section">
          <h2>Your next appointment</h2>
          <p><Dept code={next.department_code} name={next.doctor_name} /> on <b>{dateTime(next.start_at)}</b></p>
          <p className="muted small">Please arrive 15 minutes early with photo ID and your insurance card.</p>
          <Link to="/patient/appointments">Reschedule or cancel</Link>
        </div>
      ) : (
        <div className="section"><h2>No upcoming appointments</h2>
          <p>Book online in a minute, or ask the assistant in your own words.</p>
          <div className="row"><Link to="/patient/book">Book an appointment</Link><Link to="/patient/assistant">Ask the assistant</Link></div>
        </div>
      )}
      {due.length > 0 && <div className="notice attention">You have {due.length} bill(s) with a balance due. <Link to="/patient/bills">View bills</Link></div>}
      <Feedback error={appts.error ?? bills.error} />
    </>
  );
}

export function BookAppointment({ forPatientId, onBooked }: { forPatientId?: string; onBooked?: () => void }) {
  const deps = useDepartments();
  const [dept, setDept] = useState("");
  const [date, setDate] = useState(plusDaysISO(1));
  const [part, setPart] = useState("");
  const [selected, setSelected] = useState<any>(null);
  const [reason, setReason] = useState("");
  const slots = useApi<any[]>(dept ? "/staff/v1/slots" : null, { department: dept, date, part_of_day: part, limit: 40 });
  const act = useAction();
  async function book() {
    const r = await act.run(() => api("/appointment/v1/appointments", {
      body: { slot_id: selected.id, reason: reason || undefined, patient_id: forPatientId } }),
      "Booked. A confirmation is on its way.");
    if (r) { setSelected(null); slots.reload(); onBooked?.(); }
  }
  return (
    <>
      {!forPatientId && <PageHead title="Book an appointment" intro="Choose a department and a day. Only free times are shown." />}
      <div className="section form">
        <label>Department<select value={dept} onChange={(e) => { setDept(e.target.value); setSelected(null); }}>
          <option value="">Choose…</option>
          {deps.data?.filter((d) => d.code !== "EMER").map((d) => <option key={d.code} value={d.code}>{d.name}</option>)}
        </select></label>
        <label>Day<input type="date" value={date} min={plusDaysISO(0)} onChange={(e) => setDate(e.target.value)} /></label>
        <label>Time of day<select value={part} onChange={(e) => setPart(e.target.value)}>
          <option value="">Any time</option><option value="morning">Morning</option><option value="afternoon">Afternoon</option></select></label>
      </div>
      <Feedback error={slots.error ?? act.error} loading={slots.loading} message={act.message} />
      {dept && slots.data && !slots.data.length && <Empty>No free times that day. Try another day or time of day.</Empty>}
      {slots.data && slots.data.length > 0 && (
        <div className="slot-list" role="listbox" aria-label="Free appointment times">
          {slots.data.map((s) => (
            <button key={s.id} role="option" aria-selected={selected?.id === s.id}
              className={`slot ${selected?.id === s.id ? "selected" : ""}`} style={{ ["--dept-color" as any]: `var(--dept-${s.department_code})` }}
              onClick={() => setSelected(s)}>
              <b>{dateTime(s.start_at)}</b><br />{s.doctor_name}
            </button>
          ))}
        </div>
      )}
      {selected && (
        <div className="section" style={{ marginTop: 16 }}>
          <h3>Confirm your booking</h3>
          <p><Dept code={selected.department_code} name={selected.department_name} /> with {selected.doctor_name}, {dateTime(selected.start_at)}</p>
          <label>Reason for the visit (optional)<input maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
          <div className="row" style={{ marginTop: 12 }}>
            <button onClick={book} disabled={act.busy}>Book this time</button>
            <button className="secondary" onClick={() => setSelected(null)}>Choose another time</button>
          </div>
        </div>
      )}
    </>
  );
}

export function MyAppointments() {
  // Upcoming active bookings are fetched on their own, so a long history can never push them off the page.
  const upcoming = useApi<any>("/appointment/v1/appointments", { upcoming: true, status: "booked,checked_in", limit: 50 });
  const history = useApi<any>("/appointment/v1/appointments", { limit: 20 });
  const reload = () => { upcoming.reload(); history.reload(); };
  const error = upcoming.error ?? history.error;
  const loading = upcoming.loading || history.loading;
  const past = history.data?.items?.filter((a: any) => !(a.status === "booked" && new Date(a.start_at) > new Date()));
  const act = useAction();
  const [moving, setMoving] = useState<any>(null);
  const slots = useApi<any[]>(moving ? "/staff/v1/slots" : null, { department: moving?.department_code, limit: 12 });
  const cancel = (a: any) => act.run(() => api(`/appointment/v1/appointments/${a.id}/cancel`, { body: { reason: "patient request" } }),
    "Appointment cancelled.").then(reload);
  const move = (slotId: string) => act.run(() => api(`/appointment/v1/appointments/${moving.id}/reschedule`,
    { method: "PUT", body: { new_slot_id: slotId } }), "Appointment moved.").then(() => { setMoving(null); reload(); });
  return (
    <>
      <PageHead title="My appointments" />
      <Feedback error={error ?? act.error} loading={loading} message={act.message} />
      <h2>Coming up</h2>
      <Table rows={upcoming.data?.items} empty="No upcoming appointments." cols={[
        { head: "When", cell: (a: any) => dateTime(a.start_at) },
        { head: "Department", cell: (a: any) => <Dept code={a.department_code} /> },
        { head: "Doctor", cell: (a: any) => a.doctor_name },
        { head: "Status", cell: (a: any) => <Pill value={a.status} /> },
        { head: "", cell: (a: any) => a.status === "booked" && new Date(a.start_at) > new Date() ? <div className="row">
            <button className="secondary" onClick={() => setMoving(a)}>Reschedule</button>
            <button className="secondary" onClick={() => cancel(a)} disabled={act.busy}>Cancel</button></div> : null },
      ]} />
      <h2 style={{ marginTop: 24 }}>Earlier and cancelled</h2>
      <Table rows={past} empty="Nothing here yet." cols={[
        { head: "When", cell: (a: any) => dateTime(a.start_at) },
        { head: "Department", cell: (a: any) => <Dept code={a.department_code} /> },
        { head: "Doctor", cell: (a: any) => a.doctor_name },
        { head: "Status", cell: (a: any) => <Pill value={a.status} /> },
      ]} />
      {moving && (
        <div className="section" style={{ marginTop: 16 }}>
          <h3>Move your {moving.department_code} appointment</h3>
          <div className="slot-list">{slots.data?.map((s) => (
            <button key={s.id} className="slot" style={{ ["--dept-color" as any]: `var(--dept-${s.department_code})` }}
              onClick={() => move(s.id)}><b>{dateTime(s.start_at)}</b><br />{s.doctor_name}</button>))}</div>
          <button className="link" onClick={() => setMoving(null)}>Keep the current time</button>
        </div>
      )}
    </>
  );
}

export function MyRecords() {
  const { user } = useAuth();
  const { data, error, loading } = useApi<any>(`/emr/v1/patients/${user!.patient_id}/summary`);
  return (
    <>
      <PageHead title="My records" intro="A summary of what your care team has recorded. Ask your doctor about anything you don't understand." />
      <Feedback error={error} loading={loading} />
      {data && <div className="grid2">
        <div className="section"><h2>Allergies</h2>{data.allergies.length ? data.allergies.map((a: any) =>
          <p key={a.id}><b>{a.substance}</b> <Pill value={a.severity} /> {a.reaction}</p>) : <Empty>No allergies recorded.</Empty>}</div>
        <div className="section"><h2>Latest vital signs</h2>{data.latest_vitals ? <p>
          {[["Pulse", "pulse_bpm", "bpm"], ["Blood pressure", "bp_systolic", ""], ["Oxygen", "spo2", "%"], ["Temperature", "temperature_c", "°C"]]
            .filter(([, k]) => data.latest_vitals[k] != null).map(([t, k, u]) => <span key={k}>{t}: <b>{k === "bp_systolic" ?
              `${data.latest_vitals.bp_systolic}/${data.latest_vitals.bp_diastolic}` : data.latest_vitals[k]}{u}</b><br /></span>)}
          <span className="small muted">Recorded {dateTime(data.latest_vitals.recorded_at)}</span></p> : <Empty>None recorded yet.</Empty>}</div>
        <div className="section"><h2>Prescriptions</h2>{data.prescriptions.length ? data.prescriptions.map((rx: any) => <div key={rx.id}>
          <p className="small muted">{day(rx.issued_at)} <Pill value={rx.status} /></p>
          <ul>{rx.items.map((i: any) => <li key={i.id}>{i.drug_name}: {i.dose_amount} {i.dose_unit}, {i.frequency_per_day} times a day for {i.duration_days} days</li>)}</ul></div>)
          : <Empty>No prescriptions.</Empty>}</div>
        <div className="section"><h2>Notes shared with you</h2>{data.shared_notes.length ? data.shared_notes.map((n: any) => <div key={n.id}>
          <p className="small muted">{label(n.note_type)}, {day(n.created_at)}</p><p style={{ whiteSpace: "pre-wrap" }}>{n.content}</p>
          {n.source === "ai_approved" && <p className="small muted">Prepared with AI assistance and approved by your doctor.</p>}</div>)
          : <Empty>Your doctor hasn't shared any notes yet.</Empty>}</div>
      </div>}
    </>
  );
}

export function MyLab() {
  const { data, error, loading } = useApi<any[]>("/lab/v1/lab/orders");
  return (
    <>
      <PageHead title="Lab reports" intro="Results appear here after your doctor has reviewed them." />
      <Feedback error={error} loading={loading} />
      {data && !data.length && <Empty>No released results yet.</Empty>}
      {data?.map((o) => (
        <div className="section" key={o.id}>
          <h3>{o.tests.join(", ")}, {day(o.resulted_at)}</h3>
          <Table rows={o.results} empty="" cols={[
            { head: "Test", cell: (r: any) => r.test_name }, { head: "Result", cell: (r: any) => `${r.value} ${r.unit}` },
            { head: "Usual range", cell: (r: any) => `${r.ref_low ?? ""} – ${r.ref_high ?? ""}` },
            { head: "", cell: (r: any) => <Pill value={r.flag} /> }]} />
        </div>
      ))}
    </>
  );
}

export function MyBills() {
  const { data, error, loading } = useApi<any[]>("/billing/v1/invoices");
  const [explain, setExplain] = useState<Record<string, string>>({});
  const act = useAction();
  async function ask(id: string) {
    const r = await act.run(() => api("/agents/v1/agents/billing_insurance/run", { body: { intent: "explain_invoice", params: { invoice_id: id } } }));
    if (r) setExplain({ ...explain, [id]: r.message });
  }
  async function pdf(id: string) {
    const r: Response = await api(`/billing/v1/invoices/${id}/pdf`, { raw: true });
    window.open(URL.createObjectURL(await r.blob()), "_blank");
  }
  return (
    <>
      <PageHead title="Bills" />
      <Feedback error={error ?? act.error} loading={loading} />
      {data && !data.length && <Empty>You have no bills.</Empty>}
      {data?.map((inv) => (
        <div className="section" key={inv.id}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h3>{inv.invoice_number} ({inv.type.toUpperCase()}), {day(inv.issued_at)}</h3><Pill value={inv.status} />
          </div>
          <p>Total <b>{inr(inv.total)}</b>, balance <b>{inr(inv.balance)}</b></p>
          <div className="row"><button className="secondary" onClick={() => pdf(inv.id)}>Open PDF</button>
            <button className="secondary" onClick={() => ask(inv.id)} disabled={act.busy}>Explain this bill</button></div>
          {explain[inv.id] && <div className="notice" style={{ marginTop: 12, whiteSpace: "pre-wrap" }}>{explain[inv.id]}<AiNote /></div>}
        </div>
      ))}
    </>
  );
}

export function PatientAssistant() {
  return (
    <>
      <PageHead title="Assistant" intro="Book, move or cancel appointments, or ask about the hospital. For emergencies call 108." />
      <Assistant intro="Hello. I can book, reschedule or cancel appointments and answer questions about CityCare. What do you need?"
        suggestions={["I need a skin doctor tomorrow morning", "What are the ICU visiting hours?", "Show my appointments", "Explain my bill"]} />
    </>
  );
}

export function Profile() {
  const { user } = useAuth();
  const p = useApi<any>(`/patient/v1/patients/${user!.patient_id}`);
  const prefs = useApi<any>("/agents/v1/memory/preferences");
  const act = useAction();
  const [f, setF] = useState<any>({});
  const save = () => act.run(() => api(`/patient/v1/patients/${user!.patient_id}`, { method: "PUT", body: f }), "Contact details saved.").then(p.reload);
  const setConsent = (t: string, granted: boolean) => act.run(() => api(`/patient/v1/patients/${user!.patient_id}/consents`,
    { method: "PUT", body: [{ consent_type: t, granted }] }), "Consent updated.").then(p.reload);
  const savePrefs = (body: any) => act.run(() => api("/agents/v1/memory/preferences", { method: "PUT", body }), "Preferences remembered.").then(prefs.reload);
  const forget = () => act.run(() => api("/agents/v1/memory/preferences", { method: "DELETE" }), "The assistant has forgotten your preferences.").then(prefs.reload);
  const c = (t: string) => p.data?.consents?.find((x: any) => x.consent_type === t)?.granted ?? false;
  return (
    <>
      <PageHead title="Profile and consent" />
      <Feedback error={p.error ?? act.error} message={act.message} />
      {p.data && <>
        <div className="section">
          <h2>Contact details</h2>
          <p className="muted small">{p.data.first_name} {p.data.last_name}, MRN {p.data.mrn}. To change your name or date of birth, visit reception.</p>
          <div className="form">
            <label>Mobile phone<input defaultValue={p.data.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /></label>
            <label>E-mail<input type="email" defaultValue={p.data.email ?? ""} onChange={(e) => setF({ ...f, email: e.target.value || null })} /></label>
            <label>City<input defaultValue={p.data.city ?? ""} onChange={(e) => setF({ ...f, city: e.target.value })} /></label>
            <label>Emergency contact<input defaultValue={p.data.emergency_contact_name ?? ""} onChange={(e) => setF({ ...f, emergency_contact_name: e.target.value })} /></label>
          </div>
          <button style={{ marginTop: 12 }} onClick={save} disabled={act.busy || !Object.keys(f).length}>Save contact details</button>
        </div>
        <div className="section">
          <h2>Consent</h2>
          {[["communications", "Appointment reminders and updates"], ["ai_assistance", "Help from the AI assistant"],
            ["long_term_memory", "Assistant remembers my non-medical preferences"]].map(([t, text]) =>
            <label key={t} className="check"><input type="checkbox" checked={c(t)} onChange={(e) => setConsent(t, e.target.checked)} /> {text}</label>)}
        </div>
        <div className="section">
          <h2>What the assistant remembers</h2>
          <p className="muted small">Only your language and reminder preferences, never medical information. You can clear it at any time.</p>
          {prefs.data?.stored ? <p>Language: {prefs.data.language ?? "-"}, reminders by {prefs.data.reminder_channel ?? "-"}</p> : <Empty>Nothing stored.</Empty>}
          <div className="row">
            <button className="secondary" disabled={!c("long_term_memory")} onClick={() => savePrefs({ language: p.data.preferred_language, reminder_channel: "sms" })}>Remember: SMS reminders</button>
            <button className="secondary" disabled={!c("long_term_memory")} onClick={() => savePrefs({ language: p.data.preferred_language, reminder_channel: "email" })}>Remember: e-mail reminders</button>
            <button className="secondary" onClick={forget}>Forget my preferences</button>
          </div>
        </div>
      </>}
    </>
  );
}
