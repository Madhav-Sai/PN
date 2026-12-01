# PN Sentinel — repository instructions for Codex and all coding agents

Read README.md, planning/CODING-AGENT-PROMPT.md, planning/BUILD-ORDER.md, planning/TODO.md, planning/ACCEPTANCE.md, planning/PROGRESS.md and planning/DECISIONS.md before changing code. Read all relevant docs and contracts; on first session read the entire blueprint. Follow planning/AGENT-COLLABORATION.md. These rules apply to Claude Code too. Do not weaken security boundaries or substitute unrestricted execution for evidence analysis. The blueprint is not implemented software.

Select the first unblocked unchecked task. Inspect git status and existing work; never overwrite another agent's changes. Record task ownership before editing. Implement one bounded task, test it, review the diff, update TODO, BACKLOG and PROGRESS only on verified completion. Record test commands, results, limitations and next task. Stop at milestone gates for review. No paid services, external deployment, secret disclosure or client data transfer without explicit approval. Use synthetic fixtures and mock providers by default. No autonomous offensive execution or target-network access for workers.

Version 2.0: complete the H hardening gate after M7 and before any pilot or production release; see docs/13-engineering-hardening.md, docs/14-evaluation-and-product-readiness.md and planning/REVIEW-AND-RELEASE.md.


**v3.0 readiness gate:** Read `docs/15-real-world-readiness.md`. Complete P-01 through P-16 after H-15 and before any client pilot or production release. The canonical backlog contains 187 tasks. Product scope remains evidence import and analyst-led assessment review, not target-facing autonomous execution.


**v4.0 controlling gate:** `planning/BACKLOG.csv` is canonical. Q-01–Q-12 must pass after P-14 and before P-15/P-16. See `docs/16-implementation-contracts.md`. This supersedes any conflicting earlier ordering. No pilot or production release before all applicable gates pass.
