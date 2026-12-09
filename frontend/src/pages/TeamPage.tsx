import { useState } from "react";

import { ApiError } from "../api/client";
import { useInvitations, useTeam, useTeamActions } from "../api/hooks";
import { ROLE_LABELS, type Role } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { useCan } from "../auth/permissions";
import { Badge } from "../components/Badge";

const ROLES = Object.keys(ROLE_LABELS) as Role[];

function errorText(e: unknown): string {
  const body = e instanceof ApiError ? (e.body as Record<string, unknown> | null) : null;
  if (!body) return "Something went wrong.";
  return Object.values(body).flat().map(String).join(" ");
}

export function TeamPage() {
  const { me } = useAuth();
  const canManage = useCan("team.manage");
  const team = useTeam();
  const invites = useInvitations(canManage);
  const actions = useTeamActions();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("LEASING_AGENT");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [confirming, setConfirming] = useState<number | null>(null);

  const onError = (e: unknown) => {
    setNotice("");
    setError(errorText(e));
  };

  return (
    <div className="mx-auto max-w-4xl space-y-4 p-4">
      <h1 className="text-xl font-semibold">Team</h1>
      {error && <p role="alert" className="rounded bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}
      {notice && <p role="status" className="rounded bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{notice}</p>}

      {canManage && (
        <form
          aria-label="Invite someone"
          className="flex flex-wrap items-end gap-2 rounded-lg border bg-white p-4 text-sm"
          onSubmit={(e) => {
            e.preventDefault();
            setError("");
            actions.invite.mutate({ email, role }, {
              onSuccess: (inv) => {
                setNotice(`Invite sent to ${inv.email}. The link expires ${new Date(inv.expires_at).toLocaleString()}.`);
                setEmail("");
              },
              onError,
            });
          }}
        >
          <label className="flex-1">
            Email
            <input aria-label="Invite email" type="email" required className="mt-1 w-full rounded border px-2 py-1.5" value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label>
            Role
            <select aria-label="Invite role" className="mt-1 block rounded border px-2 py-1.5" value={role} onChange={(e) => setRole(e.target.value as Role)}>
              {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
            </select>
          </label>
          <button type="submit" disabled={actions.invite.isPending} className="rounded bg-sky-600 px-3 py-1.5 font-medium text-white disabled:opacity-50">Send invite</button>
        </form>
      )}

      <section className="rounded-lg border bg-white" aria-label="Members">
        <table className="w-full text-sm">
          <thead className="text-left text-slate-500">
            <tr><th className="p-2">Name</th><th className="p-2">Email</th><th className="p-2">Role</th>{canManage && <th className="p-2"><span className="sr-only">Actions</span></th>}</tr>
          </thead>
          <tbody>
            {team.data?.results.map((m) => {
              const name = `${m.user.first_name} ${m.user.last_name}`.trim() || "—";
              const isMe = m.user.id === me?.id;
              return (
                <tr key={m.id} className="border-t" data-testid={`member-${m.id}`}>
                  <td className="p-2">{name}{isMe && <span className="ml-1 text-slate-400">(you)</span>}</td>
                  <td className="p-2">{m.user.email}</td>
                  <td className="p-2">
                    {canManage ? (
                      <select
                        aria-label={`Role for ${m.user.email}`}
                        className="rounded border px-2 py-1"
                        value={m.role}
                        onChange={(e) => {
                          // Read the choice now: the controlled select snaps back to the
                          // saved role until the refetch, so e.target changes under us.
                          const next = e.target.value as Role;
                          setError("");
                          actions.changeRole.mutate({ id: m.id, role: next }, {
                            onSuccess: () => setNotice(`${m.user.email} is now ${ROLE_LABELS[next]}.`),
                            onError,
                          });
                        }}
                      >
                        {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
                      </select>
                    ) : (
                      <Badge>{m.role_label}</Badge>
                    )}
                  </td>
                  {canManage && (
                    <td className="p-2 text-right">
                      {confirming === m.id ? (
                        <span className="flex justify-end gap-2">
                          <button
                            type="button"
                            className="rounded bg-rose-600 px-2 py-1 text-white"
                            onClick={() => {
                              setConfirming(null);
                              setError("");
                              actions.remove.mutate(m.id, {
                                onSuccess: () => setNotice(`${m.user.email} was removed and signed out everywhere.`),
                                onError,
                              });
                            }}
                          >
                            Confirm remove
                          </button>
                          <button type="button" className="rounded border px-2 py-1" onClick={() => setConfirming(null)}>Cancel</button>
                        </span>
                      ) : (
                        <button type="button" className="rounded border border-rose-300 px-2 py-1 text-rose-700" onClick={() => setConfirming(m.id)}>
                          Remove
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      {canManage && (
        <section className="rounded-lg border bg-white p-4" aria-label="Pending invites">
          <h2 className="mb-2 font-medium">Pending invites</h2>
          {invites.data?.results.length ? (
            <ul className="space-y-1 text-sm">
              {invites.data.results.map((inv) => (
                <li key={inv.id} className="flex items-center gap-2">
                  <span>{inv.email}</span>
                  <Badge>{ROLE_LABELS[inv.role]}</Badge>
                  <span className="text-slate-500">expires {new Date(inv.expires_at).toLocaleString()}</span>
                  <button
                    type="button"
                    className="ml-auto rounded border px-2 py-0.5"
                    onClick={() => actions.revokeInvite.mutate(inv.id, { onSuccess: () => setNotice(`Invite to ${inv.email} revoked.`), onError })}
                  >
                    Revoke
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-slate-500">No pending invites.</p>
          )}
        </section>
      )}
    </div>
  );
}
