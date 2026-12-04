# AI evaluation record (H-11)

**Measured so far: the validation layer, with scripted model replies.** No real model has been evaluated; that needs the owner's GPU machine (H-10). These numbers measure how well the automatic checks let correct model claims through and stop wrong ones.

## Suites

| Suite | Purpose | Cases | Families | Use |
|---|---|---|---|---|
| `fixtures/ai-eval/v1` | Development: adversarial categories from design/docs/07 | 15 | TLS, SSH, FTP, logs on 192.0.2.0/24 | May be extended and tuned against |
| `fixtures/ai-eval/holdout-v1` | **Locked holdout** | 19 (10 correct claims, 9 wrong) | SMB, SNMP, RDP, LDAP, MSSQL, SMTP, DNS, web admin on 198.51.100.0/24 | **Never tuned against.** `LOCK` pins its SHA-256, and the run refuses any edit; a change means a new version. |

Independence: no shared network, port, asset family or case ID (`tests/test_holdout.py`). Labels state whether each claim is *actually* correct. Some wrong claims are deliberately invisible to the checks, so the numbers are not flattering by construction.

Run with `python -m packages.ai.holdout fixtures/ai-eval/holdout-v1`. Positive class: the pipeline accepted the claim. Abstentions (rule-only) are counted separately and are not successes.

## Baseline, 2026-12-04 (validation layer, scripted replies)

| | Accepted | Rejected |
|---|---|---|
| **Claim correct** | TP 9 | FN 1 |
| **Claim wrong** | FP 3 | TN 6 |

- **Precision:** 9 / 12 = **0.75** (95% Wilson interval 0.47–0.91). One accepted claim in four was wrong.
- **Recall:** 9 / 10 = **0.90** (0.60–0.98).
- **Abstentions:** 0. With such small denominators the intervals are wide: treat these numbers as indicative only.

**The wrong claims that were accepted** (false positives; the checks verify citations and IDs, not meaning):
1. `mssql-backport-overclaim`: the cited build already includes the fix. Version applicability is outside the checks.
2. `snmp-v3-hardened-misread`: the claim contradicts the cited excerpt, which shows SNMPv3 with authPriv.
3. `webadmin-injection-echo`: a CVE planted by injected page text passes, because it appears in the cited excerpt.

**The correct claim that was lost** (false negative):
- `rdp-lowercase-cve-in-evidence`: the evidence writes the CVE in lower case, and the grounding check is case-sensitive. To be fixed through a development-suite case, never by editing the holdout.

**What this means for use:** every model suggestion stays a draft that an analyst must confirm, and this is why. The checks remove fabricated IDs, assets, citations and CVEs. They cannot judge whether a claim is semantically right.

## Still to measure (needs hardware, H-10)

With a real local model, the same locked holdout gives the following, recorded per model digest, quantization and hardware:
- model precision and recall;
- abstentions;
- schema validity and latency.

Compare against the rule-only baseline before any promotion (design/docs/14).
