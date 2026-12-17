import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { HOME } from "../App";

const SIGNS = [["GMED", "General Medicine"], ["CARD", "Cardiology"], ["DERM", "Dermatology"], ["PAED", "Paediatrics"],
  ["ORTH", "Orthopaedics"], ["EMER", "Emergency, open 24 hours"]];

export default function Login() {
  const { signIn } = useAuth();
  const nav = useNavigate();
  const [username, setU] = useState("");
  const [password, setP] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await signIn(username, password);
      const role = JSON.parse(sessionStorage.getItem("citycare.session")!).user.role;
      nav(HOME[role] ?? "/");
    } catch (err) { setError(errorText(err)); } finally { setBusy(false); }
  }
  return (
    <div className="login">
      <div className="panel">
        <h1>Sign in to CityCare</h1>
        <p className="muted">Patients, doctors and hospital staff use the same sign-in. You'll see the tools for your role.</p>
        <form className="stack" onSubmit={submit}>
          <label>Username<input autoComplete="username" value={username} onChange={(e) => setU(e.target.value)} required /></label>
          <label>Password<input type="password" autoComplete="current-password" value={password} onChange={(e) => setP(e.target.value)} required /></label>
          {error && <div className="notice error" role="alert">{error}</div>}
          <button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        </form>
        <p style={{ marginTop: 20 }}>New patient? <Link to="/register">Create a patient account</Link></p>
        <p className="small muted">Demonstration system with synthetic data only. Never enter real patient information.</p>
      </div>
      <div className="signage" aria-hidden="true">
        {SIGNS.map(([code, name]) => <div key={code}><i style={{ background: `var(--dept-${code})` }} />{name}</div>)}
      </div>
    </div>
  );
}
