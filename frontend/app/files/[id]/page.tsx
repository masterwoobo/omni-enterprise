"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import { files, type FileOut, type Visibility } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function FileDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const { user } = useAuth();
  const [file, setFile] = useState<FileOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!params?.id) return;
    setLoading(true);
    files.get(params.id)
      .then(setFile)
      .catch((e) => setErr(e?.detail ?? "not found"))
      .finally(() => setLoading(false));
  }, [params?.id]);

  if (loading) return <div className="text-slate-400">Loading…</div>;
  if (err) return <div className="text-rose-600 bg-rose-50 p-4 rounded">{err}</div>;
  if (!file) return null;

  const isOwner = file.owner_id === user?.user_id;
  const canEdit = isOwner || user?.org_role === "owner" || user?.org_role === "admin";

  const setVisibility = async (v: Visibility) => {
    setBusy(true);
    try {
      const next = await files.setVisibility(file.id, v);
      setFile(next);
    } catch (e: any) {
      alert(`Failed: ${e?.detail ?? e?.message}`);
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!confirm("Delete this file? Soft-delete only — recoverable from audit log.")) return;
    setBusy(true);
    try {
      await files.delete(file.id);
      router.push("/files");
    } catch (e: any) {
      alert(`Failed: ${e?.detail ?? e?.message}`);
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6 max-w-4xl">
      <Link href="/files" className="text-sm">
        ← Back to files
      </Link>

      <header className="bg-white border border-slate-200 rounded-lg p-6">
        <div className="flex items-start justify-between gap-4">
          <div className="flex-1">
            <h1 className="text-2xl font-semibold text-navy">{file.title || file.filename}</h1>
            <div className="text-xs text-slate-500 mt-1 font-mono">{file.filename}</div>
            <div className="mt-3 flex items-center gap-2 flex-wrap">
              <span className={`pill-${file.visibility}`}>{file.visibility}</span>
              <span className="pill bg-slate-100 text-slate-700">{file.mime}</span>
              <span className="pill bg-slate-100 text-slate-700">
                {(file.size_bytes / 1024).toFixed(1)} KB
              </span>
            </div>
          </div>
          {canEdit && (
            <button
              onClick={remove}
              disabled={busy}
              className="btn-ghost text-rose-700 border-rose-200 hover:bg-rose-50"
            >
              Delete
            </button>
          )}
        </div>
        {file.summary && (
          <p className="mt-4 text-slate-700 leading-relaxed">{file.summary}</p>
        )}
      </header>

      <section className="bg-white border border-slate-200 rounded-lg p-6">
        <h2 className="text-sm uppercase tracking-wider text-slate-500 font-semibold mb-4">
          Visibility
        </h2>
        <div className="flex gap-2 flex-wrap">
          {(["private", "team", "ws"] as const).map((v) => (
            <button
              key={v}
              onClick={() => setVisibility(v)}
              disabled={!canEdit || busy || file.visibility === v}
              className={`btn-ghost ${
                file.visibility === v ? "bg-navy text-white border-navy" : ""
              } ${!canEdit ? "opacity-50 cursor-not-allowed" : ""}`}
            >
              {v}
            </button>
          ))}
        </div>
        {!canEdit && (
          <p className="mt-3 text-xs text-slate-500">
            Only the owner or org admin can change visibility. Current owner: {file.owner_id.slice(0, 8)}…
          </p>
        )}
      </section>

      <section className="bg-white border border-slate-200 rounded-lg p-6">
        <h2 className="text-sm uppercase tracking-wider text-slate-500 font-semibold mb-3">
          Metadata
        </h2>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
          <dt className="text-slate-500">SHA256</dt>
          <dd className="font-mono text-xs break-all">{file.sha256}</dd>
          <dt className="text-slate-500">Workspace</dt>
          <dd className="font-mono text-xs">{file.workspace_id}</dd>
          {file.team_id && (
            <>
              <dt className="text-slate-500">Team</dt>
              <dd className="font-mono text-xs">{file.team_id}</dd>
            </>
          )}
          <dt className="text-slate-500">Created</dt>
          <dd>{new Date(file.created_at).toLocaleString()}</dd>
          <dt className="text-slate-500">Updated</dt>
          <dd>{new Date(file.updated_at).toLocaleString()}</dd>
        </dl>
      </section>
    </div>
  );
}
