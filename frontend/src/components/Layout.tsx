import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/hooks";
import { label } from "../lib/format";

export const NAV: Record<string, { to: string; text: string; badge?: "approvals" }[]> = {
  patient: [{ to: "/patient", text: "Home" }, { to: "/patient/book", text: "Book an appointment" },
    { to: "/patient/appointments", text: "My appointments" }, { to: "/patient/records", text: "My records" },
    { to: "/patient/lab", text: "Lab reports" }, { to: "/patient/bills", text: "Bills" },
    { to: "/patient/assistant", text: "Assistant" }, { to: "/patient/profile", text: "Profile and consent" }],
  doctor: [{ to: "/doctor", text: "Today's patients" }, { to: "/doctor/chart", text: "Patient chart" },
    { to: "/doctor/alerts", text: "Critical results" }, { to: "/approvals", text: "Approvals", badge: "approvals" },
    { to: "/assistant", text: "Assistant" }],
  nurse: [{ to: "/nurse", text: "Triage queue" }, { to: "/nurse/vitals", text: "Record vitals" },
    { to: "/beds", text: "Beds and admissions" }],
  receptionist: [{ to: "/reception", text: "Today's arrivals" }, { to: "/reception/register", text: "Register patient" },
    { to: "/reception/book", text: "Book for a patient" }],
  lab_technician: [{ to: "/lab", text: "Lab worklist" }],
  pharmacist: [{ to: "/pharmacy", text: "Prescriptions" }, { to: "/pharmacy/stock", text: "Stock" },
    { to: "/approvals", text: "Approvals", badge: "approvals" }],
  billing_officer: [{ to: "/billing", text: "Invoices" }, { to: "/billing/claims", text: "Insurance claims" },
    { to: "/approvals", text: "Approvals", badge: "approvals" }],
  admin: [{ to: "/admin", text: "Hospital dashboard" }, { to: "/admin/users", text: "Users and roles" },
    { to: "/admin/doctors", text: "Departments and doctors" }, { to: "/beds", text: "Beds and wards" },
    { to: "/admin/agents", text: "AI agents" }, { to: "/admin/system", text: "System health" },
    { to: "/admin/knowledge", text: "Knowledge base" }],
  sre: [{ to: "/admin/system", text: "System health" }],
};

export default function Layout() {
  const { user, signOut } = useAuth();
  const approver = NAV[user!.role]?.some((n) => n.badge);
  const { data } = useApi<any[]>(approver ? "/agents/v1/approvals" : null);
  return (
    <div className="shell">
      <nav className="nav" aria-label="Main">
        <div className="brand">CityCare<small>Multi-Specialty Hospital</small></div>
        {NAV[user!.role]?.map((n) => (
          <NavLink key={n.to} to={n.to} end>
            {n.text}{n.badge && data?.length ? <span className="badge" aria-label={`${data.length} waiting`}>{data.length}</span> : null}
          </NavLink>
        ))}
        <div className="who">
          <div>{user!.display_name}</div>
          <div className="small">{label(user!.role)}</div>
          <button className="link" style={{ color: "var(--nav-ink)" }} onClick={signOut}>Sign out</button>
        </div>
      </nav>
      <main><Outlet /></main>
    </div>
  );
}
