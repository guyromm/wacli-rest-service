# wacli REST service

A password-protected HTTP API around [`wacli`](https://github.com/openclaw/wacli)
that lets other systems (CRM, search, automations, …) use this WhatsApp account.

`wacli` is a CLI that pairs as a linked WhatsApp Web device (built on
`whatsmeow`) and keeps a local SQLite store of your messages/chats/contacts/groups.
This project wraps it with:

- **FastAPI REST service** with **per-client API keys** (bearer tokens), scopes,
  and a full **audit log**.
- A small **service SQLite DB** (`~/.local/state/wacli-api/service.db`) holding
  only the API keys + audit log. All WhatsApp data stays in wacli's own store and
  is read live via the CLI.
- A **tmux session** (`tmux.sh`) running every process **as the `whatsapp` user**:
  the API, the live `sync --follow`, an admin shell, and a live store monitor.

```
WhatsApp ──linked device──▶ wacli (SQLite store)
                                 │  send / search / list / status  (shell-out)
                                 ▲  sync --follow (keeps the store current)
                                 │
                       FastAPI service ──auth: Bearer API key──▶ CRM / search / …
                                 │
                                 ▼
                    service.db (SQLite): api_clients, audit_log
```

There is **no PostgreSQL** and no message mirror: the REST API serves WhatsApp
data live from wacli (which is indexed and has FTS5 search), and reads work fine
even while `sync --follow` holds the store's write lock.

## Layout

| Path | Purpose |
|------|---------|
| `app/` | FastAPI app (`main.py`, `routers/`, `wacli.py` wrapper, `db.py` SQLite, `admin.py`, `config.py`, `deps.py`, `security.py`) |
| `schema.sql` | SQLite schema (api_clients, audit_log) |
| `tmux.sh` | Start/stop/attach the `wacli` tmux session (windows: api, sync, shell, monitor) |
| `run-api.sh` | Run the API (uvicorn, `--proxy-headers`) |
| `run-sync.sh` | Run `wacli sync --follow` (waits for pairing) |
| `wacli-auth.sh` | (Re-)pair WhatsApp with the configured device label; stops/restarts sync |
| `wacli-admin` | CLI: `init-db`, `keys create/list/revoke` |
| `monitor.py` / `monitor.sh` | Live store counts + latest timestamp per type (watch, 60s) |
| `aws_dns.py` | Upsert the Route53 A record for the public hostname |
| `renew-cert.sh` | Cron: renew the TLS cert (DNS-01) |
| `nginx.conf` | Reverse-proxy vhost for the public hostname |
| `.env` | Configuration + secrets (chmod 600) |
| `.venv/` | Python virtualenv |

## Running it

```bash
./tmux.sh            # create + attach (windows: api, sync, shell, monitor)
./tmux.sh start      # start without attaching
./tmux.sh status
./tmux.sh stop
```

### 1. Pair WhatsApp (interactive, one-time)

```bash
./wacli-auth.sh                 # shows a QR; scan in WhatsApp → Linked Devices → Link a device
./wacli-auth.sh --relink        # logout the current device first (e.g. to change the label)
```

The device shows up in WhatsApp as `"<platform> (<label>)"` per `WACLI_DEVICE_*`
(default `Google Chrome (Mac OS X)`). The helper stops `sync --follow` while
pairing (it holds the store lock) and restarts it afterward.

### 2. Mint an API key per consuming system

```bash
./wacli-admin keys create --name crm --scopes read,send   # prints the token ONCE
./wacli-admin keys list
./wacli-admin keys revoke crm                              # by name or id
```

Scopes: `read` (status/messages/search/contacts/chats/groups), `send` (send
messages), `admin` (manage keys + read audit). `admin` implies all.

## Using the API

Base URL: `https://wa.example.com` (public) or `http://127.0.0.1:8765` (local).
All `/v1/*` endpoints require `Authorization: Bearer <token>`.

```bash
TOKEN=wak_xxx
B=https://wa.example.com

# status: pairing/connection + store counts
curl -H "Authorization: Bearer $TOKEN" $B/v1/status

# send text  (to = phone number / contact-or-group name / JID)
curl -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
     -d '{"to":"+15551234567","message":"hi"}' $B/v1/send/text
#   optional JSON fields: "reply_to":"<msg id>", "mentions":["15551234567"], "no_preview":true
# -> {"id":"3EB0...","sent":true,"to":"15551234567@s.whatsapp.net"}

# send a file (multipart); optional: -F filename="x.pdf" -F mime="application/pdf"
curl -H "Authorization: Bearer $TOKEN" \
     -F to="+15551234567" -F caption="report" -F file=@./report.pdf $B/v1/send/file

# full-text search by content
curl -H "Authorization: Bearer $TOKEN" "$B/v1/messages/search?q=invoice"
# ...scoped to one recipient, by sender, time window, and media type
curl -H "Authorization: Bearer $TOKEN" -G "$B/v1/messages/search" \
     --data-urlencode "q=invoice" \
     --data-urlencode "chat=15551234567@s.whatsapp.net" \
     --data-urlencode "sender=15551234567@s.whatsapp.net" \
     --data-urlencode "after=2026-05-01" --data-urlencode "type=document"

# read a conversation + the address book
curl -H "Authorization: Bearer $TOKEN" "$B/v1/messages?chat=15551234567@s.whatsapp.net&from_me=false&after=2026-05-01"
curl -H "Authorization: Bearer $TOKEN" "$B/v1/contacts?q=jane"
curl -H "Authorization: Bearer $TOKEN" "$B/v1/chats?limit=20"
curl -H "Authorization: Bearer $TOKEN" "$B/v1/groups"

# admin
curl -H "Authorization: Bearer $TOKEN" $B/v1/admin/keys
curl -H "Authorization: Bearer $TOKEN" $B/v1/admin/audit
```

Interactive docs: `/docs`. Liveness (no auth): `/healthz`.

Notes:
- **JIDs** — a 1:1 chat is `<digits>@s.whatsapp.net`, a group is `<id>@g.us`; resolve a
  name/number with `/v1/contacts?q=…`. `send`'s `to` also accepts a bare number or name.
- **`search` params** — `q` (required), `chat`, `sender`, `limit`, `after`, `before`,
  `type` (`text|image|video|audio|document`). Use `after=` for "only new since last poll".
- **Timestamps are UTC** (`…Z`); the host runs on Berlin time, so convert client-side.
- **Status codes** — `401` missing/invalid/revoked token, `403` missing scope,
  `502` underlying wacli error (body includes `wacli_stderr`).

### Endpoint summary

| Method | Path | Scope | Description |
|--------|------|-------|-------------|
| GET  | `/healthz` | – | Liveness (service DB check) |
| GET  | `/v1/status` | read | wacli doctor: pairing/connection/store counts |
| POST | `/v1/send/text` | send | Send a text message |
| POST | `/v1/send/file` | send | Send a file (multipart) |
| GET  | `/v1/messages` | read | List messages (filters: chat, from_me, before/after) |
| GET  | `/v1/messages/search` | read | Search messages (wacli FTS5) |
| GET  | `/v1/contacts` | read | Search contacts |
| GET  | `/v1/chats` | read | List chats |
| GET  | `/v1/groups` | read | List groups |
| POST | `/v1/admin/keys` | admin | Mint an API key |
| GET  | `/v1/admin/keys` | admin | List keys |
| DELETE | `/v1/admin/keys/{id}` | admin | Revoke a key |
| GET  | `/v1/admin/audit` | admin | Read the audit log |

## Live store monitor

The `monitor` tmux window runs `monitor.sh` (a `watch` of `monitor.py`, 60s),
showing per-type counts and the latest timestamp for messages/chats/groups plus
pairing/connection state. Run it ad hoc with `./.venv/bin/python monitor.py`.

## Configuration (`.env`)

| Key | Default | Notes |
|-----|---------|-------|
| `API_HOST` / `API_PORT` | `127.0.0.1` / `8765` | HTTP bind (localhost; nginx fronts it) |
| `WACLI_BIN` | `~/.local/bin/wacli` | |
| `WACLI_STORE_DIR` | `~/.local/state/wacli` | wacli SQLite store |
| `WACLI_ACCOUNT` | (empty) | named account, optional |
| `WACLI_TIMEOUT` | `120` | seconds per wacli command |
| `WACLI_READ_ONLY` | `false` | if true, `send` endpoints return 409 |
| `WACLI_DEVICE_LABEL` | `Mac OS X` | linked-device label; applied at (re-)pair |
| `WACLI_DEVICE_PLATFORM` | `CHROME` | CHROME/EDGE/FIREFOX/OPERA/SAFARI/WINDOWS/WHATSAPP |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | – | Route53 (DNS + cert), used by `aws_dns.py`/certbot |

The service SQLite DB path is `app/config.py:service_db_path`
(`~/.local/state/wacli-api/service.db`).

## Public endpoint — https://wa.example.com

The local nginx (which owns 80/443) proxies to the API on `127.0.0.1:8765`; the
API itself stays localhost-only.

- **DNS:** Route53 A record `wa.example.com → 203.0.113.10` (managed via
  `aws_dns.py`; re-point anytime with `./.venv/bin/python aws_dns.py`).
- **TLS:** Let's Encrypt cert via DNS-01 (Route53), under `~/letsencrypt`;
  auto-renew in this user's crontab (`renew-cert.sh`).
- **vhost:** `nginx.conf` → `127.0.0.1:8765`.

**One-time enablement (requires root)** — follows the host's per-user vhost convention:

```bash
sudo ln -s /home/whatsapp/nginx.conf /etc/nginx/sites-enabled/wacli
sudo nginx -t && sudo systemctl reload nginx
```

After a cert *renewal* nginx must reload to pick up the new cert (needs root):
add a weekly root cron `systemctl reload nginx`, or re-issue the cert as root
into `/etc/letsencrypt` (matching the other domains) and point `nginx.conf` at
`/etc/letsencrypt/live/wa.example.com/` so the system certbot timer handles it.

## Security notes

- Tokens are stored only as SHA-256 hashes; the plaintext is shown once.
- The API binds to `127.0.0.1`; nginx terminates TLS. Don't bind `0.0.0.0`
  without TLS — bearer tokens would travel in clear text.
- Every request (including 401/403) is recorded in `audit_log` (service.db).
- The linked-device label is **cosmetic** — it hides the client/OS/hostname in
  the Linked Devices list but is not an anti-ban measure; ban risk is driven by
  message volume/behavior, since wacli is an unofficial (whatsmeow) client.

## Operational notes

- Re-apply the service schema after changes: `./wacli-admin init-db` (idempotent).
- Logs: each tmux window shows its process output, e.g.
  `tmux capture-pane -t wacli:api -p` (or `:sync`, `:monitor`).
- Sends use `--lock-wait 15s` so they don't fail when `sync --follow` holds the
  store lock.
