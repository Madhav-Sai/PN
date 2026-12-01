# Changelog

## Unreleased

- M0-01 records the v4.0 MVP scope, architecture decisions and open choices. The repository preserves the original verified blueprint and generates the live checklist from the canonical backlog. Local verification passed and independent review is pending.
- M0-04 adds pinned FastAPI and Next.js workspaces, an API liveness endpoint and a web development shell.
- M0-05 adds pinned lint, type and test tooling with a single local check command.
- M0-06 adds the local Compose stack with internal PostgreSQL and API services and loopback-only web ingress.
- M0-07 adds the versioned network fixture, expected review and rejection outcomes, and integrity tests.
- M0-08 adds GitHub Actions for clean-checkout builds, tests and secret scanning with a verified negative test.
- M0-09 documents the clean developer setup and records the G0 foundation evidence for review.
- M1-01 adds validated UUID identifiers and typed identity, membership and engagement states.
- M1-02 adds pinned PostgreSQL migrations and a real upgrade and rollback check against a disposable PostgreSQL 17 database.
- M1-03 creates the PostgreSQL organization, user and membership schema and verifies its constraints.
- M1-04 adds OIDC authorization code with PKCE, server-side sessions, guarded logout and synthetic protocol tests.
- M1-05 adds a membership permission matrix and protected organization details and roster endpoints.
- M1-06 adds PostgreSQL row-level isolation for the current tenant records and separate restricted database pools.
- M1-07 adds a lead-only, tenant-scoped API for creating and reading network assessment drafts.
- M1-08 adds offline canonicalization for scope target identifiers and tests ambiguous input rejection.
- M1-09 adds versioned rules of engagement with normalized scope, a stable digest and database-enforced immutability.
