# Identity and access management

How people sign in, what each role may do, how people join and leave an organization,
and where every access change is recorded.

## Roles

Roles belong to a membership, so one person can be an owner in one organization and an
agent in another. The `X-Organization` header (the organization picker in the app)
decides which membership applies to a request.

| Capability | Owner | Manager | Agent | Read-only |
|---|:-:|:-:|:-:|:-:|
| Read prospects, tours, inbox, applications, leases, renewals, handoffs | ✓ | ✓ | own and unassigned only | ✓ |
| Change them (reply, book, submit, create lease, sign) | ✓ | ✓ | own and unassigned only | |
| Approve applications | ✓ | ✓ | | |
| Read properties, units, policies | ✓ | ✓ | ✓ | ✓ |
| Change properties, units, policies | ✓ | ✓ | | |
| See the team | ✓ | ✓ | | |
| Invite, change roles, remove members | ✓ | | | |
| Read the audit trail (record changes, logins) | ✓ | ✓ | | |
| Read the access log | ✓ | | | |

The table lives in one place, [`backend/apps/accounts/roles.py`](../backend/apps/accounts/roles.py).
`OrgRolePermission` and `require(capability)` in
[`backend/apps/core/permissions.py`](../backend/apps/core/permissions.py) check it on every
org-scoped endpoint. `/api/auth/me/` returns each membership's capabilities, and the React
app hides what the API would refuse (`useCan`, `<Can>`, `RequireCapability`). The API stays
the authority.

An id from another organization always answers 404, whatever the caller's role, so the
API never confirms that it exists. The stored values of the original two roles are
unchanged (`PROPERTY_MANAGER`, `LEASING_AGENT`); only their labels are now "Manager" and
"Agent". A migration made the earliest manager of each existing organization its owner.

## Signing in

- **Password**, as before: `POST /api/auth/login/` returns a 15-minute access token, and the
  7-day refresh token goes in an HttpOnly cookie.
- **Single sign-on (OpenID Connect)**, when `OIDC_ENABLED=true`: authorization code flow
  with PKCE, state and nonce. See the module docstring in
  [`backend/apps/accounts/oidc.py`](../backend/apps/accounts/oidc.py) for the steps and
  checks. After the callback the browser has the same refresh cookie as after a password
  login.

SSO never grants access to an organization. It identifies a person; their memberships
come only from invites. An SSO identity is linked to an existing account by email only
if the provider marks the email verified. Someone without an account gets one through SSO
only if they hold a pending invite, and they still accept that invite to join.

### Local Keycloak (free)

```bash
docker compose --profile sso up
```

In `.env`, set `OIDC_ENABLED=true` (the other `OIDC_*` defaults in `.env.example` match the
realm in [`keycloak/leaseloop-realm.json`](../keycloak/leaseloop-realm.json)). The realm's
demo users match `seed_demo`: `owner@org1.demo`, `manager@org1.demo`, `agent1@org1.demo`
and `viewer@org1.demo`, all with the Keycloak password `keycloak-demo`. There is also
`unverified@example.com`, whose email is unverified, to see that refusal. The Keycloak
admin console is at http://localhost:8080 (admin / admin).

The client secret in the realm file is for local development only.

### Google (free)

Create an OAuth client ("Web application") in the Google Cloud console, add
`https://<your app>/api/auth/oidc/callback/` as an authorized redirect URI, then set:

```
OIDC_ENABLED=true
OIDC_PROVIDER_NAME=Google
OIDC_DISCOVERY_URL=https://accounts.google.com/.well-known/openid-configuration
OIDC_CLIENT_ID=<client id>
OIDC_CLIENT_SECRET=<client secret>
```

This was not tested against Google, only against Keycloak and a test double. The code
uses only the standard discovery document, JWKS and token endpoint.

## Joining: invites

1. An owner invites an email address with a role (`POST /api/invitations/`, or the Team
   page). The link `$FRONTEND_URL/invite/<token>` is emailed after the transaction commits.
   The token is 256 random bits; only its SHA-256 is stored.
