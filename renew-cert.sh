#!/usr/bin/env bash
# Renew the wa.example.com TLS cert (DNS-01 via Route53). Run from cron.
# NOTE: nginx must reload to pick up a renewed cert; that reload needs root,
# so on renewal an admin (or a root cron) should run: systemctl reload nginx
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
set -a; [ -f .env ] && . ./.env; set +a
exec ./.venv/bin/certbot renew \
  --config-dir "$HOME/letsencrypt/config" \
  --work-dir "$HOME/letsencrypt/work" \
  --logs-dir "$HOME/letsencrypt/logs" \
  --quiet
