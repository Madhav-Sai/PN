# Cross-agent review protocol and release checklist

One writer per task; second agent reviews the diff from a clean checkout, without changing files until ownership is handed over. Record task ID, base commit, changed paths, test commands, actual exit codes, remaining risks and next owner. Never paste secrets or client artifacts into coding-agent prompts. No automatic deployment, paid API activation or production data access. Require owner approval for architecture changes, destructive migrations and external exposure.

Review sequence: requirements -> policy boundaries -> data integrity -> failure paths -> tests -> documentation -> reproducibility. Reviewers reproduce tests rather than trusting generated summaries. A failed test blocks completion; flaky tests are tracked and investigated, not silently disabled. Keep changes small and reversible. Use a private repository and review policy-sensitive changes independently.

Before pilot: [ ] hardware benchmark [ ] offline mode [ ] tenant isolation [ ] parser quarantine [ ] stop/revocation races [ ] restart and restore [ ] model holdout [ ] report evidence integrity [ ] licensing review [ ] independent security review [ ] owner approval. Record actual evidence for each item; this checklist is not a certification.

## Starting prompt (both agents)
Read README.md, AGENTS.md, CLAUDE.md, docs/ and planning/. Verify the manifest using python3 verify_blueprint.py. Follow the canonical backlog and start M0-01. Treat docs/13 and docs/14 as additional requirements; the existing policy remains authoritative. Implement one task at a time with tests and actual results. Do not skip the hardening gate before a pilot or production release. Ask the owner about blockers. Use synthetic data and mock providers first. Do not invent integration capabilities or enable paid services without approval.


**v3.0 readiness gate:** Read `docs/15-real-world-readiness.md`. Complete P-01 through P-16 after H-15 and before any client pilot or production release. The canonical backlog contains 187 tasks. Product scope remains evidence import and analyst-led assessment review, not target-facing autonomous execution.


**v4.0 controlling gate:** `planning/BACKLOG.csv` is canonical. Q-01–Q-12 must pass after P-14 and before P-15/P-16. See `docs/16-implementation-contracts.md`. This supersedes any conflicting earlier ordering. No pilot or production release before all applicable gates pass.
