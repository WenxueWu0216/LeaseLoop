import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import type { Invitation, Paginated, TeamMember } from "../api/types";
import { meAs, renderSignedIn } from "../test/auth";
import { TeamPage } from "./TeamPage";

const page = <T,>(results: T[]): Paginated<T> => ({ count: results.length, next: null, previous: null, results });

const members: TeamMember[] = [
  { id: 1, user: { id: 1, email: "me@example.com", first_name: "Sam", last_name: "Lee" }, role: "OWNER", role_label: "Owner", created_at: "" },
  { id: 2, user: { id: 2, email: "ana@example.com", first_name: "Ana", last_name: "Ruiz" }, role: "LEASING_AGENT", role_label: "Agent", created_at: "" },
];
const pending: Invitation = {
  id: 5, email: "new@example.com", role: "READ_ONLY", status: "pending", invited_by: null,
  created_at: "2026-12-01T00:00:00Z", expires_at: "2026-12-04T00:00:00Z",
};

function asOwner(extra: Parameters<typeof renderSignedIn>[1]["routes"] = []) {
  return renderSignedIn(<TeamPage />, {
    me: meAs("OWNER"),
    routes: [
      ...extra,
      { path: /\/api\/memberships\/\?/, body: page(members) },
      { path: /\/api\/invitations\/\?/, body: page([pending]) },
    ],
  });
}

test("owner invites someone by email with a role", async () => {
  const { calls } = asOwner([
    { method: "POST", path: "/api/invitations/", status: 201, body: { ...pending, id: 6, email: "kim@example.com", role: "PROPERTY_MANAGER" } },
  ]);
  fireEvent.change(await screen.findByLabelText("Invite email"), { target: { value: "kim@example.com" } });
  fireEvent.change(screen.getByLabelText("Invite role"), { target: { value: "PROPERTY_MANAGER" } });
  fireEvent.click(screen.getByRole("button", { name: "Send invite" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Invite sent to kim@example.com");
  expect(calls.find((c) => c.method === "POST" && c.url.endsWith("/api/invitations/"))?.body).toEqual({
    email: "kim@example.com", role: "PROPERTY_MANAGER",
  });
});

test("server refusals are shown, e.g. demoting the last owner", async () => {
  asOwner([{ method: "PATCH", path: "/api/memberships/1/", status: 400, body: { role: ["An organization needs at least one owner."] } }]);
  fireEvent.change(await screen.findByLabelText("Role for me@example.com"), { target: { value: "READ_ONLY" } });
  expect(await screen.findByRole("alert")).toHaveTextContent("at least one owner");
});

test("owner changes a role", async () => {
  const { calls } = asOwner([
    { method: "PATCH", path: "/api/memberships/2/", body: { ...members[1], role: "PROPERTY_MANAGER", role_label: "Manager" } },
  ]);
  fireEvent.change(await screen.findByLabelText("Role for ana@example.com"), { target: { value: "PROPERTY_MANAGER" } });
  expect(await screen.findByRole("status")).toHaveTextContent("ana@example.com is now Manager.");
  expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ role: "PROPERTY_MANAGER" });
});

test("removing a member needs a second click and says they were signed out", async () => {
  const { calls } = asOwner([{ method: "DELETE", path: "/api/memberships/2/", status: 204, body: null }]);
  const row = await screen.findByTestId("member-2");
  fireEvent.click(await within(row).findByRole("button", { name: "Remove" }));
  expect(calls.some((c) => c.method === "DELETE")).toBe(false);
  fireEvent.click(within(row).getByRole("button", { name: "Confirm remove" }));
  expect(await screen.findByRole("status")).toHaveTextContent("signed out everywhere");
  expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url)).toEqual(["/api/memberships/2/"]);
});

test("owner revokes a pending invite", async () => {
  const { calls } = asOwner([{ method: "DELETE", path: "/api/invitations/5/", status: 204, body: null }]);
  const invites = await screen.findByRole("region", { name: "Pending invites" });
  fireEvent.click(await within(invites).findByRole("button", { name: "Revoke" }));
  await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url === "/api/invitations/5/")).toBe(true));
});

test("managers see the team but get no controls and never load invites", async () => {
  const { calls } = renderSignedIn(<TeamPage />, {
    me: meAs("PROPERTY_MANAGER"),
    routes: [{ path: /\/api\/memberships\/\?/, body: page(members) }],
  });
  expect(await screen.findByText("ana@example.com")).toBeInTheDocument();
  expect(screen.queryByLabelText("Invite email")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Role for ana@example.com")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Pending invites" })).not.toBeInTheDocument();
  expect(calls.some((c) => c.url.includes("/api/invitations/"))).toBe(false);
});
