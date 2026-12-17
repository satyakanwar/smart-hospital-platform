import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, loadSession, saveSession, setSignedOutHandler } from "./api";

export type User = { id: string; username: string; role: string; display_name: string; patient_id?: string; staff_id?: string };
type Ctx = { user: User | null; signIn: (u: string, p: string) => Promise<void>; signOut: () => void };
const AuthContext = createContext<Ctx>(null as any);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(loadSession()?.user ?? null);
  useEffect(() => { setSignedOutHandler(() => setUser(null)); }, []);
  async function signIn(username: string, password: string) {
    const r = await api("/identity/v1/auth/login", { body: { username, password } });
    saveSession({ access_token: r.access_token, refresh_token: r.refresh_token, user: r.user });
    setUser(r.user);
  }
  function signOut() {
    const s = loadSession();
    if (s) api("/identity/v1/auth/logout", { body: { refresh_token: s.refresh_token } }).catch(() => {});
    saveSession(null);
    setUser(null);
  }
  return <AuthContext.Provider value={{ user, signIn, signOut }}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
