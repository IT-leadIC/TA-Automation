#!/usr/bin/env bash
# Create the production .env from .env.example with freshly generated secrets.
#   deploy/generate-env.sh            (run once, from the repository folder on the VM)
# Never overwrites an existing .env: secrets such as ENCRYPTION_KEYS must not change once data exists,
# or encrypted mailbox passwords and two-step verification secrets can no longer be read.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [ -e .env ]; then
  echo ".env already exists; nothing changed. Edit it by hand, and never replace ENCRYPTION_KEYS." >&2
  exit 1
fi
token() { openssl rand -base64 48 | tr '+/' '-_' | tr -d '=\n' | cut -c1-"$1"; }
key="k1:$(openssl rand -base64 32 | tr '+/' '-_' | tr -d '=\n')"
pg=$(token 40)
redis=$(token 40)

umask 077
sed -e "s|^APP_ENV=.*|APP_ENV=production|" \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$pg|" \
    -e "s|^REDIS_PASSWORD=.*|REDIS_PASSWORD=$redis|" \
    -e "s|^SECRET_KEY=.*|SECRET_KEY=$(token 64)|" \
    -e "s|^ENCRYPTION_KEYS=.*|ENCRYPTION_KEYS=$key|" \
    -e "s|CHANGE_ME@db|$pg@db|" -e "s|CHANGE_ME@redis|$redis@redis|" \
    .env.example > .env
chmod 600 .env
cat <<'MSG'
.env created with new secrets (readable by its owner only).
Now edit it:  BASE_URL, SITE_ADDRESS, LAN_BIND_IP, SMTP_USERNAME / SMTP_PASSWORD / MAIL_FROM.
Then store a sealed offline copy of .env (two people): without ENCRYPTION_KEYS, encrypted secrets in a
restored database cannot be read.
MSG
