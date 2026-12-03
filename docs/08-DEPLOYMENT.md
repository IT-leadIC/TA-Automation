# 08 · Installing and running LeadIC Recruit on the internal server

For: the IT administrator who installs and looks after the server. Allow half a day for the first installation.

LeadIC Recruit runs on a **dedicated Linux server with Docker** (Ubuntu Server 24.04 LTS recommended; ADR-025). Staff reach it in the browser at an internal name such as `https://recruit.leadic.local`, only from the office network or the company VPN.

## 1. What you need

| Item | Recommended | Minimum |
|---|---|---|
| Server | 8 vCPU, 32 GB RAM | 4 vCPU, 16 GB RAM |
| System + data disk | 500 GB SSD/NVMe | 250 GB |
| Backup storage | a separate disk or NAS share mounted on the server | — |
| Network | a fixed LAN address and an internal DNS name pointing to it | — |
| Email | the GoDaddy mailbox used for system email (password resets, invitations, notifications) | — |
| People | **IT** and the **Super admin**, who each hold a sealed copy of the secrets (§4) | — |

### 1a. LeadIC's server (2026-12-01)

Intel Core i5, 16 GB RAM, 1 TB disk: enough for LeadIC's team and several hundred thousand candidates. 16 GB is the minimum, so use these lighter settings in `.env`, and add RAM if the Company dashboard or `free -h` shows memory pressure:

| Setting | Value |
|---|---|
| `BASE_URL` | `https://ta.leadic.portal` |
| `SITE_ADDRESS` | `ta.leadic.portal` |
| `API_WORKERS` | `2` |
| `WORKER_CONCURRENCY` | `2` |

- **DNS:** `ta.leadic.portal` is an internal name. Add an A record on the office DNS server (or the router) pointing to the server's fixed LAN address, so every office PC and the VPN resolve it. Browsers treat the name in lower case.
- **Certificate:** use Caddy's internal certificate authority (`TLS_DIRECTIVE=internal`) and install its root certificate on office PCs (§5). A public certificate is not possible for a `.portal` name.
- **Backups:** put them on a **second physical disk** (for example another 1 TB disk mounted at `/mnt/backup`), not on the system disk: a backup on the same disk is lost with it. Until the second disk is fitted, backups can go to `/var/backups/leadic-recruit/restic` on the system disk, but treat that as temporary and add an off-site copy (NAS or external disk, `RESTIC_COPY_REPOSITORY`).
- **Disk layout:** with LVM, give the root volume at least 200 GB; Docker stores the database and documents under `/var/lib/docker`.

## 2. Install the operating system

1. Install **Ubuntu Server 24.04 LTS**. Choose "Use an entire disk" with **LVM and encryption (LUKS)**; record the encryption passphrase in the sealed secrets (§4). Enable OpenSSH.
2. If the server is a virtual machine on another host, set it to start automatically with the host. Host snapshots are **not** backups; backups are made on the server (§7).
3. Firewall: allow ports 443 and 80 from the office LAN (and VPN range) only, and SSH from the IT network. No port forwarding from the internet.

If Docker is already installed on the server, skip the Docker lines in §3.

## 3. Prepare Ubuntu

Signed in to the server over SSH:

```bash
sudo timedatectl set-timezone Asia/Kolkata
sudo apt update && sudo apt -y full-upgrade && sudo apt -y install ca-certificates curl git openssl unattended-upgrades
# Docker Engine from Docker's official repository (free for this use; Docker Desktop is not used on servers)
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list
sudo apt update && sudo apt -y install docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo ufw allow OpenSSH && sudo ufw allow 443/tcp && sudo ufw allow 80/tcp && sudo ufw enable
```

Mount the backup disk or NAS share permanently (for example at `/mnt/backup`) through `/etc/fstab`. If Docker was installed by IT already, check `docker compose version` works.

## 4. Get the software and create the secrets

```bash
sudo git clone https://github.com/IT-leadIC/TA-Automation.git /opt/leadic-recruit
cd /opt/leadic-recruit
sudo deploy/generate-env.sh          # creates .env with new passwords and keys (never overwrites)
sudo nano .env                        # set the values below
```

| Setting in `.env` | Value |
|---|---|
| `BASE_URL` | `https://recruit.leadic.local` (the address staff will use) |
| `SITE_ADDRESS` | `recruit.leadic.local` |
| `LAN_BIND_IP` | the server's LAN address, so the site listens only there |
| `SMTP_USERNAME`, `SMTP_PASSWORD`, `MAIL_FROM` | the GoDaddy system mailbox (use an app password if GoDaddy offers one) |
| `IMAP_HOST` | `imap.secureserver.net` if replies to the company mailbox should be collected |
| `AI_PROVIDER`, `GEMINI_API_KEY` | LeadIC chose Google Gemini (ADR-027): `AI_PROVIDER=gemini` with the key LeadIC generates. Leave `GEMINI_CANDIDATE_DATA` unset (false) until LeadIC approves Google's terms for candidate data; until then resume reading, match explanations and message drafts use the built-in rules. Use `mock` if no key is available |
| `ANTHROPIC_API_KEY` | only if LeadIC later switches to `AI_PROVIDER=anthropic`, after a LeadIC owner accepts Anthropic's data-processing terms (Q4) |

