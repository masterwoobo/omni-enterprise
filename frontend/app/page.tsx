"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/lib/auth";
import { files, type FileOut } from "@/lib/api";

export default function HomePage() {
  const { user, activeWorkspaceId } = useAuth();
  const [recent, setRecent] = useState<FileOut[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!user) return;
    setLoading(true);
    files.list(activeWorkspaceId ?? undefined, { limit: 5 })
      .then(setRecent)
      .catch(() => setRecent([]))
      .finally(() => setLoading(false));
  }, [user, activeWorkspaceId]);

  if (!user) return null;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-3xl font-light text-navy">
          Welcome back, <span className="font-semibold">{user.email.split("@")[0]}</span>
        </h1>
        <p className="text-sm text-slate-500 mt-1">
          {user.workspaces.length} workspace{user.workspaces.length !== 1 ? "s" : ""} accessible · org role{" "}
          <span className="font-semibold">{user.org_role}</span>
        </p>
      </header>

      <section className="bg-white rounded-lg border border-slate-200 p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-sm uppercase tracking-wider text-slate-500 font-semibold">Recent files</h2>
          <Link href="/files" className="text-sm font-medium">
            View all →
          </Link>
        </div>
        {loading ? (
          <div className="text-slate-400 text-sm">Loading…</div>
        ) : recent.length === 0 ? (
          <div className="text-slate-400 text-sm">
            No files yet. <Link href="/files">Upload one →</Link>
          </div>
        ) : (
          <ul className="divide-y divide-slate-100">
            {recent.map((f) => (
              <li key={f.id} className="py-3 flex items-center gap-3">
                <Link href={`/files/${f.id}`} className="flex-1 font-medium">
                  {f.title || f.filename}
                </Link>
                <span className={`pill-${f.visibility}`}>{f.visibility}</span>
                <span className="text-xs text-slate-400 w-20 text-right">
                  {(f.size_bytes / 1024).toFixed(1)} KB
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="grid grid-cols-3 gap-4">
        <StatCard label="Workspaces" value={user.workspaces.length} />
        <StatCard
          label="Teams"
          value={user.workspaces.reduce((a, w) => a + w.team_ids.length, 0)}
        />
        <StatCard label="Role" value={user.org_role} />
      </section>
    </div>
  );
}

function StatCard({ label, value }: { label: string; value: number | string }) {
  return (
    <div className="bg-white border border-slate-200 rounded-lg p-5">
      <div className="text-xs uppercase tracking-wider text-slate-500 font-semibold">{label}</div>
      <div className="text-3xl font-bold text-navy mt-1">{value}</div>
    </div>
  );
}
