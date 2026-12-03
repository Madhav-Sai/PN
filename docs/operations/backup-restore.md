# Backup and restore (M7-06, M7-07)

Targets for the pilot, from the design: **RPO 24 hours, RTO 4 hours**. These are targets until a restore drill (M7-07) measures them.

## What a backup contains

`python3 -m apps.ops.backup create --to DIR --recipients FILE` writes one directory per run, `DIR/<UTC time>-<random>/`:

| File | Content |
|---|---|
| `database.dump.age` | `pg_dump --format=custom` of `pn_sentinel`: every table, row-security policy, trigger and function, the audit chain and the Alembic version |
| `artifacts.tar.age` | The API's evidence store (`ARTIFACT_ROOT`): every quarantined, accepted and rejected original, by content hash |
| `manifest.json` | Format, ID, time, schema version, git commit, recipient public keys, and size and SHA-256 of each encrypted file and of its plaintext |

Both streams are encrypted with [age](https://age-encryption.org) to the listed recipients as they are read, so no plaintext copy is written anywhere. A run writes to `.partial-<id>` and synchronizes both encrypted files, the manifest and their directory before renaming it. It then synchronizes the destination directory. If this last step fails, the new directory may be visible. The command exits non-zero and retains previous backups.

**Consistency.** The database is dumped first, then the evidence store. Evidence originals are immutable and named by hash, so every object the dump refers to is already in the store; objects uploaded in between are harmless extras. Do not run retention deletion (M7-09) at the same time as a backup.

**Not included, on purpose:**
- Database role passwords, the OIDC client secret and other mounted secrets. They are re-issued on restore, which keeps keys apart from backups.
- The login roles themselves. `infra/postgres/bootstrap-roles.sql` recreates the group roles.
- Model weights and container images. They are pinned by digest in `docs/release/DEPENDENCIES.md`.

## Keys

- Create the backup key **off the server**: `age-keygen -o pn-backup-identity.txt`. Keep that file offline, for example on an encrypted USB drive in a safe, with a second copy held by a second person.
- Put only the public key (`age1…`, printed by `age-keygen -y`) in the recipients file on the server. List two recipients if two people should each be able to restore.
- The tool refuses a recipients file that contains a private key. Because the server never holds the private key, a stolen server or backup disk cannot decrypt a backup.
- To rotate, add the new public key, take a backup, verify it restores with the new identity, then remove the old key. Old backups stay readable only with the old identity until they expire.

## Where backups go

Use a destination that is **off the server's own disk**, such as a NAS share or an external drive. The filesystem must support atomic directory renames and file and directory synchronization. For a directory copied to remote storage by a separate sync process, confirm the transfer independently. The destination directory is created with mode 0700. `verify` needs no key and requires both encrypted files, each listed once with valid size and hash metadata. It compares both encrypted files with the manifest. The restore drill checks the plaintext hashes after decryption.

## Schedule and retention

Run daily (RPO 24 h). Example host crontab, from the checkout:

```
17 2 * * *  cd /srv/pn-sentinel && PN_COMPOSE="-f compose.yaml -f /srv/pn-sentinel/compose.prod.yaml" python3 -m apps.ops.backup create --to /mnt/pn-backups --recipients /etc/pn-sentinel/backup-recipients.txt >>/var/log/pn-backup.log 2>&1
```

- Each successful `create` then prunes. Backups older than `--keep-days` (default 30) are deleted, but the newest `--keep-min` (default 7) are always kept. `prune` touches only directories with this tool's names. It also removes failed `.partial-*` runs older than a day.
- Retention of backups is part of the deletion policy. When an engagement's data must be deleted (M7-09), it remains in backups until they expire, so the retention period must fit within the contract's deletion deadline.
- Check `pn-backup.log` for immediate failures and use the [local monitor](observability.md) to alert on missing, invalid or stale published backups.

## Restore by hand

1. Start an **isolated** stack with its own Compose project and no client network access.
2. Run `bootstrap-roles.sql` and create fresh login roles with new passwords.
3. `verify` the backup.
4. Decrypt on the restore host with the offline identity:
   - `age -d -i identity.txt database.dump.age | pg_restore --dbname=pn_sentinel --exit-on-error`
   - `age -d -i identity.txt artifacts.tar.age | tar -x -C <ARTIFACT_ROOT>`
5. Check the following:
   - the plaintext SHA-256 values against the manifest;
   - every artifact's stored hash against its object;
   - the audit chain;
   - the global and engagement stop flags.

   Then start the API.

## Restore drill (M7-07)

Run a drill after every schema change and at least monthly. Reserve the Compose project name `pn-sentinel-drill` for the throwaway restore database. Restore and crash use the repository's `compose.yaml` with that fixed project name. `PN_COMPOSE` selects the source for the fingerprint and backup. Restore and crash refuse Compose file overrides.

```
export PN_COMPOSE="..."            # the live stack, as for backups
python3 -m apps.ops.drill fingerprint > before.json
python3 -m apps.ops.backup create --to /mnt/pn-backups --recipients recipients.txt
python3 -m apps.ops.drill restore --backup /mnt/pn-backups/<id> --identity /media/key/pn-backup-identity.txt --before before.json --keep
python3 -m apps.ops.drill crash     # needs the drill stack left up by --keep
docker compose -p pn-sentinel-drill -f compose.yaml down -v
```

- **Fingerprint.** It records row counts and order-independent digests for tables in `sentinel` and `sentinel_graph`, and the revision from `public.alembic_version`. It also records the global and engagement stop flags, recomputed audit chains, and each artifact's key, SHA-256 and size. Take a fresh fingerprint while no one is working, immediately before the backup. Older fingerprints without checkpoint and schema revision data must be regenerated.
- **Restore.** Verifies the backup, recreates the roles, then restores the dump. The evidence store is extracted into a private temporary directory, which is deleted afterwards. The drill then checks:
  - both plaintext streams against the manifest;
  - every artifact object against its recorded SHA-256 and size;
  - the restored fingerprint against `before.json`.

  It reports the elapsed time against the 4-hour RTO. Any difference makes it exit non-zero. **Stop the release and keep the previous backup.**
- **Crash.** Commits numbered writes and waits for acknowledgements from the first tenth before killing the disposable database container with SIGKILL. If the writer exits early or the acknowledgements time out, the command exits non-zero and reports the drill as inconclusive. After restart it checks that:
  - every commit acknowledged before the kill survived;
  - the survivors form a gap-free prefix;
  - the fingerprint, stop flags and audit chains are unchanged.

  Evidence objects are fsync'd and then renamed into place, so a crash never leaves a partial object under its final name. A container kill is not a power cut, because the host's page cache survives. Pull the plug on the real hardware once it is chosen (M7-04).

Record each drill's JSON output in `planning/PROGRESS.md`.
