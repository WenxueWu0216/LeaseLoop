import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";

export type SsoConfig = { enabled: boolean; provider_name: string };

export const useSsoConfig = () =>
  useQuery({
    queryKey: ["sso-config"],
    queryFn: () => api<SsoConfig>("/auth/oidc/config/"),
    staleTime: Infinity,
    retry: false,
  });

/** Full-page navigation: the browser must follow the provider's redirects itself. */
export const ssoLoginUrl = (next: string) => `/api/auth/oidc/login/?next=${encodeURIComponent(next)}`;

export const SSO_ERRORS: Record<string, string> = {
  no_account: "There's no LeaseLoop account for that email. Ask an owner to invite you.",
  email_not_verified: "Your identity provider hasn't verified that email address.",
  account_disabled: "This account is disabled.",
  provider_denied: "Sign-in was cancelled at the identity provider.",
  provider_unavailable: "The identity provider couldn't be reached. Try again or use your password.",
};
export const ssoErrorText = (code: string) =>
  SSO_ERRORS[code] ?? "Single sign-on didn't complete. Please try again.";
