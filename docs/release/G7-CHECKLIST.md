# G7 release gate checklist (M7-13)

**Candidate:** MVP release candidate `0.7.0-rc.1`, at the commit that adds this file on `claude/magical-tesla-wk928m`. It is not tagged and not approved; a tag is created only after the owner approves the gate.

**Gate result: NOT PASSED. Blocked on owner items.**

The G7 criteria come from design/planning/ACCEPTANCE.md. Each row records the evidence, not a certification.

| G7 criterion | Status | Evidence |
|---|---|---|
| Private deployment | **Not met** | Home-server kit ready and tested here (`scripts/deploy-home.sh`, `docs/deploy/HOME-SERVER.md`; Tailscale-only, Tailscale certificates). The owner installs it on DEVIL at the end, by decision. |
| Network isolation verified | Met on staging | `tests/test_compose_hardening.py`; probes on running stacks: web→db and proxy→db blocked, parser with no network, internal back-end networks. Repeat on the real host. Open: S-4, web egress through the ingress network. |
| No high or critical platform defects outstanding | **Not met** | `SECURITY-REVIEW.md`, issue register: S-3 (no human security review) open. S-1 fixed (Python 3.13); S-2 accepted by the owner. |
| Backup and restore with hash verification | Met | Signed, encrypted backups (`apps/ops/backup.py`). Restore drill: table digests, stop flags, audit chains, and every artifact's SHA-256 and size identical; crash test lost no acknowledged commit (`backup-restore.md`, PROGRESS 2026-12-03/04) |
| Security tests | Met | `SECURITY-REVIEW.md`: suites, gitleaks, supply chain, bandit triage, threat-to-test map. Every task independently reviewed (AI reviewer) except the latest fixes. |
| Documentation | Met | `docs/operations/` (runbooks, backup and restore, monitoring, retention), `docs/integrations/`, `docs/release/`, `docs/DEVELOPMENT.md` |
| Measured performance | Partly met | `BENCHMARK.md`: 250 assets, p95 under 2 s, measured in the development container, **not** reference hardware. Model throughput not measured (M4 hardware). |
| Rollback drill | Met on staging | `runbooks.md`: upgrade 0059→0060 and rollback, no rows lost; re-upgrade passes |

## What the owner must do to pass G7

1. Install on the chosen home server (DEVIL) with `docs/deploy/HOME-SERVER.md`. Then repeat the network probes, the benchmark and the restore drill on that hardware (M7-04, M7-05).
2. Done: S-1 fixed (Python 3.13) and S-2 accepted, 2026-12-04.
3. Arrange a human security review (S-3) before any client data.
4. Confirm the licenses (S-6) and choose the backup destination and key custody.
5. Approve the gate. Then the candidate is tagged `v0.7.0` and the release notes are finalized.

## Other blocked items, not part of G7 but needed before a pilot

- M4-03, M4-04, M4-16: a real local model, which needs GPU hardware.
- M6-14: a SysReptor instance for report export; the memory stand-in is tested.
- The H hardening and P readiness gates (design/docs/13–15), and the Q contracts (design/docs/16).