2. The invite expires after `INVITE_TTL_HOURS` (72 by default), works once, and an owner
   can revoke it while it is pending. Inviting someone who is already a member, or who
   already has a pending invite, is refused.
3. Opening the link shows the organization and role. To accept, the person either:
   - creates an account (password checked by Django's validators);
   - enters the password of their existing account; or
   - is already signed in as that email, for example after SSO.

   The account's email must match the invite. An invite can't be used to set or reset
   the password of an existing account.

Email goes to the console in development (`EMAIL_BACKEND`). Point it at any SMTP server
for real delivery. The end-to-end tests use Django's file-based backend.

## Leaving: role changes and removal

- `PATCH /api/memberships/<id>/ {"role": …}`: owners only. Roles are read from the
  database on every request, so the new role applies to the person's very next call.
- `DELETE /api/memberships/<id>/`: owners only. It deletes the membership and calls
  `revoke_all_credentials()`, which:
  - bumps the user's `token_version`, so every access token they hold fails on the next
    request (tokens carry it as the `ver` claim);
  - blacklists all of their outstanding refresh tokens (and refresh also checks the version);
  - invalidates their Django admin and API-docs sessions (the session hash includes the version).

  They are signed out everywhere, including in other organizations they belong to. They
  can sign in again and keep their other memberships.
- The last owner of an organization can't be demoted or removed.

## The access log

Every invite sent, revoked and accepted, role change and removal writes an `AccessChange`
row in the same transaction as the change. Each row records:

- who made the change (`actor_email`) and whose access changed (`target_email`);
- when (`timestamp`) and from which IP;
- the role before (`from_role`) and after (`to_role`). It is empty for "no access".

Owners read their organization's rows at `GET /api/access-log/` (the Access log page). The
log is append-only through the ORM, API and admin. The general audit trail
(`/api/audit-events/`, owners and managers) records SSO logins with `{"method": "oidc"}`.

## Tests

| Suite | What it covers |
|---|---|
| `backend/tests/test_permissions_matrix.py` (420 cases) | Every role × every org-scoped endpoint × list/detail/update/delete/custom action, all checked against a hand-written rule table. Every route is also attacked from another organization (404 for every role, foreign rows never listed, no changing another org's members or invites, no header spoofing). A route walker fails if any API view outside the public allowlist has no role check |
| `backend/tests/test_team_and_invites.py` (23) | Invites (hashing, expiry, single use, revocation, existing accounts, wrong user), role changes, last-owner guard, deprovisioning revoking tokens, the access log |
| `backend/tests/test_oidc.py` (33) | The flow against a fake provider with real RSA-signed tokens: state/PKCE/nonce, every ID-token check, verified-email linking, invite-only account creation, disabled accounts, open redirects |
| `backend/tests/test_auth_jwt.py` (+4) | Token-version revocation of access tokens, refresh tokens and admin sessions |
| `frontend/src/**/*.test.tsx` (+30) | Navigation and controls per role, team page, invite acceptance, SSO button and errors |
| `frontend/e2e/access.spec.ts` | In a real browser: invite → accept → role change → removal → signed out → access log. With `E2E_SSO=1` and Keycloak running, it also signs in through Keycloak |

## Known limitations

- **Deprovisioning signs the person out of all their organizations**, not only the one they
  were removed from, because tokens aren't scoped to one organization.
- **No SCIM or directory sync.** Removing someone at the identity provider doesn't remove
  them here. Their LeaseLoop session also outlives their SSO session until an owner removes
  them or the 7-day refresh token expires. There is no single logout.
- **No "sign out everywhere" button** for users themselves; logout ends the current
  browser's refresh token only.
- **The access log is append-only in the application, not in the database.** Someone with
  database access can still change rows. Deleting an organization deletes its log
  (`CASCADE`).
- **Invites can't be resent**; revoke the invite and send a new one. An expired invite
  doesn't block a new one.
- **The role shown in someone's open browser tab** updates when the page reloads or the
  window regains focus. The API applies a role change to their next request either way.
- **SSO was tested end to end against Keycloak 26.4 only**, not Google.
- **The organization picker** is a plain dropdown in the header. There's no
  per-organization URL.
