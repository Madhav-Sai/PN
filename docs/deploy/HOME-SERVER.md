# Installing PN Sentinel on the home server (Windows, "DEVIL")

The app runs in Docker on the home server and is reachable **only from your own devices**, through a private VPN (Tailscale). It is never reachable from the open internet, because the security review has not been done yet.

- **Address for now:** the server's own Tailscale name, for example `https://devil.tail1234.ts.net`.
- **Certificate:** Tailscale provides a valid HTTPS certificate for that name, so your phones and laptops need **no certificate installed**.
- **Custom domain:** `ai.pentestnotes.tech` comes later (see the end of this guide).

You need:
- about 1–2 hours;
- an administrator account on the server;
- a phone or laptop to sign in from.

## Part 1: what you do yourself (clicks)

1. **Turn on WSL.** Open **PowerShell as Administrator** and run:
   ```
   wsl --install -d Ubuntu
   ```
   Restart when asked. After the restart an Ubuntu window opens; choose a username and password and keep them.
2. **Install Docker Desktop** from docker.com (free for personal and small-business use).
   - During setup, keep **"Use WSL 2"** selected.
   - Then open Docker Desktop → **Settings → Resources → WSL integration**, switch **Ubuntu** on, and click Apply & restart.
   - Under **Settings → General**, tick **"Start Docker Desktop when you sign in"**.
3. **Install Tailscale** for Windows from tailscale.com and sign in.
   - Install Tailscale on your phone and laptop too, with the same account.
4. **Turn on Tailscale certificates.** In the Tailscale admin page (login.tailscale.com), open **DNS**.
   - Make sure **MagicDNS** is on.
   - Click **Enable HTTPS** under "HTTPS Certificates".
   - Then open **Machines** and note DEVIL's full name, like `devil.tail1234.ts.net`. That is the app's address.
5. **Keep the server awake.** In Windows **Settings → System → Power**, set Sleep to **Never** when plugged in.

## Part 2: what the Claude session on the server does

After the install, the same session continues with `planning/DEVIL-HANDOVER.md`: backups, the benchmark and the restore rehearsal on this hardware.


On DEVIL, open VS Code (or PowerShell) in `D:\pn-sentinel`, open Claude, and paste the message in the box below. It asks your permission before each step.

> Please install PN Sentinel on this Windows machine. Follow docs/deploy/HOME-SERVER.md (Part 2 onward) from the GitHub repository Madhav-Sai/PN, branch claude/magical-tesla-wk928m. Read the guide before doing anything, and ask me before each step.
> 1. Check that WSL Ubuntu, Docker Desktop and Tailscale are installed and that Tailscale HTTPS certificates are enabled. If something is missing, tell me exactly what to click.
> 2. Inside WSL Ubuntu, clone the repository into ~/pn-sentinel (not on C: or D:), using "gh auth login" for GitHub access.
> 3. Find this machine's Tailscale name (like devil.tailXXXX.ts.net) and run `PN_DOMAIN=<that name> scripts/deploy-home.sh up`, then `PN_DOMAIN=<that name> scripts/deploy-home.sh check`.
> 4. In PowerShell, run `tailscale serve --bg --https=443 http://127.0.0.1:8080`.
>
> Rules:
> - Never use Tailscale Funnel, and never open firewall or router ports.
> - Never open or display the password files; tell me their path and I will open them myself.
> - If anything differs from the guide, stop and ask me.

What it runs, for reference:

```
sudo apt-get update && sudo apt-get install -y git openssl python3 gh
gh auth login
git clone https://github.com/Madhav-Sai/PN.git ~/pn-sentinel
cd ~/pn-sentinel && git checkout claude/magical-tesla-wk928m
docker info                                            # Docker Desktop must answer here
PN_DOMAIN=devil.tail1234.ts.net scripts/deploy-home.sh up      # your Tailscale name
PN_DOMAIN=devil.tail1234.ts.net scripts/deploy-home.sh check   # PASS: production configuration
```

Then, in PowerShell on Windows:

```
tailscale serve --bg --https=443 http://127.0.0.1:8080
```

That publishes the app **on your Tailscale network only**, with Tailscale's certificate. It is not Funnel: nothing becomes public. The app itself listens only on DEVIL's own `127.0.0.1:8080`.

## Part 3: signing in

1. On your phone or laptop, connect Tailscale and open **https://\<DEVIL's Tailscale name\>**.
2. Sign in with one of the three accounts the script created:
   - `owner@<name>`: organization settings, retention, legal holds, approving deletions.
   - `lead@<name>`: runs engagements.
   - `reviewer@<name>`: reviews findings and releases reports.
3. **Passwords:** on DEVIL, open the Ubuntu window and run `cat ~/pn-sentinel/local-data/home/lead-password` (and the same for `owner` and `reviewer`). Copy each into a password manager. Do this yourself, not through Claude: the files are never printed by the scripts, so they never reach an AI service.

## Part 4: backups and monitoring (the Claude session sets these up)

- **Backups must go to a second place, not this server:** an external USB drive, a NAS, or another machine.
  - Make an age key **on another device** (`age-keygen -o pn-backup-identity.txt`) and keep it offline.
  - Put only its public `age1…` line on the server, along with an Ed25519 signing key, as described in `docs/operations/backup-restore.md`.
- **Windows Task Scheduler:**
  - daily: `wsl -d Ubuntu -- bash -lc "cd ~/pn-sentinel && PN_COMPOSE='-p pn-sentinel-home -f compose.yaml -f infra/home/compose.yaml' python3 -m apps.ops.backup create --to /mnt/<drive>/pn-backups --recipients ~/backup-recipients.txt --signing-key ~/backup-signing.pem"`
  - every 15 minutes: the monitor check from `docs/operations/monitoring.md`.

## Day to day

- **Stop:** `PN_DOMAIN=<name> scripts/deploy-home.sh down`. Data is kept.
- **Start or upgrade:** `git pull`, take a backup, then `PN_DOMAIN=<the same name> scripts/deploy-home.sh up`. See `docs/operations/runbooks.md` section 3.
- **If DEVIL restarts,** Docker Desktop and the containers start again on their own (`restart: unless-stopped`), and Tailscale serve persists (`--bg`).

## Later (not needed now)

- **Moving to `ai.pentestnotes.tech`:**
  - Tailscale certificates cover only `*.ts.net` names, so the custom domain needs a public certificate from a DNS challenge, which needs your DNS provider.
  - The name would point to DEVIL's `100.x` Tailscale address. That address is private: publishing it in DNS reveals nothing reachable.
  - **Do this before real client work.** The sign-in address is part of each account's identity, so changing it gives everyone new accounts.
- **The AI model on the Acer Predator:** install Ollama there, join it to Tailscale, and set `OLLAMA_BASE_URL` to its Tailscale name. Without it the app runs in rule-only mode.
- **Public internet access:** only after the independent security review, and as a separate decision.
