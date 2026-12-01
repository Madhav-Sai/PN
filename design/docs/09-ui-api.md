# 09 — User experience, API and events

## Screens
1. Login/onboarding: organization selection, identity, local deployment health, model configuration.
2. Dashboard: engagement status, findings by severity, overdue approvals, coverage and budget; label estimated versus actual.
3. New engagement wizard: target entry, exclusions, authorization reference, activity window, data policy, reviewer, assessment mode. Activation separate from draft save.
4. Workspace: asset table and detail, methodology coverage, run timeline, evidence library, findings, analyst notes and agent decision summaries.
5. Live activity: sequence-based SSE, filters by job/agent/status, pause/stop/resume, blocked reasons, current limits. Do not show private chain-of-thought; show concise decisions and linked evidence.
6. Approvals: exact input summary, destination, scope revision, risk, expiry, deny/approve with reason. Avoid approve-all for sensitive operations.
7. Findings: review panel with supporting/contradictory evidence, source, severity vector, merge and retest workflow.
8. Reporting: preview, QA checklist, reviewer, export and version history; no auto-release.
9. Admin: members/roles, policy, integration allowlist, model health, budgets, retention, audit, backup status.
10. Future: asset relationship graph and red-team exercise timeline; accessible table alternatives.

## API v1 draft
All endpoints authenticated except limited health; use tenant context from membership, never trust request org_id. Validate engagement/resource membership; use opaque IDs, pagination/cursor, strict schemas, correlation ID, idempotency for create actions, optimistic version on mutations. Return 401 unauthenticated, 403 permission/policy denial, 404 for hidden cross-tenant resources, 409 conflict, 422 validation, 429 budget/rate limit, 503 transient dependency. Do not echo secrets or raw artifact content in errors.

| Method/path | Behavior |
|---|---|
| GET /health/live, /health/ready | Minimal health; detailed diagnostics admin-only |
| GET /v1/me | identity and allowed organizations |
| GET/POST /v1/engagements | list/create draft |
| GET /v1/engagements/{id} | scoped details |
| POST /v1/engagements/{id}/scope-revisions | draft new scope |
| POST /v1/scope-revisions/{id}/approve | lead approval with revision and reason |
| POST /v1/engagements/{id}/runs | start approved bounded run |
| GET /v1/runs/{id} | state, counters, reason |
| POST /v1/runs/{id}/pause, /resume, /cancel | controlled state transition |
| POST /v1/engagements/{id}/stop | durable emergency stop |
| GET /v1/runs/{id}/events | SSE with Last-Event-ID |
| GET /v1/engagements/{id}/assets | paginated assets |
| GET /v1/assets/{id}/services | inventory detail |
| POST /v1/engagements/{id}/artifacts | scoped upload/quarantine |
| GET /v1/artifacts/{id} | metadata |
| GET /v1/artifacts/{id}/content | authorized download |
| POST /v1/artifacts/{id}/parse | registered parser job |
| GET /v1/runs/{id}/tasks | task state |
| GET /v1/engagements/{id}/approvals | pending requests |
| POST /v1/approvals/{id}/decision | bind reviewer, version, expiry |
| GET /v1/engagements/{id}/findings | filters, pagination |
| POST /v1/engagements/{id}/findings | analyst draft |
| POST /v1/findings/{id}/review | disposition with evidence/reason |
| GET /v1/engagements/{id}/coverage | calculated matrix |
| POST /v1/checks/{id}/review | status and evidence |
| POST /v1/findings/{id}/retests | new evidence and review |
| POST /v1/engagements/{id}/reports | draft snapshot |
| POST /v1/reports/{id}/approve | review/freeze |
| POST /v1/reports/{id}/exports | authorized format/destination |
| GET /v1/engagements/{id}/audit | access-controlled events |
| GET /v1/usage | model usage and budgets |

## Event contract
Event envelope: event_id, sequence, tenant_id (internal), engagement_id, run_id, task_id nullable, type, timestamp, correlation_id, payload version, safe summary and resource references. Event types: engagement.activated, run.started, task.proposed, policy.denied, approval.requested, approval.decided, task.queued, task.started, evidence.created, task.completed, finding.drafted, finding.reviewed, run.paused, run.stopped, budget.exhausted, report.drafted, report.approved, export.completed. Never stream raw secrets/artifacts. Replay events from authorized cursor; handle reconnect and duplicate event IDs. UI displays server-authoritative state; no fake progress percentages.

## Accessibility and UX tests
Keyboard-only navigation, focus management, screen-reader labels, mobile responsive table/detail, color-independent severity/status, confirmation for irreversible actions, loading/error/empty states, retry links, accessible graph alternatives. Show timestamps with local timezone plus UTC detail; store UTC. Tests cover lost connection, expired session, conflicting review, stop while run in progress and unauthorized deep link.
