import type { Artifact, Notebook } from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export type CatalogSource = "remote" | "local";

async function request<T>(url: string, init?: RequestInit): Promise<{ data: T; source: CatalogSource; complete: boolean }> {
  const response = await fetch(url, init);
  if (!response.ok) {
    const body = await response.json().catch(() => ({} as { detail?: string }));
    const detail = typeof body.detail === "string" ? body.detail : "La requête a échoué.";
    throw new ApiError(response.status, detail);
  }
  const source = response.headers.get("X-Studio-Catalog") === "local" ? "local" : "remote";
  const complete = response.headers.get("X-Studio-Catalog-Complete") !== "false";
  return { data: await response.json() as T, source, complete };
}

export const api = {
  authStatus: () => request<{ authenticated: boolean }>("/api/auth/status").then((result) => result.data),
  login: () => request<{ authenticated: boolean }>("/api/auth/login", { method: "POST" }).then((result) => result.data),
  logout: () => request<{ authenticated: boolean }>("/api/auth/logout", { method: "POST" }).then((result) => result.data),
  notebooks: (refresh = false) => request<Notebook[]>(`/api/notebooks${refresh ? "?refresh=true" : ""}`),
  artifacts: (id: string, refresh = false) => request<Artifact[]>(`/api/notebooks/${encodeURIComponent(id)}/artifacts${refresh ? "?refresh=true" : ""}`),
  download: (notebook_id: string, artifact_ids: string[], confirm_heavy = false) =>
    request<{ job_id: string }>("/api/artifacts/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ notebook_id, artifact_ids, confirm_heavy }),
    }).then((result) => result.data),
  job: (id: string) => request<{ state: string; downloaded: number; total: number; failures: { id: string; type: string; cause: string }[]; error?: string | null }>(`/api/jobs/${id}`).then((result) => result.data),
};
