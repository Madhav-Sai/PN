# Handover to the Claude session on DEVIL (the home server)

This is for a Claude session running **on DEVIL**, the owner's Windows home server, with this repository open. The cloud session that built PN Sentinel had no access to DEVIL; everything below needs the real machine.

Read first: `AGENTS.md`, `CLAUDE.md`, `planning/PROGRESS.md` (latest entries at the end), `docs/deploy/HOME-SERVER.md`, `docs/release/BENCHMARK.md` and `docs/release/Q-GATE.md`.

## Rules that still apply

- Ask the owner before each step that changes the machine. The owner is not technical: give exact clicks and plain words.
- **Private access only:** Tailscale `serve`, never `funnel`, and no open ports to the internet. The custom domain `ai.pentestnotes.tech` comes last, and only when the owner asks.
- **Never print passwords** or the OIDC secret. The scripts write them to files under `local-data/`; tell the owner the file path.
- **Synthetic data only.** No client data until the owner's security review and go decision (H-15, Q-12).
- **Do not mark tasks Done yourself.** Record measurements and set "Verified, awaiting review". An independent reviewer confirms them. `planning/check_order.py` refuses out-of-order Done states.
- **After each task,** update `planning/PROGRESS.md` and `planning/BACKLOG.csv`, run `python3 planning/generate_todo.py`, then `scripts/check.sh`, and commit to `claude/magical-tesla-wk928m`.

## Tasks, in order

### 1. M7-04 / M7-05: install (about 1–2 hours with the owner)

Follow `docs/deploy/HOME-SERVER.md` Parts 1–3 exactly:

1. **Prerequisites, done by the owner by clicking:** WSL Ubuntu, Docker Desktop with WSL integration, Tailscale with HTTPS certificates turned on.
2. **Clone the repository inside WSL** into `~/pn-sentinel`, not on `C:` or `D:`.
3. **Deploy:** run `PN_DOMAIN=<devil>.<tailnet>.ts.net scripts/deploy-home.sh up`.
4. **Check:** run `scripts/deploy-home.sh check`. It must print `PASS: production configuration`.
5. **Publish privately:** in PowerShell, run `tailscale serve --bg --https=443 http://127.0.0.1:8080`.
6. **Smoke test:** the home smoke test from the guide must pass.
7. **Owner sign-in:** the owner signs in from another Tailscale device.

Record in PROGRESS:
- the hardware (CPU, RAM, disk and free space);
- the Windows build and the Docker Desktop version;
- each step and its outcome.

### 2. Part 4: backups and monitoring

Follow `docs/operations/backup-restore.md` and `docs/operations/monitoring.md`.

1. **Backup key:** the owner creates the age identity off the server and keeps it offline. Put only the public key on DEVIL.
2. **Signing key:** create the Ed25519 signing key on DEVIL.
3. **Schedule:** set up the backup and the monitor in Windows Task Scheduler.
4. **Backup destination:** it must not be DEVIL's own disk. Ask the owner for an external drive or a NAS.

### 3. P-14: scale benchmark on this hardware

Run it on a **separate staging copy**, never the live stack.

1. Start the copy: `PN_STAGING_PROJECT=pn-sentinel-bench scripts/staging-local.sh up`. It uses ports 8443 and 3000 on loopback, which do not clash with the home stack's 8080. Its output contains throwaway demo passwords; do not paste them anywhere.
2. Generate the fixtures: `python3 scripts/make-benchmark-fixture.py --assets N`, for N = 250, 1200 and 5000.
3. For each size, starting from a fresh database (`down -v`, then `up`), run `scripts/benchmark.py`, as in `docs/release/BENCHMARK.md`.
   - Run `ANALYZE` after each import, before measuring the dashboard reads, and record that it ran.
   - Sample memory with `docker stats` while it runs.
   - Measure the evidence store with `du`.
4. Record the results in `docs/release/BENCHMARK.md`, under a "DEVIL" heading, next to the development-container numbers.
5. Tear down: `PN_STAGING_PROJECT=pn-sentinel-bench scripts/staging-local.sh down`, then `docker compose -p pn-sentinel-bench ... down -v`.

### 4. Q-10: restore and rollback rehearsal on this hardware

Follow the "Restore drill" in `docs/operations/backup-restore.md`:
1. take a fingerprint of the live home stack;
2. take a backup;
3. run `apps.ops.drill restore`, with the offline identity and the signing public key;
4. then run `drill crash`.

Record the total time, including the time the owner needs to fetch the offline key, against the 4-hour RTO.

### 5. Then hand back

Summarise for the owner in plain words: what works, the measured numbers, and what still needs them. What still needs them:
- **H-10, M4-03/04/16, Q-05:** the model on the Acer Predator. This is a separate session on that laptop; see `docs/release/EVALUATION.md`.
- **P-12, P-13, Q-11:** consented, de-identified client data.
- **M6-14:** SysReptor approval.
- **H-15, Q-12:** the owner's security review and a signed go / no-go.
