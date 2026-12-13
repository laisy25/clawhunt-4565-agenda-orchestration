import type { Draft, Guest, Timeline, Validation } from "./types";

// 桌面端与后端同源；开发时由 vite 代理到 127.0.0.1:8456
const BASE = "";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${BASE}/api/v1${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!resp.ok) {
    const body = await resp.json().catch(() => ({}));
    throw new Error(body.message || `请求失败：${resp.status}`);
  }
  if (resp.status === 204) return undefined as T;
  return (await resp.json()) as T;
}

export const api = {
  events: () => req<Array<{ id: string; name: string }>>("/events"),
  draft: (eventId: string) => req<Draft>(`/events/${eventId}/agenda/draft`),
  validate: (eventId: string) =>
    req<Validation>(`/events/${eventId}/agenda/validate`, { method: "POST" }),
  day: (eventId: string, date: string) =>
    req<{ date: string; sessions: Draft["sessions"] }>(`/events/${eventId}/views/day/${date}`),
  timeline: (eventId: string, date: string) =>
    req<Timeline>(`/events/${eventId}/views/timeline/${date}`),
  guests: (eventId: string, tag?: string, status?: string) => {
    const q = new URLSearchParams();
    if (tag) q.set("tag", tag);
    if (status) q.set("status", status);
    const suffix = q.toString() ? `?${q.toString()}` : "";
    return req<Guest[]>(`/events/${eventId}/guests${suffix}`);
  },
  patchSession: (
    eventId: string,
    sessionId: string,
    patch: Record<string, string | null>,
  ) =>
    req<Draft["sessions"][number]>(`/events/${eventId}/sessions/${sessionId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  move: (
    eventId: string,
    body: { session_id: string; date?: string; area_id?: string; start?: string; end?: string },
  ) =>
    req<{ session: Draft["sessions"][number]; validation: Validation }>(
      `/events/${eventId}/agenda/move`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  swap: (eventId: string, a: string, b: string) =>
    req<{ sessions: Draft["sessions"]; validation: Validation }>(
      `/events/${eventId}/agenda/swap`,
      { method: "POST", body: JSON.stringify({ session_a: a, session_b: b }) },
    ),
  sync: (eventId: string) =>
    req<Record<string, unknown>>(`/events/${eventId}/sync/feishu`, {
      method: "POST",
      body: JSON.stringify({}),
    }),
};
