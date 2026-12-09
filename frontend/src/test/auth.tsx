import { MemoryRouter, Route, Routes } from "react-router-dom";

import type { Capability, Me, Role } from "../api/types";
import { ROLE_LABELS } from "../api/types";
import { AuthProvider } from "../auth/AuthContext";
import { mockFetch, renderWithQuery } from "./render";

/** Mirrors apps/accounts/roles.py (checked against the API by the backend tests). */
export const CAPS: Record<Role, Capability[]> = {
  OWNER: [
    "access_log.view", "applications.approve", "audit.view", "inventory.read", "inventory.write",
    "records.all", "records.read", "records.write", "team.manage", "team.view",
  ],
  PROPERTY_MANAGER: [
    "applications.approve", "audit.view", "inventory.read", "inventory.write", "records.all",
    "records.read", "records.write", "team.view",
  ],
  LEASING_AGENT: ["inventory.read", "records.read", "records.write"],
  READ_ONLY: ["inventory.read", "records.all", "records.read"],
};

export const meAs = (role: Role, email = "me@example.com"): Me => ({
  id: 1,
  email,
  first_name: "Sam",
  last_name: "Lee",
  memberships: [
    { organization: { id: 10, name: "Maple Living", slug: "maple" }, role, role_label: ROLE_LABELS[role], capabilities: CAPS[role] },
  ],
});

type Route_ = Parameters<typeof mockFetch>[0][number];

/** Render ``ui`` at ``path`` inside a signed-in session for ``me`` (or signed out). */
export function renderSignedIn(
  ui: React.ReactElement,
  { me, path = "/", routePath = "*", routes = [] }: { me: Me | null; path?: string; routePath?: string; routes?: Route_[] },
) {
  const calls = mockFetch([
    ...routes,
    me
      ? { method: "POST", path: "/api/auth/refresh/", body: { access: "token" } }
      : { method: "POST", path: "/api/auth/refresh/", status: 401, body: {} },
    { path: "/api/auth/me/", body: me ?? {} },
    { path: "/api/auth/oidc/config/", body: { enabled: false, provider_name: "Keycloak" } },
  ]);
  const result = renderWithQuery(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <Routes>
          <Route path={routePath} element={ui} />
          {routePath !== "*" && <Route path="/login" element={<p>login page</p>} />}
          {routePath !== "*" && <Route path="/inbox" element={<p>inbox page</p>} />}
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
  return { calls, ...result };
}
