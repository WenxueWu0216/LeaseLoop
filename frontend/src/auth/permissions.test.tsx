import { screen } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";

import type { Role } from "../api/types";
import { Layout, RequireCapability } from "../components/Layout";
import { meAs, renderSignedIn } from "../test/auth";
import { Can, useCan } from "./permissions";

function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/team" element={<RequireCapability capability="team.view"><p>team page</p></RequireCapability>} />
        <Route path="*" element={<p>home</p>} />
      </Route>
    </Routes>
  );
}

const nav = async () => {
  await screen.findByTestId("role-label");
  return screen.getAllByRole("link").map((a) => a.textContent);
};

test.each<[Role, string[], string]>([
  ["OWNER", ["Inbox", "Prospects", "Tours", "Availability", "Team", "Access log"], "Owner"],
  ["PROPERTY_MANAGER", ["Inbox", "Prospects", "Tours", "Availability", "Team"], "Manager"],
  ["LEASING_AGENT", ["Inbox", "Prospects", "Tours", "Availability"], "Agent"],
  ["READ_ONLY", ["Inbox", "Prospects", "Tours", "Availability"], "Read-only"],
])("%s sees only the pages their role allows", async (role, links, label) => {
  renderSignedIn(<App />, { me: meAs(role), path: "/inbox" });
  expect(await nav()).toEqual(links);
  expect(screen.getByTestId("role-label")).toHaveTextContent(label);
});

test("opening a page the role can't use explains why instead of rendering it", async () => {
  renderSignedIn(<App />, { me: meAs("LEASING_AGENT"), path: "/team" });
  expect(await screen.findByRole("alert")).toHaveTextContent(/Agent.*doesn't have access/);
  expect(screen.queryByText("team page")).not.toBeInTheDocument();
});

test("a signed-in user with no organization is told to ask for an invite", async () => {
  renderSignedIn(<App />, { me: { ...meAs("OWNER"), memberships: [] }, path: "/inbox" });
  expect(await screen.findByText(/aren't a member of any organization/)).toBeInTheDocument();
  expect(screen.queryByText("home")).not.toBeInTheDocument();
});

test("Can and useCan follow the role's capabilities", async () => {
  function Probe() {
    const approve = useCan("applications.approve");
    return (
      <>
        <span data-testid="approve">{String(approve)}</span>
        <Can capability="records.write" fallback={<span>no writes</span>}><span>writes ok</span></Can>
      </>
    );
  }
  renderSignedIn(<Probe />, { me: meAs("READ_ONLY") });
  expect(await screen.findByText("no writes")).toBeInTheDocument();
  expect(screen.getByTestId("approve")).toHaveTextContent("false");
});

test("multi-org users switch org, and the role shown follows the org", async () => {
  const me = meAs("OWNER");
  me.memberships.push({
    organization: { id: 11, name: "Oak Homes", slug: "oak" }, role: "READ_ONLY", role_label: "Read-only",
    capabilities: ["inventory.read", "records.all", "records.read"],
  });
  renderSignedIn(<App />, { me, path: "/inbox" });
  expect(await nav()).toContain("Access log");
  const { fireEvent } = await import("@testing-library/react");
  fireEvent.change(screen.getByLabelText("Organization"), { target: { value: "11" } });
  expect(await screen.findByText("· Read-only")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Access log" })).not.toBeInTheDocument();
  expect(window.localStorage.getItem("leaseloop.org")).toBe("11");
});
