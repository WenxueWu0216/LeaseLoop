import { useState } from "react";

import { useAccessLog } from "../api/hooks";
import { ROLE_LABELS, type AccessChange } from "../api/types";

const ACTIONS: Record<AccessChange["action"], string> = {
  invite_sent: "Invited",
  invite_revoked: "Revoked invite",
  invite_accepted: "Joined",
  role_changed: "Changed role",
  member_removed: "Removed",
};

const role = (r: AccessChange["from_role"]) => (r ? ROLE_LABELS[r] : "no access");

/** Who changed whose access, when, from what to what. Owners only. */
export function AccessLogPage() {
  const [page, setPage] = useState(1);
  const log = useAccessLog(page);
  return (
    <div className="mx-auto max-w-5xl space-y-3 p-4">
      <h1 className="text-xl font-semibold">Access log</h1>
      <div className="overflow-x-auto rounded-lg border bg-white">
        <table className="w-full text-sm">
          <thead className="text-left text-slate-500">
            <tr>
              <th className="p-2">When</th><th className="p-2">Who</th><th className="p-2">Did</th>
              <th className="p-2">To whom</th><th className="p-2">From</th><th className="p-2">To</th><th className="p-2">IP</th>
            </tr>
          </thead>
          <tbody>
            {log.data?.results.map((row) => (
              <tr key={row.id} className="border-t">
                <td className="p-2 whitespace-nowrap">{new Date(row.timestamp).toLocaleString()}</td>
                <td className="p-2">{row.actor_email || "—"}</td>
                <td className="p-2">{ACTIONS[row.action]}</td>
                <td className="p-2">{row.target_email}</td>
                <td className="p-2">{role(row.from_role)}</td>
                <td className="p-2">{role(row.to_role)}</td>
                <td className="p-2 text-slate-500">{row.ip ?? "—"}</td>
              </tr>
            ))}
            {log.data?.results.length === 0 && (
              <tr><td colSpan={7} className="p-4 text-center text-slate-500">No access changes yet.</td></tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="flex gap-2 text-sm">
        <button type="button" disabled={!log.data?.previous} onClick={() => setPage(page - 1)} className="rounded border px-3 py-1 disabled:opacity-40">Previous</button>
        <button type="button" disabled={!log.data?.next} onClick={() => setPage(page + 1)} className="rounded border px-3 py-1 disabled:opacity-40">Next</button>
      </div>
    </div>
  );
}
