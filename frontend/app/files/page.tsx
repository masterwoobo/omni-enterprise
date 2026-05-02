"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/lib/auth";
import { files, type FileOut } from "@/lib/api";

export default function FilesPage() {
  const { activeWorkspaceId } = useAuth();
  const [items, setItems] = useState<FileOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState("");
  const [vis, setVis] = useState<"all" | "private" | "team" | "ws">("all");

  useEffect(() => {
    setLoading(true);
    files.list(activeWorkspaceId ?? undefined, { limit: 100 })
      .then(setItems)
      .catch(() => setItems([]))
      .finally(() => setLoading(false));
  }, [activeWorkspaceId]);

  const visible = items.filter(
    (f) =>
      (vis === "all" || f.visibility === vis) &&
      (filter === "" ||
        f.filename.toLowerCase().includes(filter.toLowerCase()) ||
        (f.title ?? "").toLowerCase().includes(filter.toLowerCase()))
  );

  return (
    <div className="space-y-4">
      <header className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold text-navy">Files</h1>
        <button className="btn-primary opacity-50 cursor-not-allowed" disabled title="Phase 2 OMNI-005">
          Upload (Phase 2)
        </button>
      </header>

      <div className="flex gap-3 items-center bg-white border border-slate-200 rounded-lg p-3">
        <input
          type="text"
          placeholder="Search filename or title…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          className="flex-1 px-3 py-1.5 border border-slate-200 rounded text-sm focus:ring-1 focus:ring-navy outline-none"
        />
        <div className="flex gap-1">
          {(["all", "private", "team", "ws"] as const).map((v) => (
            <button
              key={v}
              onClick={() => setVis(v)}
              className={`px-3 py-1.5 rounded text-xs font-medium ${
                vis === v ? "bg-navy text-white" : "bg-slate-100 text-slate-700"
              }`}
            >
              {v}
            </button>
          ))}
        </div>
      </div>

      <div className="bg-white rounded-lg border border-slate-200 overflow-hidden">
        {loading ? (
          <div className="p-6 text-slate-400 text-sm">Loading…</div>
        ) : visible.length === 0 ? (
          <div className="p-12 text-center text-slate-400">No files match.</div>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="bg-slate-50 text-xs uppercase tracking-wider text-slate-600">
                <th className="text-left px-4 py-3">Title / Filename</th>
                <th className="text-left px-4 py-3">Visibility</th>
                <th className="text-right px-4 py-3">Size</th>
                <th className="text-right px-4 py-3">Created</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((f) => (
                <tr key={f.id} className="border-t border-slate-100 hover:bg-slate-50">
                  <td className="px-4 py-3">
                    <Link href={`/files/${f.id}`} className="font-medium">
                      {f.title || f.filename}
                    </Link>
                    {f.summary && <div className="text-xs text-slate-500 mt-0.5">{f.summary}</div>}
                  </td>
                  <td className="px-4 py-3">
                    <span className={`pill-${f.visibility}`}>{f.visibility}</span>
                  </td>
                  <td className="px-4 py-3 text-right text-slate-600">
                    {(f.size_bytes / 1024).toFixed(1)} KB
                  </td>
                  <td className="px-4 py-3 text-right text-slate-500 text-xs">
                    {new Date(f.created_at).toLocaleDateString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <p className="text-xs text-slate-400">
        Showing {visible.length} of {items.length} files visible to you. The visibility filter is the
        same one enforced server-side by <code className="font-mono">visible_files_filter()</code>.
      </p>
    </div>
  );
}
