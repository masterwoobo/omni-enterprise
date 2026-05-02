"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import WorkspaceSwitcher from "./WorkspaceSwitcher";

const NAV: Array<{ href: string; label: string; adminOnly?: boolean }> = [
  { href: "/", label: "Home" },
  { href: "/files", label: "Files" },
  { href: "/audit", label: "Audit", adminOnly: true },
  { href: "/settings", label: "Settings" },
];

export default function Shell({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  const pathname = usePathname();
  const router = useRouter();

  // Login is its own thing — no shell.
  if (pathname === "/login") return <>{children}</>;

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-screen text-slate-500 text-sm">
        Loading…
      </div>
    );
  }

  if (!user) {
    if (typeof window !== "undefined") router.push("/login");
    return null;
  }

  const isAdmin = user.org_role === "owner" || user.org_role === "admin";
  const visibleNav = NAV.filter((n) => !n.adminOnly || isAdmin);

  return (
    <div className="min-h-screen flex flex-col">
      <header className="bg-navy-dark text-white border-b border-navy">
        <div className="max-w-7xl mx-auto px-6 py-3 flex items-center gap-6">
          <Link href="/" className="text-gold-light font-semibold tracking-wide text-lg">
            OMNI
          </Link>
          <WorkspaceSwitcher />
          <nav className="flex-1 flex gap-2">
            {visibleNav.map((n) => (
              <Link
                key={n.href}
                href={n.href}
                className={`px-3 py-1.5 rounded text-sm font-medium transition-colors ${
                  pathname === n.href || pathname.startsWith(n.href + "/")
                    ? "bg-navy text-gold-light"
                    : "text-slate-200 hover:bg-navy"
                }`}
              >
                {n.label}
              </Link>
            ))}
          </nav>
          <div className="text-sm text-slate-300 flex items-center gap-3">
            <span>{user.email}</span>
            <span className={isAdmin ? "pill-admin" : "pill-private"}>{user.org_role}</span>
          </div>
        </div>
      </header>
      <main className="flex-1 max-w-7xl w-full mx-auto px-6 py-6">{children}</main>
      <footer className="text-center text-xs text-slate-400 py-4 border-t border-slate-200">
        Omni · Phase 1 skeleton · {process.env.NEXT_PUBLIC_API_URL}
      </footer>
    </div>
  );
}
