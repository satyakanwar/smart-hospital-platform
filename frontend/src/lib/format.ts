const TZ = "Asia/Kolkata";
export const dateTime = (iso?: string | null) => iso ? new Date(iso).toLocaleString("en-IN",
  { timeZone: TZ, weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "-";
export const time = (iso?: string | null) => iso ? new Date(iso).toLocaleTimeString("en-IN",
  { timeZone: TZ, hour: "numeric", minute: "2-digit" }) : "-";
export const day = (iso?: string | null) => iso ? new Date(iso).toLocaleDateString("en-IN",
  { timeZone: TZ, day: "numeric", month: "short", year: "numeric" }) : "-";
export const inr = (n?: number | null) => n === undefined || n === null ? "-" : "INR " + n.toLocaleString("en-IN",
  { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const todayISO = () => new Date().toLocaleDateString("en-CA", { timeZone: TZ });
export const plusDaysISO = (n: number) => new Date(Date.now() + n * 864e5).toLocaleDateString("en-CA", { timeZone: TZ });
export const label = (s?: string | null) => (s ?? "").replace(/_/g, " ");
