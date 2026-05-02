"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { tenancy, type WorkspaceOut } from "@/lib/api";

export default function WorkspaceSwitcher() {
  const { user, activeWorkspaceId, setActiveWorkspaceId } = useAuth();
  const [workspaces, setWorkspaces] = useState<WorkspaceOut[]>([]);

  useEffect(() => {
    if (user) tenancy.listWorkspaces().then(setWorkspaces).catch(() => {});
  }, [user]);

  if (!user) return null;

  return (
    <select
      value={activeWorkspaceId ?? ""}
      onChange={(e) => setActiveWorkspaceId(e.target.value || null)}
      className="bg-navy text-gold-light text-sm rounded px-3 py-1.5 border border-navy-light focus:outline-none focus:ring-1 focus:ring-gold"
    >
      <option value="">Select workspace…</option>
      {workspaces.map((w) => (
        <option key={w.id} value={w.id}>
          {w.name}
        </option>
      ))}
    </select>
  );
}
