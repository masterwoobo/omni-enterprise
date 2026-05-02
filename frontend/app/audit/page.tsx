"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { audit, type AuditOut } from "@/lib/api";

export default function AuditPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<AuditOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [days, setDays] = useState(7);

  useEffect(() => {
    setLoading(true);
    setErr(null);
    audit.list({ days, limit: 200 })
      .then(setRows)
      .catch((e) => setErr(e?.detail ?? "denied"))
      .finally(() => setLoading(false));
  }, [days]);

  const isAdmin = user?.org_role === "owner" || user?.org_role === "admin";
  if (!isAdmin) {
    return (
      <div className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg p-4">
        Audit log is admin-only. Your role: <b>{user?.org_role}</b>.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <header className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold text-navy">Audit log</h1>
        <div className="flex gap-1">
          {[1, 7, 30, 90].map((d) => (
            <button
              key={d}
              onClick={() => setDays(d)}
              className={`px-3 py-1.5 rounded text-xs font-medium ${
                days === d ? "bg-navy text-white" : "bg-slate-100 text-slate-700"
              }`}
            >
              {d}d
            </button>
          ))}
        </div>
      </header>

      {err && <div className="text-rose-600 bg-rose-50 p-3 rounded text-sm">{err}</div>}

      <div className="bg-white border border-slate-200 rounded-lg overflow-hidden">
        {loading ? (
          <div className="p-6 text-slate-400 text-sm">Loading…</div>
        ) : rows.length === 0 ? (
          <div className="p-12 text-center text-slate-400">No audit rows in window.</div>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="bg-slate-50 text-xs uppercase tracking-wider text-slate-600">
                <th className="text-left px-4 py-3">When</th>
                <th className="text-left px-4 py-3">Who</th>
                <th className="text-left px-4 py-3">Action</th>
                <th className="text-left px-4 py-3">Resource</th>
                <th className="text-left px-4 py-3">Result</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="border-t border-slate-100 hover:bg-slate-50">
                  <td className="px-4 py-2.5 text-xs text-slate-500 font-mono whitespace-nowrap">
                    {new Date(r.created_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-2.5">{r.actor_email ?? "system"}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{r.action}</td>
                  <td className="px-4 py-2.5 text-xs">
                    <span className="text-slate-500">{r.resource_type}</span>{" "}
                    {r.resource_id && <span className="font-mono">{r.resource_id.slice(0, 8)}…</span>}
                  </td>
                  <td className="px-4 py-2.5">
                    <span
                      className={`pill ${
                        r.result === "ok"
                          ? "bg-green-100 text-green-800"
                          : r.result === "denied"
                          ? "bg-rose-100 text-rose-800"
                          : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      {r.result}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <p className="text-xs text-slate-400">
        Showing {rows.length} rows from past {days} days. Audit log is append-only and partitioned by month.
        Customer admins can download the full log via API at any time (no vendor approval required).
      </p>
    </div>
  );
}
