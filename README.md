# LeaseLoop

LeaseLoop is a multi-tenant CRM for apartment leasing teams. It follows a renter from first
inquiry to signed lease:

- Email and SMS leads arrive through idempotent webhooks into a unified inbox.
- Agents work prospects, tours, applications and leases. Every query is scoped to their
  organization, and agents see only their own or unassigned leads.
- Background jobs send tour reminders and follow-ups, and sync leads from listing sites.
- An LLM leasing assistant answers renter questions from policy documents, reads live prices
  and availability through tool calls, books tours, and hands off to a person when it isn't
  confident or the question is out of scope.

It is built with Django and DRF, PostgreSQL with pgvector, Celery on Redis, and React with
TypeScript.

## Architecture

```mermaid
flowchart LR
    subgraph Browser
        UI[React + TS<br/>React Query, Tailwind, dnd-kit]
        W[Renter chat widget]
    end
    SG[SendGrid Inbound Parse] -- webhook --> API
    TW[Twilio SMS] -- webhook --> API
    UI -- REST --> API
    W -- REST --> API
    subgraph Django
        API[DRF API<br/>org-scoped viewsets, RBAC,<br/>request metrics]
        AS[Leasing assistant<br/>retrieval + tools + guardrails]
    end
    API --> AS
    AS -- tool use --> LLM[Claude API / mock]
    API --> PG[(PostgreSQL 16<br/>+ pgvector)]
    AS --> PG
    API -- enqueue on commit --> R[(Redis)]
    B[Celery beat] --> R
    R --> CW[Celery worker<br/>reminders, follow-ups,<br/>ILS sync, webhook processing]
    CW --> PG
    ILS[Mock ILS feed<br/>Zillow / Apartments.com] --> CW
```

## Features

- **Multi-tenancy and RBAC.** A base viewset scopes every query to the caller's organization:
  other tenants' IDs return 404, and foreign-key references to them are rejected. Each
  membership has a role: owner, manager, agent or read-only. One capability table is
  enforced by DRF permission classes on every endpoint and mirrored in the React UI.
  Managers run the whole org. Agents see and edit only prospects and tours that are theirs
  or unassigned, and can't approve applications. Read-only members see everything and
  change nothing.
- **Identity and access management.** See [docs/access.md](docs/access.md).
  - OpenID Connect single sign-on (local Keycloak via `docker compose --profile sso`, or
    Google) next to password login.
  - Owners invite people by email with a role. Invites are single-use and expire.
  - Removing a member revokes their tokens and sessions at once.
  - An owner-only access log records who changed whose access, when, and from which role
    to which.
- **Renter journey.** The pipeline runs inquiry → prospect → tour → application (submit,
  approve) → lease (create, sign) → renewal. Each transition is guarded, so steps can't be
  done out of order.
- **Unified inbox.** Email, SMS and chat threads in one list, with handoff, unread and
  assistant badges. Agents reply on the thread's own channel and can ask the assistant to
  draft a reply.
- **Tour calendar.** Drag a tour to a new slot to reschedule it. The change shows instantly
  through an optimistic React Query update and rolls back if the server finds a conflict.
  Times are shown in the property's timezone.
- **Unit availability grid** by floor, with a status legend and a bedroom filter.
- **Idempotent webhooks.** SendGrid- and Twilio-shaped endpoints:
  - Twilio requests are verified with HMAC signatures, and SendGrid's with a URL secret.
  - Each delivery is recorded in a ledger with a unique `(provider, event_id)` and
    processed after commit.
  - Duplicate deliveries are no-ops.
- **Celery jobs** with `autoretry_for`, exponential backoff, jitter and `max_retries`:
  - 24-hour and 1-hour tour reminders;
  - stale-lead follow-ups;
  - ILS lead sync with cursors.

  Each job claims its work under a row lock and sends with a deterministic idempotency key.
