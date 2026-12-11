import { BoqItem, DocumentItem, Observation, ScheduleRow } from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    throw new Error(`API ${res.status}: ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export async function getDocuments(projectId: string): Promise<DocumentItem[]> {
  return fetchJson(`/projects/${projectId}/documents`);
}

export async function getScheduleRows(projectId: string): Promise<ScheduleRow[]> {
  return fetchJson(`/projects/${projectId}/register/schedule`);
}

export async function getBoqItems(projectId: string): Promise<BoqItem[]> {
  return fetchJson(`/projects/${projectId}/register/boq`);
}

export async function getObservations(projectId: string): Promise<Observation[]> {
  return fetchJson(`/projects/${projectId}/observations`);
}

export async function runChecks(projectId: string): Promise<{ observation_count: number }> {
  return fetchJson(`/projects/${projectId}/run`, { method: "POST" });
}

export async function postDecision(
  observationId: string,
  payload: {
    action: "accept" | "reject" | "edit" | "comment";
    reason?: string;
    comment?: string;
    edited_severity?: string;
    edited_summary?: string;
    edited_action?: string;
  }
): Promise<void> {
  await fetchJson(`/observations/${observationId}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}
