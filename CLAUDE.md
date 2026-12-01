# Claude Code project instructions

@AGENTS.md

Use the same canonical task IDs, acceptance criteria and handover process as Codex. Read design/planning/AGENT-COLLABORATION.md and design/planning/CODING-AGENT-PROMPT.md. Do not create a competing roadmap. Do not mark work complete based on a summary from another agent: inspect the diff and reproduce relevant tests. Never enable blanket permissions or bypass approval prompts. Read planning/PROGRESS.md for the current handover. Start with an independent review of any task awaiting review, then resume the first unblocked task if taking ownership as writer.

Version 2.0: complete the H hardening gate after M7 and before any pilot or production release; see design/docs/13-engineering-hardening.md, design/docs/14-evaluation-and-product-readiness.md and design/planning/REVIEW-AND-RELEASE.md.


**v3.0 readiness gate:** Read `design/docs/15-real-world-readiness.md`. Complete P-01 through P-16 after H-15 and before any client pilot or production release. The canonical backlog contains 187 tasks. Product scope remains evidence import and analyst-led assessment review, not target-facing autonomous execution.


**v4.0 controlling gate:** `planning/BACKLOG.csv` is canonical. Q-01–Q-12 must pass after P-14 and before P-15/P-16. See `design/docs/16-implementation-contracts.md`. This supersedes any conflicting earlier ordering. No pilot or production release before all applicable gates pass.
