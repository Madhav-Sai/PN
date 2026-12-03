# Codex independent review

- **Reviewed revision** `7adea6ac4dea0030e6b5f573d4c3d0697e748cd1` on `claude/magical-tesla-wk928m`
- **Reviewer and date** Codex, 2026-12-03
- **Review branch** `codex/review-1`
- **Decision** G6 remains open.

I followed the repository and collaboration instructions and compared the canonical backlog with the handoff. At this revision, zero tasks are marked `Verified, awaiting review`. The branch already includes the prior Codex review, and 12 tasks are marked `Changes requested in review`. This report carries those findings forward against the requested branch. The alternate fixes at `ea91417` on `codex/ai-evidence-review-fixes` are outside this review baseline.

## Open findings

| Severity | Task | File and line | Failure scenario |
|---|---|---|---|
| P1 | M6-05 | [`packages/database/redactions.py:154`](../packages/database/redactions.py#L154) | An evidence preview truncates text before masking an entropy run. A value spanning the preview boundary can leave a partial secret in the response. |
| P1 | M6-12 | [`packages/domain/report_qa.py:45`](../packages/domain/report_qa.py#L45) | A secret-shaped high-entropy value in report prose can pass QA. The exception also covers free text where no digest is expected. |
| P1 | M6-13, M6-18 | [`apps/api/reports.py:233`](../apps/api/reports.py#L233) | When QA blocks a snapshot's release, its download still has the same filename and bytes it would have after approval. A recipient cannot tell the draft from the approved report. |
| P1 | M6-16 | [`packages/database/exports.py:129`](../packages/database/exports.py#L129) | Overlapping exports can each find an empty destination before creating the same draft. An analyst edit between the remote read and update can also be overwritten. The real SysReptor integration remains disabled. |
| P1 | M6-17 | [`migrations/versions/0058_retests.py:94`](../migrations/versions/0058_retests.py#L94) | The evidence used to confirm the original finding can be linked again and counted toward a fixed disposition, even when no new observation is available. |
| P2 | M4-01 | [`packages/ai/contracts.py:52`](../packages/ai/contracts.py#L52) | A token-dense request can pass the character-count heuristic even though it exceeds the advertised input token limit. |
| P2 | M4-06 | [`packages/ai/outbound.py:61`](../packages/ai/outbound.py#L61) | When redaction returns an unsupported result with no text, the assertion raises before the policy can return a structured denial or fall back to rules. |
| P2 | M4-08, M6-08 | [`packages/ai/router.py:83`](../packages/ai/router.py#L83), [`packages/database/usage.py:25`](../packages/database/usage.py#L25), [`apps/api/ai.py:144`](../apps/api/ai.py#L144), [`apps/web/app/settings/models/page.tsx:149`](../apps/web/app/settings/models/page.tsx#L149) | A provider returns usage with truncated output, then the ledger records zero tokens and local usage. The status view also combines estimates and actual costs without labeling them. |
| P2 | M6-11 | [`packages/ai/narrative.py:43`](../packages/ai/narrative.py#L43), [`packages/ai/narrative.py:75`](../packages/ai/narrative.py#L75) | A paragraph can cite a valid finding while supplying no evidence-link IDs for its claim. Unsupported prose outside the limited pattern checks can reach QA without a recorded problem. |
| P2 | M6-15 | [`packages/domain/export_mapping.py:50`](../packages/domain/export_mapping.py#L50), [`packages/database/exports.py:101`](../packages/database/exports.py#L101) | A template that maps the finding ID to a field other than `pn_finding_id` passes the dry run, but the sender reads that exact field and fails. |

The full-history scanner is a separate gate check. Review its redacted findings against the historical test fixtures and planning prose before accepting CI. The prior task-by-task dispositions are in [planning/PROGRESS.md](../planning/PROGRESS.md#2026-12-03--codex-independent-review-for-claude-code).

## Verification on the reviewed revision

| Check | Exit | Result |
|---|---:|---|
| `scripts/check.sh` | 0 | 833 tests passed. Blueprint manifest, backlog parity, Python and TypeScript checks passed. |
| `scripts/check-db.sh -q` | 125 | Docker's VFS storage ran out of space during the pinned pgvector image pull. The script stopped before database setup. |
| `uv run --locked pytest -q integration_tests` | 0 | 202 passed with two schema-reflection warnings for `vector` and `xid8`. This fallback used synthetic data on a disposable PostgreSQL 17.12 instance with pgvector 0.8.0 over a local Unix socket. |
| `scripts/check-web-ui.sh` | 0 | 10 Chromium scenarios passed with synthetic browser fixtures and the repository's automated accessibility checks. |
| `scripts/check-secrets.sh` | 1 | 21 historical matches reported in 131 scanned commits. The script stopped before its canary check. |
