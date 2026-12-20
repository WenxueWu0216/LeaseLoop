import { fireEvent, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { AuthProvider } from "../auth/AuthContext";
import { mockFetch, renderWithQuery } from "../test/render";
import { LoginPage } from "./LoginPage";

async function submit(status: number, body: unknown) {
  mockFetch([
    { method: "POST", path: "/api/auth/refresh/", status: 401, body: {} },
    { method: "POST", path: "/api/auth/login/", status, body },
    { path: "/api/auth/oidc/config/", body: { enabled: false, provider_name: "Keycloak" } },
  ]);
  renderWithQuery(
    <MemoryRouter>
      <AuthProvider>
        <LoginPage />
      </AuthProvider>
    </MemoryRouter>,
  );
  fireEvent.change(await screen.findByLabelText(/email/i), { target: { value: "a@b.co" } });
  fireEvent.change(screen.getByLabelText(/password/i), { target: { value: "x" } });
  fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
  return screen.findByRole("alert");
}

test("wrong credentials show the generic message", async () => {
  expect(await submit(401, { detail: "No active account" })).toHaveTextContent(/incorrect/i);
});

test("a throttled login tells the user to wait", async () => {
  expect(await submit(429, { detail: "Request was throttled." })).toHaveTextContent(/too many/i);
});

describe("single sign-on", () => {
  function open(path: string, enabled: boolean) {
    mockFetch([
      { method: "POST", path: "/api/auth/refresh/", status: 401, body: {} },
      { path: "/api/auth/oidc/config/", body: { enabled, provider_name: "Keycloak" } },
    ]);
    renderWithQuery(
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider>
          <LoginPage />
        </AuthProvider>
      </MemoryRouter>,
    );
  }

  test("offers the provider when SSO is on, next to the password form", async () => {
    open("/login", true);
    const link = await screen.findByRole("link", { name: "Sign in with Keycloak" });
    expect(link).toHaveAttribute("href", "/api/auth/oidc/login/?next=%2Finbox");
    expect(screen.getByLabelText(/password/i)).toBeInTheDocument();
  });

  test("hides the button when SSO is off", async () => {
    open("/login", false);
    await screen.findByLabelText(/password/i);
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByRole("link", { name: /sign in with/i })).not.toBeInTheDocument();
  });

  test("explains a failed SSO sign-in", async () => {
    open("/login?sso_error=no_account", true);
    expect(await screen.findByRole("alert")).toHaveTextContent("Ask an owner to invite you");
  });
});
