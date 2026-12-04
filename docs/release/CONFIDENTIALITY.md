# Client confidentiality controls (P-10)

Each control, how it is enforced, and the tests that prove it. Every test listed is in `integration_tests/test_membership_access.py`, unless a different file is named.

| Control | Enforced by | Proved by |
|---|---|---|
| **Tenant isolation, every table** | Row security on every table with `org_id`, bound to the session's organization. Six owner-written tables are enabled but not forced, by design, and listed explicitly in the test | `test_p10_every_tenant_table_is_isolated_from_another_organization`: a populated engagement, read by a lead of another organization, shows 0 rows in every tenant table. Mutation: a permissive read policy on `finding_validations` is caught. Also `test_g1_tenant_b_cannot_read_or_write_any_tenant_a_object`, `test_runtime_isolates_both_tenants_and_clears_pooled_context` |
| **Redaction** | Only redacted copies are previewed. Flagged values the redactor cannot locate withhold the preview. Release QA scans every free-text field before escaping | `test_redaction_masks_known_secrets_flags_ambiguity_and_keeps_original`, `test_preview_is_withheld_when_flagged_values_cannot_be_located`, `test_a_random_run_across_the_preview_cut_shows_no_part_of_it`, `tests/test_redaction.py`, `tests/test_report_qa.py` |
| **Originals and downloads** | A download grant is single-use, bound to one user, and re-authorized when used. The file is never rendered in the browser. Revoked evidence is never served | `test_download_is_single_use_user_bound_and_never_rendered`, `test_download_denies_expired_other_user_other_tenant_and_forged_tokens`, `test_r3_reviewers_inspect_redacted_sources_but_cannot_download`, `test_h09_revoked_content_is_not_served_and_leaves_the_inventory` |
| **Retention and deletion** | Retention is owner-only. Deletion needs two people and a cooling-off period. Legal holds block deletion. A purge removes every row and file and keeps a tombstone | `test_m7_09_two_person_deletion_purges_every_row_and_file_and_keeps_a_tombstone`, `test_m7_09_retention_policy_is_owner_only_and_reported_by_the_monitor`, `docs/operations/retention.md` |
| **Export permissions** | Only the lead may send a report out, and only a released snapshot. Release needs an independent reviewer and passing QA | `test_p10_only_a_lead_can_send_a_report_out`, `test_only_a_reviewer_releases_a_checked_snapshot_and_amendments_preserve_it`, `test_export_retries_never_duplicate_and_remote_edits_are_not_overwritten` |
| **No external model by default** | The model router has no cloud slot unless one is constructed explicitly, and no production code constructs one. The client can refuse AI per engagement (P-01, `ai_processing: none`). Outbound payloads need approval of the exact payload | `tests/test_confidentiality.py`, `tests/test_outbound_policy.py`, `test_no_model_sees_an_engagement_whose_client_refused_ai` |

## Known limits

- Backups keep deleted data until they expire. The retention period must fit inside the contract's deletion deadline (`docs/operations/backup-restore.md`).
- Isolation is tested against the application roles. Database superusers and the operator of the host can read everything. Protect the server accordingly (`docs/deploy/HOME-SERVER.md`).
- Only one model entry point (narrative drafting) is reachable today. Any new caller must check `ai_processing` (review note on P-01).
