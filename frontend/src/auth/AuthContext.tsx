import { useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useState } from "react";

import { api, refreshAccess, session } from "../api/client";
import { useMe } from "../api/hooks";
import type { Me } from "../api/types";

type Status = "checking" | "signed-out" | "signed-in";

type Auth = {
  me: Me | undefined;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  /** Start a session from an access token the server already issued (e.g. invite accept). */
  adoptSession: (access: string) => Promise<void>;
  /** Re-read the profile, e.g. after joining an organization. */
  reloadMe: () => Promise<void>;
  /** The X-Organization in use (null: the user's only org). */
  org: string | null;
  selectOrg: (id: string) => void;
  logout: () => Promise<void>;
};

const AuthContext = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const qc = useQueryClient();
  const [status, setStatus] = useState<Status>("checking");
  const [org, setOrg] = useState<string | null>(session.org);
  const me = useMe(status === "signed-in");

  useEffect(() => {
    // The access token doesn't survive a reload; the refresh cookie restores the session.
    let live = true;
    refreshAccess().then((ok) => live && setStatus(ok ? "signed-in" : "signed-out"));
    const stop = session.onExpired(() => {
      qc.clear();
      setStatus("signed-out");
    });
    return () => {
      live = false;
      stop();
    };
  }, [qc]);

  async function login(email: string, password: string) {
    const { access } = await api<{ access: string }>("/auth/login/", {
      method: "POST", json: { email, password },
    });
    await adoptSession(access);
  }

  async function reloadMe() {
    await qc.invalidateQueries({ queryKey: ["me"] });
  }

  async function adoptSession(access: string) {
    session.access = access;
    const profile = await api<Me>("/auth/me/");
    // Users in several orgs work in their first one; the header picks it on every call.
    session.org = profile.memberships.length > 1 ? String(profile.memberships[0].organization.id) : null;
    setOrg(session.org);
    qc.setQueryData(["me"], profile);
    setStatus("signed-in");
  }

  async function logout() {
    try {
      await api("/auth/logout/", { method: "POST" }); // revokes the refresh token server-side
    } finally {
      session.access = null;
      session.org = null;
      setOrg(null);
      qc.clear();
      setStatus("signed-out");
    }
  }

  // A session restored from the refresh cookie (reload, SSO) must also pick an org when
  // the user belongs to several, or the API can't tell which one is meant.
  const memberships = me.data?.memberships;
  useEffect(() => {
    if (!memberships) return;
    const ids = memberships.map((m) => String(m.organization.id));
    if (ids.length > 1 && !ids.includes(session.org ?? "")) session.org = ids[0];
    if (ids.length <= 1) session.org = null;
    setOrg(session.org);
  }, [memberships]);

  function selectOrg(id: string) {
    session.org = id;
    setOrg(id);
    // Everything cached was answered for the other org, and possibly another role.
    qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
  }

  const loading = status === "checking" || (status === "signed-in" && me.isLoading);
  return <AuthContext.Provider value={{ me: me.data, loading, login, adoptSession, reloadMe, org, selectOrg, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth(): Auth {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