- **Leasing assistant.**
  - Policy retrieval with pgvector.
  - Tools: `search_units`, `get_policy`, `check_tour_slots`, and `book_tour`, which
    re-validates the slot on the server.
  - Fair-housing, legal, complaint, negotiation, PII and prompt-injection pre-filters.
  - A post-check that blocks any price or unit number no source supports.
  - Handoffs that create a task and flag the thread in the inbox.
- **Observability.** Every request logs its query count, DB time, latency and request ID as
  JSON, and returns them in `Server-Timing` and `X-DB-Query-Count` headers. Slow or chatty
  requests log at WARNING.
- **Security.** See [SECURITY.md](SECURITY.md) for the STRIDE threat model.
  - JWT auth: 15-minute access tokens kept in memory; 7-day refresh tokens in an HttpOnly,
    `SameSite=Strict` cookie, rotated on every use, with reuse rejected and logout revoking.
  - Rate limits on login (per IP and per account), refresh and the whole API, shared
    through Redis.
  - Append-only audit log of prospect and lease changes and logins, readable by managers.
  - CSP, HSTS and other security headers; a closed CORS policy; CSRF and `Origin` checks.
  - CI gates: Semgrep, pip-audit and npm audit.
- **OpenAPI** schema at `/api/docs/` (sign-in required), validated in CI with warnings
  treated as errors.

## Screenshots

| Unified inbox | Tour calendar |
|---|---|
| ![Inbox](docs/screenshots/inbox.png) | ![Calendar](docs/screenshots/calendar.png) |
| **Availability grid** | **Renter chat widget** |
| ![Availability](docs/screenshots/availability.png) | ![Chat](docs/screenshots/chat-widget.png) |

These screenshots come from a scripted Playwright run against seeded demo data. More are in
[`docs/screenshots/`](docs/screenshots/).

## Quick start

```bash
cp .env.example .env
```
```bash
docker compose up --build
```
```bash
docker compose exec django python manage.py seed_demo --prospects 100000
```

- App: http://localhost:5173. Sign in as `owner@org1.demo`, `manager@org1.demo`,
  `agent1@org1.demo` or `viewer@org1.demo` (read-only), all with `demo1234!`.