**Sealed secrets.** Print `.env`, the restic password (§7) and the disk encryption passphrase; seal them in two envelopes, one held by **IT** and one by the **Super admin**. If `ENCRYPTION_KEYS` is lost, encrypted mailbox passwords and two-step verification secrets cannot be read even from a good backup.

## 5. Certificate

Choose one:

- **Caddy's internal certificate authority** (default, `TLS_DIRECTIVE=internal`). After the first start, copy the root certificate from the server and install it on office PCs once through Group Policy (Trusted Root Certification Authorities):
  `sudo docker compose -f deploy/docker-compose.yml --env-file .env exec web cat /data/caddy/pki/authorities/local/root.crt > leadic-recruit-root.crt`
- **A company certificate**: put `fullchain.pem` and `privkey.pem` in `deploy/certs/` and set `TLS_DIRECTIVE=/certs/fullchain.pem /certs/privkey.pem`.

## 6. First start

```bash
cd /opt/leadic-recruit/deploy
sudo docker compose --env-file ../.env up -d --build      # 5–10 minutes the first time
sudo docker compose --env-file ../.env ps                  # all services "running" / "healthy"
sudo docker compose --env-file ../.env exec api docker-entrypoint.sh cli create-admin \
     --email it.admin@leadic.example --name "IT Administrator"
```

The command asks for the administrator's password twice (at least 12 characters; common and breached passwords are refused). Then open `https://recruit.leadic.local`, sign in, and set up two-step verification with an authenticator app; save the recovery codes in the sealed secrets. The virus scanner needs 1–3 minutes after a start to load its signatures; uploads in that window are refused with "try again", never accepted unscanned.

**Smoke test:** sign in, create a test client and requirement, add a test candidate with a small PDF resume, open the dashboard and the Reports page. Then delete or anonymise the test candidate.

## 7. Backups

```bash
sudo mkdir -p /etc/leadic-recruit && sudo sh -c 'openssl rand -base64 32 > /etc/leadic-recruit/restic-password' \
  && sudo chmod 600 /etc/leadic-recruit/restic-password                     # add this to the sealed secrets
sudo cp deploy/backup/backup.env.example deploy/backup/backup.env && sudo chmod 600 deploy/backup/backup.env
sudo nano deploy/backup/backup.env                                            # backup disk path
sudo deploy/backup/backup.sh                                                   # first backup now
sudo deploy/backup/restore-test.sh                                             # prove it can be restored
sudo cp deploy/backup/crontab /etc/cron.d/leadic-recruit                       # nightly + monthly test
```

| What | When | Kept |
|---|---|---|
| Database dump + all documents, one encrypted snapshot (restic) | nightly 01:30 | 14 daily, 8 weekly, 12 monthly |
| Restore test into a scratch database, comparing row and document counts | first Sunday of the month, 04:00 | result on the Company dashboard |
| Off-site copy (`RESTIC_COPY_REPOSITORY`) | with each backup | same |

The **Company dashboard → Integration health** shows the last backup and restore test, in red when a backup is older than 36 hours or the restore test failed. Logs: `/var/log/leadic-recruit-backup.log`.

Targets: data loss at most **24 hours** (RPO), service back within **4 hours** (RTO).

### Restoring after a failure

1. Prepare a new Linux server (§2–§4) and copy the sealed `.env` back to `/opt/leadic-recruit/.env`; mount the backup storage; recreate `/etc/leadic-recruit/restic-password` and `deploy/backup/backup.env`.
2. `cd /opt/leadic-recruit/deploy && sudo docker compose --env-file ../.env up -d --build`
3. `sudo deploy/backup/restore.sh --snapshot latest --yes-replace-live-data`
4. Sign in and check recent candidates and documents. Record the incident.

## 8. Updates

```bash
cd /opt/leadic-recruit && sudo git pull
sudo deploy/update.sh            # backup → keep current version → build → start → readiness check
sudo deploy/update.sh --rollback # if the new version misbehaves (database changes need restore.sh)
```

Apply Ubuntu security updates automatically (`unattended-upgrades`) and Docker image updates monthly with `update.sh` (it rebuilds on the latest base images). Plan updates outside office hours.

## 9. Day to day

| Task | How |
|---|---|
| Status of all services | `sudo docker compose -f deploy/docker-compose.yml --env-file .env ps` |
| Application logs | `… logs api --tail 200` (also `worker`, `scheduler`, `web`) |
| Sign-in or permission problems | *Audit log* in the application |
| Disk space | `df -h` and `sudo docker system df`; documents and database grow with candidates |
| Performance check at full size | on a copy, never on the live database: see docs/07 §2 (`perf_check.py` with 500,000 candidates) |
