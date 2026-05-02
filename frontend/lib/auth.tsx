"use client";
// Lightweight auth context. Phase 2 wires this to SSO; Phase 1 uses a manual
// token paste for dev (output of `omni mint-token`).

import { createContext, useContext, useEffect, useState, ReactNode } from "react";
import { tenancy, type WhoAmI } from "./api";

interface AuthState {
  user: WhoAmI | null;
  loading: boolean;
  error: string | null;
  setToken: (token: string | null) => void;
  reload: () => Promise<void>;
  activeWorkspaceId: string | null;
  setActiveWorkspaceId: (id: string | null) => void;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<WhoAmI | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeWorkspaceId, setActiveWsId] = useState<string | null>(null);

  const reload = async () => {
    setLoading(true);
    setError(null);
    try {
      const me = await tenancy.whoami();
      setUser(me);
      if (!activeWorkspaceId && me.workspaces.length > 0) {
        setActiveWsId(me.workspaces[0].workspace_id);
      }
    } catch (e: any) {
      setError(e?.detail ?? e?.message ?? "auth failed");
      setUser(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (typeof window !== "undefined" && window.localStorage.getItem("omni_token")) {
      reload();
    } else {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const setToken = (token: string | null) => {
    if (token) window.localStorage.setItem("omni_token", token);
    else window.localStorage.removeItem("omni_token");
    reload();
  };

  return (
    <Ctx.Provider
      value={{ user, loading, error, setToken, reload, activeWorkspaceId, setActiveWorkspaceId: setActiveWsId }}
    >
      {children}
    </Ctx.Provider>
  );
}

export function useAuth() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used within AuthProvider");
  return v;
}
