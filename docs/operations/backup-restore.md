# Backup and restore (M7-06, M7-07)

Targets for the pilot, from the design: **RPO 24 hours, RTO 4 hours**.

**Measured (H-12, 2026-12-04, development container, 512 assets, 2,283 observations, 3,692 checks, 16 MB database):**

| Step | Time | Result |
|---|---|---|
| Signed, encrypted backup | 1.0 s (2.2 MB) | verified |
| Restore into a fresh stack, with every check | 5.4 s | 55 tables, 20 artifacts and the audit chain identical |
| Crash (SIGKILL mid-commit) | n/a | 300 commits acknowledged, 319 present, none lost |
| Schema rollback 0063 → 0059, then back to head | 3.4 s down, 3.2 s up | no table lost rows, artifacts identical, smoke PASS |

- **RPO.** It equals the backup interval. With daily backups, up to 24 hours of work can be lost. A backup takes about a second, so an hourly schedule is affordable on the real server; set the cron line accordingly.
- **RTO.** Machine time is seconds at this size. The real bound is a person getting the offline key and following the steps, so practise once on the real server and record the total.

## What a backup contains

`python3 -m apps.ops.backup create --to DIR --recipients FILE --signing-key KEY.pem` writes one directory per run, `DIR/<UTC time>-<random>/`:

| File | Content |
|---|---|
| `database.dump.age` | `pg_dump --format=custom` of `pn_sentinel`: every table, row-security policy, trigger and function, the audit chain and the Alembic version |
| `artifacts.tar.age` | The API's evidence store (`ARTIFACT_ROOT`): every quarantined, accepted and rejected original, by content hash |
| `manifest.json` | Format, ID, time, schema version, git commit, recipient public keys, and size and SHA-256 of each encrypted file and of its plaintext |
| `manifest.sig` | Ed25519 signature over `manifest.json`, made with the server's backup signing key |

