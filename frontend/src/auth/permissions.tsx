import type { Capability, Membership } from "../api/types";
import { useAuth } from "./AuthContext";

/** The membership the API is answering for: the X-Organization one, else the first. */
export function useMembership(): Membership | undefined {
  const { me, org } = useAuth();
  const memberships = me?.memberships ?? [];
  return memberships.find((m) => String(m.organization.id) === org) ?? memberships[0];
}

/**
 * Whether the current role has a capability. This only decides what to show: the API
 * enforces the same rules on every request and refuses anything the UI lets through.
 */
export function useCan(capability: Capability): boolean {
  return useMembership()?.capabilities.includes(capability) ?? false;
}

export function Can({ capability, children, fallback = null }: {
  capability: Capability;
  children: React.ReactNode;
  fallback?: React.ReactNode;
}) {
  return <>{useCan(capability) ? children : fallback}</>;
}
