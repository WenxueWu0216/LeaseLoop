import { fireEvent, screen, waitFor } from "@testing-library/react";

import type { InvitePreview } from "../api/types";
import { meAs, renderSignedIn } from "../test/auth";
import { AcceptInvitePage } from "./AcceptInvitePage";

const preview = (over: Partial<InvitePreview> = {}): InvitePreview => ({
  organization: "Maple Living", email: "new@example.com", role: "LEASING_AGENT", role_label: "Agent",
  status: "pending", expires_at: "2030-01-01T00:00:00Z", account_exists: false, ...over,
});

const open = (me: ReturnType<typeof meAs> | null, routes: Parameters<typeof renderSignedIn>[1]["routes"]) =>
  renderSignedIn(<AcceptInvitePage />, { me, path: "/invite/tok123", routePath: "/invite/:token", routes });

test("a new person creates an account, is signed in and lands in the app", async () => {
  const { calls } = open(null, [
    { path: "/api/auth/invitations/tok123/", body: preview() },
    { method: "POST", path: "/api/auth/invitations/tok123/accept/", status: 201, body: { organization: { id: 10 }, role: "LEASING_AGENT", access: "new-access" } },
    { path: "/api/auth/me/", body: meAs("LEASING_AGENT", "new@example.com") },
  ]);
  expect(await screen.findByText(/invited as/)).toHaveTextContent("new@example.com is invited as Agent");
  fireEvent.change(screen.getByLabelText("First name"), { target: { value: "Nia" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a-long-passphrase" } });
  fireEvent.click(screen.getByRole("button", { name: "Create account and join" }));
  expect(await screen.findByText("inbox page")).toBeInTheDocument();
  expect(calls.find((c) => c.method === "POST" && c.url.includes("accept"))?.body).toEqual({
    password: "a-long-passphrase", first_name: "Nia", last_name: "",
  });
});

test("an existing account is asked for its password, and a wrong one is reported", async () => {
  open(null, [
    { path: "/api/auth/invitations/tok123/", body: preview({ account_exists: true }) },
    { method: "POST", path: "/api/auth/invitations/tok123/accept/", status: 401, body: { detail: "Wrong password" } },
  ]);
  expect(await screen.findByLabelText("Password")).toBeInTheDocument();
  expect(screen.queryByLabelText("First name")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "nope" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in and join" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("password is not right");
});

test.each(["expired", "revoked", "accepted"] as const)("a %s invite can't be used", async (status) => {
  open(null, [{ path: "/api/auth/invitations/tok123/", body: preview({ status }) }]);
  expect(await screen.findByRole("alert")).toHaveTextContent(`This invite is ${status}`);
  expect(screen.queryByRole("button", { name: /join/i })).not.toBeInTheDocument();
});

test("signed in as a different person: must sign out first", async () => {
  open(meAs("OWNER", "someone.else@example.com"), [{ path: "/api/auth/invitations/tok123/", body: preview() }]);
  expect(await screen.findByRole("alert")).toHaveTextContent("signed in as someone.else@example.com");
  expect(screen.queryByRole("button", { name: /join/i })).not.toBeInTheDocument();
});

test("signed in as the invitee: one click joins, no password", async () => {
  const { calls } = open(meAs("OWNER", "new@example.com"), [
    { path: "/api/auth/invitations/tok123/", body: preview() },
    { method: "POST", path: "/api/auth/invitations/tok123/accept/", status: 201, body: { organization: { id: 11 }, role: "LEASING_AGENT", access: null } },
  ]);
  fireEvent.click(await screen.findByRole("button", { name: "Join as Agent" }));
  await waitFor(() => expect(screen.getByText("inbox page")).toBeInTheDocument());
  expect(calls.find((c) => c.method === "POST" && c.url.includes("accept"))?.body).toEqual({});
});
