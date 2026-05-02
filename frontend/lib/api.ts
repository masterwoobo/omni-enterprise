// Typed API client for Phase 1 backend.
// Mirrors the OpenAPI surface of omni/api/*_router.py exactly.

export type Visibility = "private" | "team" | "ws";
export type OrgRole = "owner" | "admin" | "member" | "guest" | "service";

export interface WhoAmI {
  user_id: string;
  email: string;
  org_id: string;
  org_role: OrgRole;
  workspaces: Array<{
    workspace_id: string;
    role: "admin" | "member" | "viewer";
    team_ids: string[];
  }>;
}

export interface WorkspaceOut {
  id: string;
  slug: string;
  name: string;
  description?: string | null;
}

export interface TeamOut {
  id: string;
  workspace_id: string;
  slug: string;
  name: string;
}

export interface FileOut {
  id: string;
  workspace_id: string;
  team_id: string | null;
  owner_id: string;
  visibility: Visibility;
  filename: string;
  mime: string;
  size_bytes: number;
  sha256: string;
  title?: string | null;
  summary?: string | null;
  created_at: string;
  updated_at: string;
}

export interface AuditOut {
  id: string;
  org_id: string;
  workspace_id?: string | null;
  actor_id?: string | null;
  actor_email?: string | null;
  action: string;
  resource_type: string;
  resource_id?: string | null;
  result: "ok" | "denied" | "error";
  details: Record<string, unknown>;
  created_at: string;
}

// ──────────────────────────────────────────────────────────────────────── //

class ApiError extends Error {
  constructor(public status: number, public detail: string) {
    super(`${status}: ${detail}`);
  }
}

interface FetchOpts extends RequestInit {
  workspaceId?: string;
}

async function call<T>(path: string, opts: FetchOpts = {}): Promise<T> {
  const token =
    typeof window === "undefined"
      ? process.env.OMNI_TOKEN
      : window.localStorage.getItem("omni_token");

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(opts.headers as Record<string, string>),
  };
  if (token) headers["Authorization"] = `Bearer ${token}`;
  if (opts.workspaceId) headers["X-Workspace-Id"] = opts.workspaceId;

  const res = await fetch(`/api${path}`, { ...opts, headers });
  if (!res.ok) {
    const text = await res.text();
    let detail = text;
    try {
      detail = JSON.parse(text).detail ?? text;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as unknown as T;
  return res.json() as Promise<T>;
}

// ──────────────────────────────────────────────────────────────────────── //
// Tenancy
// ──────────────────────────────────────────────────────────────────────── //

export const tenancy = {
  whoami: () => call<WhoAmI>("/tenancy/whoami"),
  listWorkspaces: () => call<WorkspaceOut[]>("/tenancy/workspaces"),
  createWorkspace: (body: { slug: string; name: string; description?: string }) =>
    call<WorkspaceOut>("/tenancy/workspaces", { method: "POST", body: JSON.stringify(body) }),
  listTeams: (wsId: string) => call<TeamOut[]>(`/tenancy/workspaces/${wsId}/teams`),
  createTeam: (body: { workspace_id: string; slug: string; name: string }) =>
    call<TeamOut>("/tenancy/teams", { method: "POST", body: JSON.stringify(body) }),
};

// ──────────────────────────────────────────────────────────────────────── //
// Files
// ──────────────────────────────────────────────────────────────────────── //

export const files = {
  list: (workspaceId?: string, opts: { limit?: number; offset?: number } = {}) => {
    const params = new URLSearchParams();
    if (workspaceId) params.set("workspace_id", workspaceId);
    if (opts.limit) params.set("limit", String(opts.limit));
    if (opts.offset) params.set("offset", String(opts.offset));
    const q = params.toString();
    return call<FileOut[]>(`/files${q ? "?" + q : ""}`);
  },
  get: (id: string) => call<FileOut>(`/files/${id}`),
  setVisibility: (id: string, visibility: Visibility) =>
    call<FileOut>(`/files/${id}/visibility`, {
      method: "PATCH",
      body: JSON.stringify({ visibility }),
    }),
  grantACL: (id: string, body: { user_id: string; permission: "view" | "comment" | "edit" }) =>
    call<{ ok: boolean; acl_id: string }>(`/files/${id}/acl`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  delete: (id: string) => call<void>(`/files/${id}`, { method: "DELETE" }),
};

// ──────────────────────────────────────────────────────────────────────── //
// Audit
// ──────────────────────────────────────────────────────────────────────── //

export const audit = {
  list: (filters: {
    actor?: string;
    action?: string;
    resource_type?: string;
    days?: number;
    limit?: number;
    offset?: number;
  } = {}) => {
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v !== undefined) params.set(k, String(v));
    });
    const q = params.toString();
    return call<AuditOut[]>(`/audit${q ? "?" + q : ""}`);
  },
};

export { ApiError };