- Single sign-on: `docker compose --profile sso up` with `OIDC_ENABLED=true` in `.env`; see
  [docs/access.md](docs/access.md#local-keycloak-free).
- API docs: http://localhost:8000/api/docs/
- Chat widget: http://localhost:5173/chat/&lt;property id&gt;
- Sample webhooks: `python scripts/post_webhooks.py` posts each SendGrid and Twilio payload
  twice. The second delivery is answered `duplicate`.

The assistant uses a deterministic mock unless `LLM_PROVIDER=anthropic` and
`ANTHROPIC_API_KEY` are set in `.env`.

## Results

| Area | Result | Details |
|---|---|---|
| Backend tests (pytest-django) | 700 passing | models, tenancy (cross-tenant 404s), every role on every endpoint (420 parametrized cases), invites and deprovisioning, OIDC, webhook idempotency, Celery retries and idempotency, assistant tools and guardrails, query counts, JWT revocation, rate limits, audit and access logs, security headers |
| Frontend tests (Jest + RTL) | 52 passing | inbox, calendar (timezone, DST, optimistic update and rollback), availability grid, token refresh on 401, login and SSO, role gating, team page, invite acceptance |
| End-to-end (Playwright) | 6 flows (3 need Keycloak) | webhook lead → signed lease; invite → accept → role change → removal → access log; role-gated pages; SSO through Keycloak (owner, agent, unverified email) |
| Prospect list N+1 fix | 72 → 5 queries per page; p50 82.7 → 15.7 ms | [docs/perf.md](docs/perf.md) |
| Load test, 100K prospects, 100 users (~78 req/s) | p95 across all endpoints **50 ms**, p99 76 ms, 0 errors | [docs/perf.md](docs/perf.md#5-follow-up-november-2026-deep-pages-list-index-and-an-inbox-regression) |
| Deep pages and inbox (EXPLAIN-driven) | last-page DB time 38.7 → 7.0 ms; inbox page query 90.8 → 0.65 ms | [docs/perf.md](docs/perf.md#5-follow-up-november-2026-deep-pages-list-index-and-an-inbox-regression) |
| Prospect search (pg_trgm indexes, EXPLAIN ANALYZE on a 100K-row copy of the table) | search COUNT 23.6 → 1.9 ms for a typical name; no-match searches 23.5 → 0.12 ms; not yet load-tested | [docs/perf.md](docs/perf.md#7-prospect-search-with-trigram-indexes-november-2026) |
| Assistant eval, 150 inquiries, **mock provider** | 87.3% accuracy, **0 hallucinated prices**, handoff precision 0.92 / recall 0.95 | [evals/results.md](evals/results.md) |
| Assistant eval, same 150 inquiries, **Claude** (`claude-opus-5-5`) | v1 80.7% (rescored) → v2 **96.7%** accuracy, **0 hallucinated prices**; synthetic questions, one run per version | [v1](evals/results-claude-v1-rescored.md), [v2](evals/results-claude-v2.md), [history](docs/assistant.md#history-measured) |
| Dependency scans | pip-audit 26 → 0 advisories; npm audit 30 → 4 (0 high, 4 accepted with reasons); Semgrep 0 findings | [SECURITY.md](SECURITY.md#dependency-and-static-analysis-results) |

The mock-provider eval checks the pipeline, tools, guardrails and scoring. It doesn't measure
model quality. The performance numbers were measured on a 4-vCPU container, with the load
generator on the same machine. See each linked page for the setup and caveats.

## Development

```bash
cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```
```bash
export DJANGO_DEBUG=true   # with DEBUG off, settings require a real DJANGO_SECRET_KEY
```
```bash
.venv/bin/python manage.py migrate && .venv/bin/python manage.py seed_demo --prospects 2000
```
```bash
.venv/bin/pytest
```
```bash
cd frontend && npm ci && npm run dev
```
```bash
npm test
```
```bash
npx playwright test
```

The Playwright test expects the API and the Vite dev server to be running.

| Task | Command |
|---|---|
| Assistant eval | `python evals/run_eval.py --provider mock` (or `anthropic`) |
| Query plans for the prospect list | `python manage.py perf_explain --query "status=CONTACTED"` |
| Load test | See [docs/perf.md](docs/perf.md#reproduce) |
| Reinstall the commit-msg hook after a fresh clone | `./scripts/install-hooks.sh` |

CI (`.github/workflows/ci.yml`) runs on every push and pull request:

- security: Semgrep, pip-audit and npm audit (fails on high severity);
- lint: ruff, eslint and tsc;
- backend tests against pgvector Postgres and Redis service containers;
- the eval smoke test;
- Jest and the production build;
- the Playwright flow against a seeded stack.

## Project layout

```
backend/
  apps/core/          tenancy mixin, role-based permission classes, rate limits, request metrics
  apps/accounts/      users, JWT login/refresh/logout, OIDC, roles, memberships, invites
  apps/properties/    properties, units, policies
  apps/crm/           prospects, conversations, messages, tours, applications, leases
  apps/integrations/  webhooks, idempotency ledger, outbound messages, Celery jobs, ILS sync
  apps/assistant/     retrieval, tools, guardrails, providers, chat API
  apps/audit/         append-only audit and access logs and their read APIs
frontend/             React app, Jest tests, Playwright e2e
evals/                150-inquiry eval, fixture, runner, results
docs/                 access.md, perf.md, assistant.md, integrations.md, screenshots
keycloak/             local Keycloak realm for single sign-on
```

## Further reading

- [docs/access.md](docs/access.md): roles, SSO, invites, deprovisioning, access log
- [docs/perf.md](docs/perf.md): N+1 diagnosis, query plans, load-test method and results
- [docs/assistant.md](docs/assistant.md): assistant design, handoff rules, eval history
- [docs/integrations.md](docs/integrations.md): webhooks, idempotency, retries, a real-worker run
- [SECURITY.md](SECURITY.md): threat model, controls mapped to code, scan results, known limitations
