import { screen } from "@testing-library/react";

import type { ProspectDetail, Role } from "../../api/types";
import { meAs, renderSignedIn } from "../../test/auth";
import { PipelineActions } from "./PipelineActions";

const prospect: ProspectDetail = {
  id: 3, first_name: "Dana", last_name: "Cruz", email: "dana@example.com", phone: "", source: "EMAIL",
  status: "APPLIED", assigned_agent: null, interested_property: { id: 1, name: "Maple Court" },
  desired_move_in: null, beds_min: null, budget_max: null, has_pets: false, last_contacted_at: null,
  created_at: "", next_tour: null, notes: "", tours: [], conversations: [], leases: [],
  applications: [{ id: 4, prospect: 3, unit: 9, status: "SUBMITTED", submitted_at: null, decided_at: null }],
};

function renderAs(role: Role) {
  return renderSignedIn(<PipelineActions prospect={prospect} />, {
    me: meAs(role),
    routes: [
      { path: /\/api\/properties\//, body: { count: 1, next: null, previous: null, results: [{ id: 1, name: "Maple Court", city: "", state: "", timezone: "America/New_York" }] } },
      { path: /\/api\/units\//, body: { count: 0, next: null, previous: null, results: [] } },
    ],
  });
}

test.each<[Role, boolean]>([
  ["OWNER", true],
  ["PROPERTY_MANAGER", true],
  ["LEASING_AGENT", false],
])("%s approve button shown: %s", async (role, shown) => {
  renderAs(role);
  expect(await screen.findByRole("button", { name: "Schedule tour" })).toBeInTheDocument();
  expect(!!screen.queryByRole("button", { name: "Approve" })).toBe(shown);
});

test("read-only members get no pipeline actions at all", async () => {
  renderAs("READ_ONLY");
  expect(await screen.findByText(/read-only access/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});
