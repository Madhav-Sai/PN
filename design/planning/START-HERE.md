# First session — copyable launch prompt

Read AGENTS.md, CLAUDE.md, README.md and every file in docs/, contracts/ and planning/. Build PN Sentinel using the shared task backlog, beginning at M0-01. Follow the security constraints and milestone gates. Keep all work local, use mock providers and synthetic evidence first, and require no paid AI subscription. Do not claim the platform or integrations work until tests prove it. Maintain progress so Claude Code and Codex can alternate safely. At the end of each task record the actual verification results and next unblocked task. Ask me for decisions that block implementation.

## First-session checklist
- [ ] Verify archive integrity.
- [ ] Read all specifications and agent instructions.
- [ ] Confirm product boundaries and hardware inventory.
- [ ] Agree on private repository location and local development environment.
- [ ] Complete M0 tasks sequentially and verify G0 before M1.

The launch prompt is the same for both agents. The plan is a baseline, not a guarantee of completeness; add discovered requirements through DECISIONS.md and the canonical backlog, with dependencies and acceptance criteria.

Version 2.0: complete the H hardening gate after M7 and before any pilot or production release; see docs/13-engineering-hardening.md, docs/14-evaluation-and-product-readiness.md and planning/REVIEW-AND-RELEASE.md.


**v3.0 readiness gate:** Read `docs/15-real-world-readiness.md`. Complete P-01 through P-16 after H-15 and before any client pilot or production release. The canonical backlog contains 187 tasks. Product scope remains evidence import and analyst-led assessment review, not target-facing autonomous execution.


**v4.0 controlling gate:** `planning/BACKLOG.csv` is canonical. Q-01–Q-12 must pass after P-14 and before P-15/P-16. See `docs/16-implementation-contracts.md`. This supersedes any conflicting earlier ordering. No pilot or production release before all applicable gates pass.
