import { Navigate, Route, Routes } from "react-router-dom";
import Approvals from "./components/Approvals";
import Layout from "./components/Layout";
import { useAuth } from "./lib/auth";
import Login from "./pages/Login";
import Register from "./pages/Register";
import { Agents, Dashboard, Doctors, Knowledge, SystemHealth, Users } from "./pages/admin";
import { CriticalAlerts, DoctorToday, PatientChart, StaffAssistant } from "./pages/doctor";
import { BookAppointment, MyAppointments, MyBills, MyLab, MyRecords, PatientAssistant, PatientHome, Profile } from "./pages/patient";
import { Arrivals, Beds, BookForPatient, Claims, Invoices, LabWorklist, PharmacyQueue, RecordVitals, RegisterPatient, Stock,
  TriageQueue } from "./pages/staff";

export const HOME: Record<string, string> = {
  patient: "/patient", doctor: "/doctor", nurse: "/nurse", receptionist: "/reception", lab_technician: "/lab",
  pharmacist: "/pharmacy", billing_officer: "/billing", admin: "/admin", sre: "/admin/system",
};

const ROUTES: [string, JSX.Element, string[]][] = [
  ["/patient", <PatientHome />, ["patient"]], ["/patient/book", <BookAppointment />, ["patient"]],
  ["/patient/appointments", <MyAppointments />, ["patient"]], ["/patient/records", <MyRecords />, ["patient"]],
  ["/patient/lab", <MyLab />, ["patient"]], ["/patient/bills", <MyBills />, ["patient"]],
  ["/patient/assistant", <PatientAssistant />, ["patient"]], ["/patient/profile", <Profile />, ["patient"]],
  ["/doctor", <DoctorToday />, ["doctor"]], ["/doctor/chart", <PatientChart />, ["doctor"]],
  ["/doctor/alerts", <CriticalAlerts />, ["doctor"]], ["/assistant", <StaffAssistant />, ["doctor", "admin"]],
  ["/approvals", <Approvals />, ["doctor", "pharmacist", "billing_officer", "nurse", "admin"]],
  ["/nurse", <TriageQueue />, ["nurse"]], ["/nurse/vitals", <RecordVitals />, ["nurse"]], ["/beds", <Beds />, ["nurse", "admin"]],
  ["/reception", <Arrivals />, ["receptionist"]], ["/reception/register", <RegisterPatient />, ["receptionist"]],
  ["/reception/book", <BookForPatient />, ["receptionist"]], ["/lab", <LabWorklist />, ["lab_technician"]],
  ["/pharmacy", <PharmacyQueue />, ["pharmacist"]], ["/pharmacy/stock", <Stock />, ["pharmacist"]],
  ["/billing", <Invoices />, ["billing_officer"]], ["/billing/claims", <Claims />, ["billing_officer"]],
  ["/admin", <Dashboard />, ["admin"]], ["/admin/users", <Users />, ["admin"]], ["/admin/doctors", <Doctors />, ["admin"]],
  ["/admin/agents", <Agents />, ["admin"]], ["/admin/system", <SystemHealth />, ["admin", "sre"]],
  ["/admin/knowledge", <Knowledge />, ["admin"]],
];

export default function App() {
  const { user } = useAuth();
  if (!user) return (
    <Routes>
      <Route path="/register" element={<Register />} />
      <Route path="*" element={<Login />} />
    </Routes>
  );
  return (
    <Routes>
      <Route element={<Layout />}>
        {ROUTES.map(([path, el, roles]) => (
          <Route key={path} path={path} element={roles.includes(user.role) ? el : <Navigate to={HOME[user.role]} replace />} />
        ))}
        <Route path="*" element={<Navigate to={HOME[user.role] ?? "/"} replace />} />
      </Route>
    </Routes>
  );
}
