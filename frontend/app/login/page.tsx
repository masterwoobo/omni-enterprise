"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";

export default function LoginPage() {
  const { setToken } = useAuth();
  const router = useRouter();
  const [token, setT] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!token.trim()) {
      setErr("Token required");
      return;
    }
    setToken(token.trim());
    router.push("/");
  };

  return (
    <div className="min-h-screen bg-navy-dark flex items-center justify-center p-6">
      <div className="bg-white rounded-xl shadow-2xl p-10 w-full max-w-md">
        <div className="text-gold tracking-widest text-xs font-bold mb-3">OMNI</div>
        <h1 className="text-3xl font-light text-navy mb-2">
          Sign <span className="font-bold">in</span>
        </h1>
        <p className="text-sm text-slate-500 mb-6">
          Phase 1 dev login — paste a JWT from{" "}
          <code className="font-mono text-xs bg-slate-100 px-1.5 py-0.5 rounded">
            omni mint-token --user-email …
          </code>
          . Phase 2 replaces this with SSO.
        </p>

        <form onSubmit={submit} className="space-y-4">
          <textarea
            value={token}
            onChange={(e) => setT(e.target.value)}
            placeholder="eyJhbGciOiJIUzI1NiIs..."
            rows={4}
            className="w-full font-mono text-xs p-3 border border-slate-300 rounded focus:ring-1 focus:ring-navy focus:border-navy outline-none"
          />
          {err && <div className="text-sm text-rose-600">{err}</div>}
          <button type="submit" className="btn-primary w-full">
            Sign in
          </button>
        </form>

        <div className="mt-6 pt-6 border-t border-slate-200 text-xs text-slate-500 leading-relaxed">
          Demo accounts (after <code>make seed-demo</code>):
          <ul className="mt-2 space-y-0.5 font-mono">
            <li>henry@acme.com — Org Owner</li>
            <li>grace@acme.com — Org Admin</li>
            <li>alice@acme.com — Eng WS Admin</li>
            <li>zoe@globex.com — Cross-tenant test</li>
          </ul>
        </div>
      </div>
    </div>
  );
}
