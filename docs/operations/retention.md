# Retention, legal holds and deletion (M7-09)

Client evidence is kept only as long as the contract allows. Deleting it takes two people and a cooling-off period, and nothing is ever deleted automatically.

## The flow

1. **Close.** The engagement's lead closes it: `POST /v1/engagements/{id}/close` with a reason. Closed is final: no uploads, imports, tasks or stops after that.
2. **Retention policy.** An organization owner sets how many days closed engagements are kept: `PUT /v1/organizations/retention {"retention_days": 365}`, or `null` to keep them until deleted on request.
   - Nothing is deleted when the period ends. The monitor raises `retention_due` (see `monitoring.md`) so someone acts.
3. **Request.** The lead asks to delete their own closed engagement: `POST /v1/engagements/{id}/deletion-requests {"reason": "..."}`.
4. **Decide.** An owner approves or rejects it: `POST /v1/deletion-requests/{id}/decision {"decision": "approve", "reason": "..."}`.
   - The owner is never the requester; the database refuses that.
   - Owners see the request (engagement ID, reason, requester), not the engagement's contents. Their role has no access to engagement content.
   - Either the requester or an owner can cancel before execution: `POST /v1/deletion-requests/{id}/cancel`.
5. **Legal hold.** An owner can place a hold on any engagement in the organization: `POST /v1/legal-holds {"engagement_id": "...", "reason": "..."}`. It is released with `POST /v1/legal-holds/{id}/release`.
   - While a hold is active, no deletion can be requested, approved or executed, even one already approved.
6. **Purge.** The operator runs, for example daily from cron, outside the backup window:

   ```
   docker compose run --rm --no-deps -T \
     -v /etc/pn-sentinel/admin:/run/admin:ro -e DATABASE_URL_FILE=/run/admin/admin-url \
     api python -m packages.database.retention purge --min-age-hours 24
   ```

   - Requests approved less than `--min-age-hours` ago are skipped. The cooling-off period is at least one hour (default 24), so a mistaken approval can still be cancelled. The database enforces the one-hour minimum itself, not only this command.
   - `status` shows what is waiting.

Every step is recorded in the audit trail:
- `engagement.closed`;
- `engagement.deletion_requested`, `engagement.deletion_approved`, `engagement.deletion_rejected`, `engagement.deletion_cancelled`;
- `engagement.legal_hold_placed`, `engagement.legal_hold_released`;
- `organization.retention_set`;
- `engagement.purged`.

## What a purge removes and keeps

**Removed**, in one database transaction: every row of the engagement in every table that carries an `engagement_id`, and then the engagement itself. That covers:
- evidence and derived artifacts;
- observations, assets, aliases and services;
- findings, their revisions and evidence links;
- report snapshots, narratives, releases and exports;
- runs, tasks, leases and model usage;
- checks, retests and legal-hold history.

The tables are found from the database catalog, so a table added later is included without code changes. The purge then verifies that no row of the engagement remains anywhere. After the transaction commits, the stored evidence files are deleted. A file step that fails is listed and retried on the next run.

**Kept:**
- **The deletion request and its tombstone:** row counts per table, the number of files, a SHA-256 digest over the deleted evidence hashes, and the time. It holds no names, scope, evidence or findings.
- **The audit trail:** it is hash-chained, and it records actions, not content.
- **The budget ledger:** amounts already spent, so the month's model budget stays correct.

**Backups.** Backups taken before the purge still contain the engagement until they expire (30 days by default, see `backup-restore.md`). The contract's deletion deadline must allow for that.

**How it is enforced.** Evidence tables are append-only, and their guards refuse even the owner. The purge function runs as the schema owner and is executable by no application role. It lifts those guards and forced row security only inside its own transaction, holding each table exclusively, and restores them before commit; the test suite checks that.

Because it holds those tables exclusively, run it in a quiet window. It gives up after 10 seconds rather than queue behind live work.

**Rule: engagement content never enters the knowledge base.** Knowledge documents and their embeddings are organization or shared reference material: curated, approved, and carrying no engagement ID. That is why a purge does not touch them. Ingesting engagement evidence, findings or report text into the knowledge base would put client data outside retention and deletion, so it is not allowed. Any future feature that wants it needs an engagement-scoped store instead.

**All tenants are affected while a purge runs.** It locks every engagement table, for every organization, until it commits. It usually takes seconds, but schedule it as a maintenance window.
