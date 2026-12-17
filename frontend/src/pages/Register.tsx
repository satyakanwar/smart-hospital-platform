import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { useAction } from "../lib/hooks";
import { Feedback } from "../components/ui";

const CONSENTS = [["treatment", "I consent to treatment and to CityCare keeping my health record"],
  ["communications", "Send me appointment reminders and updates by SMS or e-mail"],
  ["ai_assistance", "Let the AI assistant help me with bookings and questions"],
  ["long_term_memory", "Let the assistant remember my non-medical preferences (language, reminder channel)"]];

export default function Register() {
  const [f, setF] = useState<any>({ sex: "female", preferred_language: "en" });
  const [consent, setConsent] = useState<Record<string, boolean>>({ treatment: true, communications: true });
  const act = useAction();
  const [done, setDone] = useState(false);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value || undefined });
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const r = await act.run(() => api("/patient/v1/patients/self-register", { body: {
      ...f, consents: CONSENTS.map(([t]) => ({ consent_type: t, granted: !!consent[t] })) } }));
    if (r) setDone(true);
  }
  if (done) return <div className="login"><div className="panel"><h1>Your account is ready</h1>
    <p>You can now sign in with your username and password.</p><Link to="/login">Go to sign in</Link></div></div>;
  return (
    <main style={{ margin: "0 auto" }}>
      <h1>Create a patient account</h1>
      <p className="muted">We use these details to find your records and send reminders. Fields marked * are required.</p>
      <form className="form section" onSubmit={submit}>
        <label>First name *<input required onChange={set("first_name")} /></label>
        <label>Last name *<input required onChange={set("last_name")} /></label>
        <label>Date of birth *<input type="date" required onChange={set("date_of_birth")} /></label>
        <label>Sex *<select value={f.sex} onChange={set("sex")}><option value="female">Female</option><option value="male">Male</option><option value="other">Other</option></select></label>
        <label>Mobile phone *<input required placeholder="+91 98450 00000" onChange={set("phone")} /></label>
        <label>E-mail<input type="email" onChange={set("email")} /></label>
        <label>Insurance provider<input onChange={set("insurance_provider")} /></label>
        <label>Policy number<input onChange={set("insurance_number")} /></label>
        <label>Username *<input required minLength={3} onChange={set("username")} /></label>
        <label>Password * (at least 10 characters)<input type="password" required minLength={10} onChange={set("password")} /></label>
        <fieldset className="wide" style={{ border: "none", padding: 0 }}>
          {CONSENTS.map(([t, text]) => <label key={t} className="check"><input type="checkbox" checked={!!consent[t]}
            onChange={(e) => setConsent({ ...consent, [t]: e.target.checked })} /> {text}</label>)}
        </fieldset>
        <div className="wide"><Feedback error={act.error} /><button type="submit" disabled={act.busy || !consent.treatment}>Create account</button>
          {" "}<Link to="/login">I already have an account</Link></div>
      </form>
    </main>
  );
}
