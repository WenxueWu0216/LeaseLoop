import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { type Browser, type Page, expect, test } from "@playwright/test";

// Invites are read from Django's file-based email backend (EMAIL_FILE_PATH).
const MAIL_DIR = process.env.E2E_MAIL_DIR ?? "../backend/tmp/mail";

function latestInviteLink(to: string): string {
  const files = readdirSync(MAIL_DIR)
    .map((f) => join(MAIL_DIR, f))
    .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs);
  for (const file of files) {
    for (const message of readFileSync(file, "utf8").split(/^-{79}$/m)) {
      const link = message.match(/https?:\/\/\S+\/invite\/([\w-]+)/);
      if (link && message.includes(`To: ${to}`)) return `/invite/${link[1]}`;
    }
  }
  throw new Error(`no invite email for ${to} in ${MAIL_DIR}`);
}

async function passwordLogin(page: Page, email: string, password = "demo1234!") {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("role-label")).toBeVisible();
}

async function newPage(browser: Browser) {
  return (await browser.newContext()).newPage();
}

test("owner invites a read-only member, changes their role, then removes them", async ({ page, browser }) => {
  const email = `invitee.${Date.now()}@example.com`;

  // 1. The owner invites someone as read-only.
  await passwordLogin(page, "owner@org1.demo");
  await expect(page.getByTestId("role-label")).toHaveText("· Owner");
  await page.getByRole("link", { name: "Team" }).click();
  await page.getByLabel("Invite email").fill(email);
  await page.getByLabel("Invite role").selectOption("READ_ONLY");
  await page.getByRole("button", { name: "Send invite" }).click();
  await expect(page.getByRole("status")).toContainText(`Invite sent to ${email}`);

  // 2. The invitee opens the emailed link in their own browser and creates an account.
  const invitee = await newPage(browser);
  await invitee.goto(latestInviteLink(email));
  await expect(invitee.getByText(`${email} is invited as`)).toContainText("Read-only");
  await invitee.getByLabel("First name").fill("Rhea");
  await invitee.getByLabel("Password").fill("a-long-e2e-passphrase");
  await invitee.getByRole("button", { name: "Create account and join" }).click();
  await expect(invitee.getByTestId("role-label")).toHaveText("· Read-only");
  await expect(invitee.getByRole("link", { name: "Team" })).toHaveCount(0);

  // Read-only: can open a prospect but gets no actions.
  await invitee.getByRole("link", { name: "Prospects" }).click();
  await invitee.locator("tbody a").first().click();
  await expect(invitee.getByText("You have read-only access, so pipeline actions are hidden.")).toBeVisible();
  await expect(invitee.getByLabel("Pipeline status")).toBeDisabled();

  // The link worked once.
  const again = await newPage(browser);
  await again.goto(latestInviteLink(email));
  await expect(again.getByRole("alert")).toContainText("This invite is accepted");

  // 3. The owner promotes them to agent; their next page load shows it.
  await page.reload();
  await page.getByLabel(`Role for ${email}`).selectOption("LEASING_AGENT");
  await expect(page.getByRole("status")).toContainText(`${email} is now Agent`);
  await invitee.reload();
  await expect(invitee.getByTestId("role-label")).toHaveText("· Agent");

  // 4. The owner removes them: their session ends at the next request.
  await page.getByTestId(/^member-/).filter({ hasText: email }).getByRole("button", { name: "Remove" }).click();
  await page.getByRole("button", { name: "Confirm remove" }).click();
  await expect(page.getByRole("status")).toContainText("signed out everywhere");
  await invitee.getByRole("link", { name: "Inbox" }).click();
  await invitee.reload();
  await expect(invitee).toHaveURL(/\/login$/);

  // 5. Every step is in the owner's access log.
  await page.getByRole("link", { name: "Access log" }).click();
  const rows = page.locator("tbody tr").filter({ hasText: email });
  await expect(rows.filter({ hasText: "Removed" })).toContainText("Agent");
  await expect(rows.filter({ hasText: "Changed role" })).toContainText("Read-only");
  await expect(rows.filter({ hasText: "Joined" })).toHaveCount(1);
  await expect(rows.filter({ hasText: "Invited" })).toHaveCount(1);
});

test("agents and managers don't get the owner's pages", async ({ page }) => {
  await passwordLogin(page, "agent1@org1.demo");
  await expect(page.getByTestId("role-label")).toHaveText("· Agent");
  await expect(page.getByRole("link", { name: "Team" })).toHaveCount(0);
  await page.goto("/access-log");
  await expect(page.getByRole("alert")).toContainText("doesn't have access");
  const api = await page.request.get("/api/access-log/");
  expect(api.status()).toBe(401); // no bearer token on a raw request: the API refuses it too
});

// Needs the local Keycloak (docker compose --profile sso up) and OIDC_ENABLED=true.
test.describe("single sign-on with Keycloak", () => {
  test.skip(!process.env.E2E_SSO, "set E2E_SSO=1 with Keycloak running");

  async function keycloakLogin(page: Page, email: string) {
    await page.goto("/login");
    await page.getByRole("link", { name: "Sign in with Keycloak" }).click();
    await page.locator("#username").fill(email);
    await page.locator("#password").fill("keycloak-demo");
    await page.locator("#kc-login").click();
  }

  test("owner signs in through Keycloak and lands in the app as owner", async ({ page }) => {
    await keycloakLogin(page, "owner@org1.demo");
    await expect(page).toHaveURL(/\/inbox$/);
    await expect(page.getByTestId("role-label")).toHaveText("· Owner");
    await expect(page.getByRole("link", { name: "Access log" })).toBeVisible();
    // The session survives a reload through the refresh cookie, as with a password login.
    await page.reload();
    await expect(page.getByTestId("role-label")).toHaveText("· Owner");
  });

  test("an agent signing in through Keycloak gets agent access only", async ({ page }) => {
    await keycloakLogin(page, "agent1@org1.demo");
    await expect(page.getByTestId("role-label")).toHaveText("· Agent");
    await expect(page.getByRole("link", { name: "Team" })).toHaveCount(0);
  });

  test("an unverified email is refused", async ({ page }) => {
    await keycloakLogin(page, "unverified@example.com");
    await expect(page).toHaveURL(/sso_error=email_not_verified/);
    await expect(page.getByRole("alert")).toContainText("hasn't verified");
  });
});
