import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { ApiError, api } from "../api/client";
import type { InvitePreview, Organization, Role } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { ssoLoginUrl, useSsoConfig } from "../auth/useSso";

type AcceptResponse = { organization: Organization; role: Role; access: string | null };

function errorText(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong.";
  if (e.status === 401) return "That password is not right for this account.";
  if (e.status === 410) return "This invite can no longer be used.";
  if (e.status === 429) return "Too many attempts. Wait a minute and try again.";
  const body = e.body as Record<string, unknown> | null;
  return body ? Object.values(body).flat().map(String).join(" ") : "Something went wrong.";
}

export function AcceptInvitePage() {
  const token = useParams().token ?? "";
  const navigate = useNavigate();
  const { me, loading, adoptSession, reloadMe, logout } = useAuth();
  const sso = useSsoConfig();
  const preview = useQuery({
    queryKey: ["invite", token],
    queryFn: () => api<InvitePreview>(`/auth/invitations/${encodeURIComponent(token)}/`),
    retry: false,
  });
  const [password, setPassword] = useState("");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function accept(e?: React.FormEvent) {
    e?.preventDefault();
    setBusy(true);
    setError("");
    try {
      const resp = await api<AcceptResponse>(`/auth/invitations/${encodeURIComponent(token)}/accept/`, {
        method: "POST",
        json: me ? {} : { password, first_name: firstName, last_name: lastName },
      });
      if (resp.access) await adoptSession(resp.access);
      else await reloadMe();
      navigate("/inbox", { replace: true });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const inv = preview.data;
  let body: React.ReactNode;
  if (preview.isLoading || loading) {
    body = <p className="text-slate-500">Loading…</p>;
  } else if (!inv) {
    body = <p role="alert">This invite link isn't valid.</p>;
  } else if (inv.status !== "pending") {
    body = <p role="alert">This invite is {inv.status}. Ask an owner of {inv.organization} for a new one.</p>;
  } else if (me && me.email.toLowerCase() !== inv.email.toLowerCase()) {
    body = (
      <div className="space-y-2">
        <p role="alert">You're signed in as {me.email}, but this invite is for {inv.email}.</p>
        <button type="button" className="rounded border px-3 py-1.5" onClick={logout}>Sign out</button>
      </div>
    );
  } else if (me) {
    body = (
      <button type="button" disabled={busy} onClick={() => accept()} className="w-full rounded bg-sky-600 py-2 font-medium text-white disabled:opacity-50">
        Join as {inv.role_label}
      </button>
    );
  } else {
    body = (
      <form onSubmit={accept} className="space-y-3" aria-label="Accept invite">
        {!inv.account_exists && (
          <div className="flex gap-2">
            <label className="flex-1">First name<input aria-label="First name" className="mt-1 w-full rounded border px-2 py-1.5" value={firstName} onChange={(e) => setFirstName(e.target.value)} /></label>
            <label className="flex-1">Last name<input aria-label="Last name" className="mt-1 w-full rounded border px-2 py-1.5" value={lastName} onChange={(e) => setLastName(e.target.value)} /></label>
          </div>
        )}
        <label className="block">
          {inv.account_exists ? "Your LeaseLoop password" : "Choose a password"}
          <input aria-label="Password" type="password" required minLength={inv.account_exists ? undefined : 8} className="mt-1 w-full rounded border px-2 py-1.5" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <button type="submit" disabled={busy} className="w-full rounded bg-sky-600 py-2 font-medium text-white disabled:opacity-50">
          {inv.account_exists ? "Sign in and join" : "Create account and join"}
        </button>
        {sso.data?.enabled && (
          <a href={ssoLoginUrl(`/invite/${token}`)} className="block w-full rounded border py-2 text-center font-medium text-slate-700 hover:bg-slate-50">
            Continue with {sso.data.provider_name}
          </a>
        )}
      </form>
    );
  }

  return (
    <div className="flex min-h-screen items-center justify-center">
      <div className="w-96 space-y-3 rounded-lg border bg-white p-6 text-sm shadow-sm">
        <h1 className="text-lg font-semibold">
          {inv ? `Join ${inv.organization}` : "Invitation"}
        </h1>
        {inv && inv.status === "pending" && (
          <p className="text-slate-600">
            {inv.email} is invited as <strong>{inv.role_label}</strong>. The link expires {new Date(inv.expires_at).toLocaleString()}.
          </p>
        )}
        {error && <p role="alert" className="text-rose-600">{error}</p>}
        {body}
        <Link to="/login" className="block text-xs text-slate-500 hover:underline">Back to sign in</Link>
      </div>
    </div>
  );
}
