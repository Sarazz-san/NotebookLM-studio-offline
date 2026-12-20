import type { Artifact, Notebook } from "./types";

export class ApiError extends Error { constructor(public status: number, message: string) { super(message); } }
async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    if (response.status === 401 || response.status === 403 || response.status === 503) throw new ApiError(response.status, "SESSION_EXPIRED");
    const body = await response.json().catch(() => ({}));
    throw new ApiError(response.status, body.detail ?? "La requête a échoué.");
  }
  return response.json() as Promise<T>;
}
export const api = {
  authStatus: () => request<{ authenticated: boolean }>("/api/auth/status"),
  login: () => request<{ authenticated: boolean }>("/api/auth/login", { method: "POST" }),
  logout: () => request<{ authenticated: boolean }>("/api/auth/logout", { method: "POST" }),
  notebooks: (refresh = false) => request<Notebook[]>(`/api/notebooks${refresh ? "?refresh=true" : ""}`),
  artifacts: (id: string, refresh = false) => request<Artifact[]>(`/api/notebooks/${encodeURIComponent(id)}/artifacts${refresh ? "?refresh=true" : ""}`),
  download: (notebook_id: string, artifact_ids: string[], confirm_heavy = false) => request<{ job_id: string }>("/api/artifacts/download", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ notebook_id, artifact_ids, confirm_heavy }) }),
  job: (id: string) => request<{ state: string; downloaded: number; total: number; failures: { id: string; type: string; cause: string }[] }>(`/api/jobs/${id}`)
};
