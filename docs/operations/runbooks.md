# Operational and rollback runbooks (M7-12)

For the operator of a private PN Sentinel server. Every command assumes the checkout at `/srv/pn-sentinel` and `C="docker compose -f compose.yaml -f <your production overlay>"`. Commands that need the owner database login use the admin URL file, as in `retention.md`. Keep a written log of each run: who, when, why and the outcome.

Related:
- `backup-restore.md`: backups, restore and drills.
- `monitoring.md`: alerts.
- `retention.md`: deletion.
- `../DEVELOPMENT.md`: the local staging rehearsal.

## 1. Daily and weekly

| When | Do |
|---|---|
| Every 5 min (cron) | `monitor check`; act on exit code 2 at once, and on 1 the same day |
| Daily (cron) | Signed, encrypted backup; retention purge outside the backup window |
| Weekly | Read `monitor.alert` lines; confirm a fresh signed backup exists (`verify --signer`) |
| Monthly, and after every schema change | Restore drill (`backup-restore.md`); record the JSON in PROGRESS |
| Each release | Security regression (`docs/release/SECURITY-REVIEW.md`); supply-chain check |

## 2. Emergency stop

Stop all work for every tenant at once. It takes effect at the next authorization check, and running tasks lose their leases:

```
$C run --rm --no-deps -T <admin url mount> api python -m packages.database.controls stop --operator "<name>" --reason "<why>"
```

Resume with `... controls resume ...`. Queued work is re-dispatched. To stop one engagement, its lead uses Stop in the UI (`POST /v1/engagements/{id}/stop`).

## 3. Upgrade

**Drill on staging, 2026-12-04:** 89b47da (schema 0059) upgraded to the current release (schema 0060).
- Took 30 s, including the image build and migration.
- **No rows lost in any table**, audit chain intact, evidence unchanged, smoke test PASS.

1. Read the release notes for migrations marked **irreversible** or **drops data on downgrade** (section 4).
2. Announce a window. Make sure no backup or purge is running.
3. **Back up and verify:** `python3 -m apps.ops.backup create ... && ... verify --signer ...`. Keep this backup until the upgrade is accepted.
4. Take a fingerprint: `python3 -m apps.ops.drill fingerprint > before-upgrade.json`.
5. Run `git fetch && git checkout <release tag>`, then build the images, pinned by digest (see `docs/release/DEPENDENCIES.md`).
6. **Migrate** with the owner login: `$C run --rm --no-deps -T <admin url mount> api alembic upgrade head`.
7. `$C up -d --wait`. Health checks must pass.
8. **Verify:**
   - `monitor check` exits 0;
   - a sign-in and an evidence import work;
   - `drill fingerprint` shows no table with fewer rows than before, unchanged artifacts and intact audit chains.
9. If any check fails, roll back (section 4) and keep the backup.

## 4. Rollback

**Drill on staging, 2026-12-04:** from schema 0060 back to 0059, with the previous images.
- Took 21 s.
- No rows lost in any remaining table, audit chain intact, previous release's smoke test PASS.
- Upgrading again afterwards also passed.

Choose the path:

**A. Application rollback (schema downgrade), when the downgrade keeps the data you need.**
1. `$C stop api web parser`.
2. `$C run --rm --no-deps -T <admin url mount> api alembic downgrade <previous revision>`. **Use the new release's image**, because it holds the downgrade code.
3. Check out the previous release and start its images: `$C up -d --no-build --wait`, or retag the previous images first.
4. Verify as in the upgrade, step 8.

**Downgrades that drop data.** Check before using path A:

| Revision | Downgrade removes |
|---|---|
| 0060_retention | Retention policy, **legal holds**, deletion requests, tombstones, purge file list, `closed_at` |

**The 0060 downgrade refuses to run while any legal hold or unexecuted deletion request exists,** because the hold would vanish. Use path B, or fix forward instead.

**B. Restore, when the schema change cannot be undone safely, or data is damaged.**
- Restore the pre-upgrade backup into a fresh stack (`backup-restore.md`, "Restore by hand"), then start the previous release.
- **Everything written after that backup is lost.** Record what, and tell the affected leads.

**C. Fix forward.** If the defect is small and the data is sound, prefer a patch release over either path.

## 5. Incident response

(design/docs/13-engineering-hardening.md)

1. **Stop:** emergency stop (section 2). If the API may be compromised, also `$C stop web api`.
2. **Preserve:** do not delete anything.
   - Take a backup.
   - Copy `docker compose logs` to an offline location.
   - Note the time and the alert that fired.
   - The audit chain is evidence; check it with `monitor check` (`integrity_failure`) or the drill fingerprint.
3. **Isolate:** keep the server off the network if exposure is suspected. Revoke sessions by restarting the API with a rotated database password (section 7).
4. **Assess:**
   - Which tenants and engagements were affected? Use the audit events by `correlation_id` and the logs.
   - What data could have left, and by what route?
5. **Notify** as the client contracts require. The owner decides and sends.
6. **Rotate** every secret that could be affected (section 7).
7. **Restore** from a backup taken before the incident if data was altered. The drill fingerprint shows the difference.
8. **Review:** write down the cause and the fix, and add a regression test.

## 6. Evidence imports failing

- Imports report `503 parser unavailable` or `retryable`. The artifact stays quarantined and can be retried.
- Check:
  - `$C logs parser` should show `parse.job` lines;
  - the parser is healthy;
  - the spool volume is mounted on both the API and the parser;
  - spool entries are mode `2770` with group `spool`. This was a real defect, fixed 2026-12-04.
- After three transient failures the artifact is rejected (`retry_limit`); upload it again.

## 7. Secret rotation

- **Database logins.** `ALTER ROLE ... PASSWORD` as owner, update the mounted secret file, then restart the API. All sessions stay valid, because they live in the database.
- **OIDC client secret.** Rotate at the identity provider, update the file, restart the API.
- **Backup keys.** Follow `backup-restore.md`: add the new recipient, take a backup, verify a restore, then remove the old one. **Signing key:** generate a new one, distribute the public half with the offline identity, and keep the old public key until older backups expire.
- **After rotating,** run `python -m apps.api.config` (production check) and `monitor check`.

## 8. Retention and deletion

See `retention.md`. Run the purge daily outside the backup window. It locks every tenant's engagement tables for seconds.

## 9. Access changes

- Add or change members with `python -m apps.api.admin provision spec.json`. It reports role changes. Keep the spec file and the output as the record, because operator grants are not in the user audit log.
- Removing a person: remove their membership, then end their sessions by restarting the API after rotating the auth database password, or wait for session expiry.
