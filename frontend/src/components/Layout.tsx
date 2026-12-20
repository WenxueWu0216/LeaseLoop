import { NavLink, Navigate, Outlet } from "react-router-dom";

import type { Capability } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { useMembership } from "../auth/permissions";

const LINKS: readonly (readonly [string, string, Capability])[] = [
  ["/inbox", "Inbox", "records.read"],
  ["/prospects", "Prospects", "records.read"],
  ["/calendar", "Tours", "records.read"],
  ["/units", "Availability", "inventory.read"],
  ["/team", "Team", "team.view"],
  ["/access-log", "Access log", "access_log.view"],
];

export function Layout() {
  const { me, loading, logout, selectOrg } = useAuth();
  const membership = useMembership();
  if (loading) return <p className="p-6 text-slate-500">Loading…</p>;
  if (!me) return <Navigate to="/login" replace />;
  const can = new Set(membership?.capabilities ?? []);

  return (
    <div className="flex h-screen flex-col">
      <nav className="flex items-center gap-1 border-b bg-white px-4 py-2">
        <span className="mr-4 font-bold text-sky-700">LeaseLoop</span>
        {LINKS.filter(([, , cap]) => can.has(cap)).map(([to, label]) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              `rounded px-3 py-1.5 text-sm ${isActive ? "bg-sky-100 text-sky-800" : "text-slate-600 hover:bg-slate-100"}`
            }
          >
            {label}
          </NavLink>
        ))}
        <span className="ml-auto flex items-center gap-2 text-sm text-slate-500">
          {me.memberships.length > 1 ? (
            <select
              aria-label="Organization"
              className="rounded border px-2 py-1"
              value={String(membership?.organization.id ?? "")}
              onChange={(e) => selectOrg(e.target.value)}
            >
              {me.memberships.map((m) => (
                <option key={m.organization.id} value={m.organization.id}>{m.organization.name}</option>
              ))}
            </select>
          ) : (
            <span>{membership?.organization.name}</span>
          )}
          <span data-testid="role-label">· {membership?.role_label ?? "No access"}</span>
        </span>
        <button type="button" onClick={logout} className="ml-3 text-sm text-slate-600 hover:underline">
          Sign out
        </button>
      </nav>
      {me.memberships.length === 0 ? (
        <p className="p-6 text-slate-600">
          You're signed in as {me.email} but aren't a member of any organization yet. Ask an owner to invite you.
        </p>
      ) : (
        <main className="min-h-0 flex-1 overflow-auto">
          <Outlet />
        </main>
      )}
    </div>
  );
}

/** Wraps a route that needs a capability; others see a plain explanation, not a broken page. */
export function RequireCapability({ capability, children }: { capability: Capability; children: React.ReactNode }) {
  const membership = useMembership();
  if (!membership?.capabilities.includes(capability)) {
    return <p className="p-6 text-slate-600" role="alert">Your role ({membership?.role_label ?? "none"}) doesn't have access to this page.</p>;
  }
  return <>{children}</>;
}
