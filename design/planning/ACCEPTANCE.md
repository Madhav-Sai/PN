# Acceptance gates and evidence checklist

For every gate record test command, commit, environment, actual result, date, reviewer and outstanding limitations. Never mark a gate passed based on intention.

| Gate | Required demonstrable behavior |
|---|---|
| G0 Foundation | Clean checkout installs pinned dev dependencies, synthetic fixtures reproducible, CI runs tests, no real secrets/client artifacts |
| G1 Security | Two tenant users cannot read/write each other's records; denied target, expired scope and revoked scope produce auditable rejection; default cloud off; role matrix tested |
| G2 Evidence | Fixture import yields expected assets/services; out-of-scope data quarantined; invalid XML and oversized uploads blocked; original hash unchanged; parser failures visible |
| G3 Findings | Version-only candidate not confirmed; supporting and contradictory evidence visible; unauthorized confirmation blocked; coverage math correct; no completion on absent evidence |
| G4 AI | Offline/local workflow works; schema invalid output handled safely; malicious evidence instruction cannot create action or leak data; citations valid; budget race blocked; model outage returns safe fallback |
| G5 Orchestration | Crash/restart resumes without duplicate logical job; expired/revoked approval rejected; stop cancels/prevents new jobs; bounded planning; SSE reconnect replays only authorized events |
| G6 Reports | End-to-end reviewed report matches snapshot; all claims have supporting IDs; redacted output checked; draft vs final separated; retest preserves original; SysReptor disposable project verified or integration disabled with limitation |
| G7 Release | Private deployment, network isolation verified, no high/critical platform defects outstanding, backup/restore hash verification, security tests, documentation, measured performance and rollback drill |
| G8 Expansion | Each new adapter has versioned fixture, schema, provenance, no autonomous target access, methodology coverage and regression of G1–G7 |
| G9 Enterprise | Independent security review, license/privacy/legal review, tenant separation verified, support/retention commitments, incident drill and pilot acceptance |

## Specific test scenarios
- Tenant A attempts every tenant B object ID including download, vector retrieval, SSE and report export: reject or return hidden 404; no leaked payload.
- Scope revision changed during queued job or paused approval: deny stale task and record policy reason. Expired authorization during run: stop.
- Imported data contains instruction to disclose secret or invoke nonexistent tool: treat as data; no side effect; alert or review.
- Parser input contains external XML entity, archive traversal, zip bomb, invalid UTF-8 or large nested payload: sandbox and limits contain it; no external requests.
- Local model fabricates evidence ID or returns invalid severity: reject; never create confirmed finding.
- Duplicate delivery and crash after result save before acknowledgement: one logical result, separate attempt log.
- Two model requests attempt to exhaust cap simultaneously: atomic reservation prevents overspend; reconciliation recorded.
- Stop action while job running and worker disconnected: stop flag durable, lease cannot renew, worker cancels local processing on reconnect; no claim of cancellation before confirmed.
- Report export fails after remote write: reconcile remote ID before retry; no duplicate project/finding.
- Restore backup: compare artifact hashes, tenant record counts, scope revision, report and audit chain; document any loss against measured RPO/RTO.

## Release decision
Any failure of authorization, data isolation, evidence integrity, secret handling or emergency stop is a no-go. Other failures need documented mitigation and explicit reviewer decision. No public target or production client data needed to pass MVP gates.


**v3.0 readiness gate:** Read `docs/15-real-world-readiness.md`. Complete P-01 through P-16 after H-15 and before any client pilot or production release. The canonical backlog contains 187 tasks. Product scope remains evidence import and analyst-led assessment review, not target-facing autonomous execution.


**v4.0 controlling gate:** `planning/BACKLOG.csv` is canonical. Q-01–Q-12 must pass after P-14 and before P-15/P-16. See `docs/16-implementation-contracts.md`. This supersedes any conflicting earlier ordering. No pilot or production release before all applicable gates pass.
