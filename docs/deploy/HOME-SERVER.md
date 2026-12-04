# Installing PN Sentinel on the home server (Windows, "DEVIL")

The app runs in Docker on the home server and is reachable **only from your own devices**, through a private VPN (Tailscale). It is never reachable from the open internet, because the security review has not been done yet.

**Address for now:** the server's own Tailscale name, for example `https://devil.tail1234.ts.net`. Find yours in the Tailscale app, or run `tailscale status` and add your tailnet's `.ts.net` suffix; MagicDNS must be on, which is the default. The custom domain `ai.pentestnotes.tech` comes later (see the end of this guide).

You need:
- about 1–2 hours;
- an administrator account on the server;
- access to the DNS settings for `pentestnotes.tech`;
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
   - In PowerShell, run `tailscale ip -4` and note the address; it starts with `100.`.
4. **Note the server's Tailscale name.** In the Tailscale admin page (Machines), DEVIL shows a name like `devil.tail1234.ts.net`. Write it down; it is the app's address for now. No DNS change is needed yet.
5. **Keep the server awake.** In Windows **Settings → System → Power**, set Sleep to **Never** when plugged in.

## Part 2: what the Claude session on the server does

Open the Claude app on DEVIL, start a **Claude Code** session in `C:\pn-sentinel`, and paste the message in the box below. It asks your permission before each step.

> Set up PN Sentinel on this Windows machine by following `docs/deploy/HOME-SERVER.md`, Part 2 and onward, in the repository github.com/Madhav-Sai/PN, branch `claude/magical-tesla-wk928m`.
> Work inside the WSL Ubuntu shell (`wsl -d Ubuntu`), not on `C:`. Clone the repository to `~/pn-sentinel` in the Linux home directory: secrets need Linux file permissions, which `C:` does not have. Use GitHub's own sign-in for the private repository (`gh auth login`); never write a token into a file.
> Run `PN_DOMAIN=<this machine's Tailscale name, e.g. devil.tail1234.ts.net> scripts/deploy-home.sh up`, keeping the default `PN_BIND=127.0.0.1`. Then publish it to my Tailscale network only, with `tailscale serve --bg --tcp 443 tcp://127.0.0.1:443` in PowerShell. Never use Funnel, and never open a port in the Windows firewall or on the router.
> Show me where the passwords file is instead of printing the passwords into the chat. Copy `local-data/home/pn-sentinel-root.crt` to `C:\pn-sentinel` so I can install it on my devices.
> Then set up the daily backup and monitor tasks from Parts 3 and 4.
> Stop and ask me if anything differs from the guide.

What it runs, for reference:

```
sudo apt-get update && sudo apt-get install -y git openssl python3 gh
gh auth login
git clone https://github.com/Madhav-Sai/PN.git ~/pn-sentinel
cd ~/pn-sentinel && git checkout claude/magical-tesla-wk928m
docker info                         # Docker Desktop must answer from inside Ubuntu
PN_DOMAIN=devil.tail1234.ts.net scripts/deploy-home.sh up   # your Tailscale name
PN_DOMAIN=devil.tail1234.ts.net scripts/deploy-home.sh check        # "PASS: production configuration" and database ok
```

Then, in PowerShell on Windows:

```
tailscale serve --bg --tcp 443 tcp://127.0.0.1:443
```

That forwards port 443 **on your Tailscale address only** to the app. It is not Funnel: nothing becomes public.

## Part 3: on each of your devices (once)

1. **Trust the certificate.** Copy `pn-sentinel-root.crt` (in `C:\pn-sentinel`) to the device and install it as a trusted root:
   - **Windows:** double-click it → Install Certificate → Local Machine → "Trusted Root Certification Authorities".
   - **Mac:** open it in Keychain Access → System → set to Always Trust.
   - **iPhone:** AirDrop it → Settings → Profile Downloaded → Install, then Settings → General → About → Certificate Trust Settings → turn it on.
   - **Android:** Settings → Security → Install a certificate → CA certificate.
2. Connect Tailscale, then open **https://<your Tailscale name>** and sign in with one of the three accounts:
   - **Owner:** organization settings, retention, legal holds, approving deletions.
   - **Lead:** runs engagements.
   - **Reviewer:** reviews findings and releases reports.

   The passwords are in `~/pn-sentinel/local-data/home/` on the server. Put them in a password manager.

## Part 4: backups and monitoring (the Claude session sets these up)

- **Backups must go to a second place, not this server:** an external USB drive, a NAS, or another machine. Make an age key **on another device** (`age-keygen -o pn-backup-identity.txt`) and keep it offline. Put only its public `age1…` line on the server, along with an Ed25519 signing key, as described in `docs/operations/backup-restore.md`.
- **Windows Task Scheduler:**
  - daily: `wsl -d Ubuntu -- bash -lc "cd ~/pn-sentinel && PN_COMPOSE='-p pn-sentinel-home -f compose.yaml -f infra/home/compose.yaml' python3 -m apps.ops.backup create --to /mnt/<drive>/pn-backups --recipients ~/backup-recipients.txt --signing-key ~/backup-signing.pem"`
  - every 15 minutes: the monitor check from `docs/operations/monitoring.md`.

## Day to day

- **Stop:** `scripts/deploy-home.sh down`. Data is kept.
- **Start or upgrade:** `git pull`, take a backup, then `PN_DOMAIN=<the same name as before> scripts/deploy-home.sh up`. See `docs/operations/runbooks.md` section 3.
- **If DEVIL restarts,** Docker Desktop and the containers start again on their own (`restart: unless-stopped`), and Tailscale serve persists (`--bg`).

## Later (not needed now)

- **Moving to `ai.pentestnotes.tech`:**
  1. Add a DNS **A record** `ai` pointing to DEVIL's `100.x` Tailscale address.
  2. Re-run `PN_DOMAIN=ai.pentestnotes.tech scripts/deploy-home.sh up`.
  3. Re-install the new root certificate if it changed.
  - **Do this before real client work.** The sign-in issuer is part of each account's identity, so the change gives everyone new accounts; work recorded under the old accounts keeps the old names.

- **A public certificate instead of installing the root on each device:** possible once we know your DNS provider, using a DNS challenge.
- **The AI model on the Acer Predator:** install Ollama there, join it to Tailscale, and set `OLLAMA_BASE_URL` to its Tailscale name. Without it the app runs in rule-only mode.
- **Public internet access:** only after the independent security review, and as a separate decision.
