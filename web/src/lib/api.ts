import { useCallback, useEffect, useRef, useState } from "react";

const cache = new Map<string, unknown>();

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path, { headers: { Accept: "application/json" } });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export interface Resource<T> {
  data: T | undefined;
  error: Error | undefined;
  loading: boolean;
  reload: () => void;
}

/** Fetch JSON with an in-memory cache, so going back to a screen shows data at once. */
export function useApi<T>(path: string, refreshMs = 0): Resource<T> {
  const [data, setData] = useState<T | undefined>(() => cache.get(path) as T | undefined);
  const [error, setError] = useState<Error>();
  const [loading, setLoading] = useState(!cache.has(path));
  const current = useRef(path);

  const load = useCallback(() => {
    current.current = path;
    setLoading(true);
    getJson<T>(path)
      .then((d) => {
        cache.set(path, d);
        if (current.current === path) {
          setData(d);
          setError(undefined);
        }
      })
      .catch((e: Error) => current.current === path && setError(e))
      .finally(() => current.current === path && setLoading(false));
  }, [path]);

  useEffect(() => {
    setData(cache.get(path) as T | undefined);
    load();
    if (!refreshMs) return;
    const id = window.setInterval(load, refreshMs);
    return () => window.clearInterval(id);
  }, [path, load, refreshMs]);

  return { data, error, loading, reload: load };
}

/** Change something on the server, then forget cached screens so they show the change. */
export async function send<T = unknown>(method: "POST" | "PUT" | "DELETE", path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  cache.clear();
  return res.json() as Promise<T>;
}

export async function requestJob(name: string): Promise<{ queued: boolean; reason?: string; demo?: boolean }> {
  const res = await fetch(`/api/jobs/${name}`, { method: "POST" });
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  return res.json();
}
