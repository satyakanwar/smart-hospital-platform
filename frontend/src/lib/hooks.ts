import { useCallback, useEffect, useState } from "react";
import { api, errorText } from "./api";

export function useApi<T = any>(path: string | null, query?: Record<string, any>, deps: any[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const key = JSON.stringify(query ?? {});
  const reload = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    setError(null);
    try { setData(await api<T>(path, { query })); } catch (e) { setError(errorText(e)); } finally { setLoading(false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, key, ...deps]);
  useEffect(() => { reload(); }, [reload]);
  return { data, error, loading, reload, setData };
}

/** Runs an action, tracking busy state and turning failures into readable messages. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  async function run<T>(fn: () => Promise<T>, success?: string): Promise<T | undefined> {
    setBusy(true); setError(null); setMessage(null);
    try { const r = await fn(); if (success) setMessage(success); return r; }
    catch (e) { setError(errorText(e)); return undefined; }
    finally { setBusy(false); }
  }
  return { busy, error, message, run, setError, setMessage };
}