Both streams are encrypted with [age](https://age-encryption.org) to the listed recipients as they are read, so no plaintext copy is written anywhere. A run writes to `.partial-<id>` and renames it only when everything succeeded. A failed run leaves no backup behind and exits non-zero.

**Consistency.** The database is dumped first, then the evidence store. Evidence originals are immutable and named by hash, so every object the dump refers to is already in the store; objects uploaded in between are harmless extras. An object *deleted* in between would leave a restored record with no object, so the retention job (M7-09) must not run during a backup; M7-09 must enforce this, for example with a shared lock both jobs take. `PN_BACKUP_DB_USER` names the database owner login used for the dump (default `pn_dev`).

**Not included, on purpose:**
- Database role passwords, the OIDC client secret and other mounted secrets. They are re-issued on restore, which keeps keys apart from backups.
- The login roles themselves. `infra/postgres/bootstrap-roles.sql` recreates the group roles.
- Model weights and container images. They are pinned by digest in `docs/release/DEPENDENCIES.md`.

## Keys

- Create the backup key **off the server**: `age-keygen -o pn-backup-identity.txt`. Keep that file offline, for example on an encrypted USB drive in a safe, with a second copy held by a second person.
- Put only the public key (`age1…`, printed by `age-keygen -y`) in the recipients file on the server. List two recipients if two people should each be able to restore.
- The tool refuses a recipients file that contains a private key. Because the server never holds the private key, a stolen server or backup disk cannot decrypt a backup.
- To rotate, add the new public key, take a backup, verify it restores with the new identity, then remove the old key. Old backups stay readable only with the old identity until they expire.

**Signing key (forgery protection).** age needs only public keys, so anyone who can write to the backup storage could build a backup that matches its own manifest. The manifest is therefore signed with an Ed25519 key that lives on the server only, never on backup storage:

```
openssl genpkey -algorithm ed25519 -out /etc/pn-sentinel/backup-signing.pem   # mode 0600, owner root
openssl pkey -in /etc/pn-sentinel/backup-signing.pem -pubout -out backup-signing.pub
```

Keep `backup-signing.pub` with the offline age identity. `verify --signer backup-signing.pub` checks the signature, and the restore drill requires it. `verify` without `--signer` only detects corruption and says so. The signature proves a backup came from the server, but cannot help if the server itself is compromised.

## Where backups go

Use a destination that is **not on the server's own disk**: a NAS share, an external drive, or synced object storage. The directory is created with mode 0700, and the tool warns if an existing destination is open to other users. `verify --signer` needs only public keys, so it can run on the backup host.

## Schedule and retention

Run daily (RPO 24 h). Example host crontab, from the checkout:

```
17 2 * * *  cd /srv/pn-sentinel && PN_COMPOSE="-f compose.yaml -f /srv/pn-sentinel/compose.prod.yaml" python3 -m apps.ops.backup create --to /mnt/pn-backups --recipients /etc/pn-sentinel/backup-recipients.txt --signing-key /etc/pn-sentinel/backup-signing.pem >>/var/log/pn-backup.log 2>&1
```

- Each successful `create` then prunes. Backups older than `--keep-days` (default 30) are deleted, but the newest `--keep-min` (default 7) are always kept. `prune` touches only directories with this tool's names. It also removes failed `.partial-*` runs older than a day.
- Retention of backups is part of the deletion policy. When an engagement's data must be deleted (M7-09), it remains in backups until they expire, so the retention period must fit within the contract's deletion deadline.
- Until M7-08 adds alerts, check `pn-backup.log` for `FAIL` and confirm a new directory appears each day.

## Restore by hand

1. Start an **isolated** stack with its own Compose project and no client network access.
2. Run `bootstrap-roles.sql` and create fresh login roles with new passwords.
3. `verify --signer backup-signing.pub` the backup.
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

Run a drill after every schema change and at least monthly. It uses a throwaway Compose project, `pn-sentinel-drill`, and never touches the live stack.

```
export PN_COMPOSE="..."            # the live stack, as for backups
python3 -m apps.ops.drill fingerprint > before.json
python3 -m apps.ops.backup create --to /mnt/pn-backups --recipients recipients.txt --signing-key backup-signing.pem
python3 -m apps.ops.drill restore --backup /mnt/pn-backups/<id> --identity /media/key/pn-backup-identity.txt --signer /media/key/backup-signing.pub --before before.json --keep
python3 -m apps.ops.drill crash     # needs the drill stack left up by --keep
docker compose -p pn-sentinel-drill -f compose.yaml down -v
```

- **Fingerprint.** For every table in the `sentinel` schema it records the row count and an order-independent digest of all rows. It also records the global stop flag, every engagement's stop flag, every organization's audit chain recomputed from scratch, and each artifact's object key, SHA-256 and size. Take the fingerprint while no one is working, immediately before the backup, so that the two match.
- **Restore.** Verifies the backup's signature, recreates the roles, then streams `age -d` straight into `pg_restore` and `tar`, hashing on the way, so no decrypted dump or archive is written to disk. The restored evidence store sits in a private 0700 temporary directory, deleted afterwards. The drill then checks:
  - both plaintext streams against the manifest;
  - every artifact object against its recorded SHA-256 and size;
  - the restored fingerprint against `before.json`.

  It reports the elapsed time against the 4-hour RTO. Any difference makes it exit non-zero. **Stop the release and keep the previous backup.**
- **Crash.** Commits numbered writes, then kills the database container with SIGKILL partway through and restarts it. It checks that:
  - every commit acknowledged before the kill survived;
  - the survivors form a gap-free prefix;
  - the fingerprint, stop flags and audit chains are unchanged.

  Evidence objects are fsync'd and then renamed into place, so a crash never leaves a partial object under its final name. A container kill is not a power cut, because the host's page cache survives. Pull the plug on the real hardware once it is chosen (M7-04).

Record each drill's JSON output in `planning/PROGRESS.md`.
