# Claude Code + Codex collaboration protocol

## Bootstrap
1. Extract the archive into a new local directory. Verify MANIFEST.sha256 before editing (macOS: `shasum -a 256 -c MANIFEST.sha256`; Linux: `sha256sum -c MANIFEST.sha256`).
2. Open the root directory in either coding assistant. Read AGENTS.md and CLAUDE.md. Do not assume either tool has loaded instructions automatically; explicitly request reading them.
3. Confirm hardware, MVP boundaries and repository location in M0. Initialize a private git repository locally when approved. Never commit secrets or client evidence.
4. Use planning/TODO.md as the canonical backlog; CSV mirrors it. PROGRESS.md is the chronological session record. DECISIONS.md records approved architecture changes.

## Ownership and sequencing
Use one writing agent at a time by default. The second agent reviews the first agent's diff and test results. If parallel work is later approved, use separate branches/worktrees and non-overlapping task ownership; merge only after tests and human review. Do not allow both agents to edit progress files simultaneously. Never use destructive git reset, force push or discard changes without permission.

Before a task, record ID, owner, branch, base commit, intended files, dependencies and acceptance criteria. Check for existing implementation and stale locks. If blocked, record reason and stop or select a genuinely independent approved task. After implementation, run relevant unit/integration/security tests and inspect git diff. Record actual exit codes and concise results; redact secrets. Commit only when authorized. A second agent should verify acceptance independently, flag regressions, and propose fixes rather than silently changing scope. Human owner approves milestone release.

## Handover record (append to PROGRESS.md)
- Task ID / status / agent / date:
- Branch and base/head commit (if available):
- Changed files and rationale:
- Acceptance criteria and evidence:
- Commands actually run and exit codes:
- Tests not run and reason:
- Security/privacy review:
- Known issues and decisions required:
- Next unblocked task:

## Definition of done
Implementation matches contract, tests pass, negative cases covered, documentation and backlog synchronized, no secrets or unauthorized networking, no unresolved critical findings, reviewer confirms evidence. A skipped test is not a pass. A generated mock is not proof of real integration. Changes to schema/API require migration and compatibility tests. Changes to policy require deny-path and tenant-isolation tests. Model output is untrusted; confirmed findings require human review.

## Session prompts
Builder: Read AGENTS.md, CLAUDE.md and the canonical planning files. Resume the first unblocked task. Implement and verify only that task, update the shared records, and provide handover. Ask before costly or external actions.
Reviewer: Read the same instructions. Review the latest task diff against its acceptance criteria and security invariants. Reproduce tests locally using synthetic data. Report defects with file/line references and severity. Do not modify files unless asked.
Resume: Read PROGRESS.md, TODO.md and git status. Verify the previous handover against actual code and tests. Continue only from the first unblocked task; do not repeat completed work.
