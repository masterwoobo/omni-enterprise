"use client";

import { useAuth } from "@/lib/auth";
import { useRouter } from "next/navigation";

export default function SettingsPage() {
  const { user, setToken } = useAuth();
  const router = useRouter();
  if (!user) return null;

  const logout = () => {
    setToken(null);
    router.push("/login");
  };

  return (
    <div className="max-w-3xl space-y-6">
      <h1 className="text-2xl font-semibold text-navy">Settings</h1>

      <section className="bg-white border border-slate-200 rounded-lg p-6">
        <h2 className="text-sm uppercase tracking-wider text-slate-500 font-semibold mb-4">
          Identity
        </h2>
        <dl className="grid grid-cols-2 gap-y-2 text-sm">
          <dt className="text-slate-500">Email</dt>
          <dd>{user.email}</dd>
          <dt className="text-slate-500">User ID</dt>
          <dd className="font-mono text-xs">{user.user_id}</dd>
          <dt className="text-slate-500">Org</dt>
          <dd className="font-mono text-xs">{user.org_id}</dd>
          <dt className="text-slate-500">Org role</dt>
          <dd>
            <span className="pill-admin">{user.org_role}</span>
          </dd>
        </dl>
      </section>

      <section className="bg-white border border-slate-200 rounded-lg p-6">
        <h2 className="text-sm uppercase tracking-wider text-slate-500 font-semibold mb-4">
          Workspaces
        </h2>
        <ul className="divide-y divide-slate-100">
          {user.workspaces.map((ws) => (
            <li key={ws.workspace_id} className="py-3 flex items-center justify-between">
              <span className="font-mono text-xs">{ws.workspace_id}</span>
              <div className="flex items-center gap-2">
                <span className="pill bg-slate-100 text-slate-700">{ws.role}</span>
                <span className="text-xs text-slate-500">{ws.team_ids.length} teams</span>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section className="bg-white border border-slate-200 rounded-lg p-6">
        <h2 className="text-sm uppercase tracking-wider text-slate-500 font-semibold mb-3">
          Roadmap (Phase 2)
        </h2>
        <ul className="text-sm text-slate-600 list-disc list-inside space-y-1.5">
          <li>SSO sign-in (SAML / OIDC) — replaces this token-paste flow</li>
          <li>SCIM auto-provisioning</li>
          <li>Per-Org default visibility & approval-policy settings</li>
          <li>Org region lock (read-only after first upload)</li>
          <li>BYOK · customer-managed KMS keys</li>
        </ul>
      </section>

      <button onClick={logout} className="btn-ghost">
        Sign out
      </button>
    </div>
  );
}
