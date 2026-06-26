# Phone validation & WhatsApp send/receive — implementation guide

How to integrate another site/service with this WhatsApp gateway to **send**
messages and **verify/receive** from a single linked WhatsApp number:
**+972 54‑457‑0738**.

## Basics

- **Base URL:** `https://wa.example.com` (HTTPS only — the bearer token rides in the header).
- **Auth:** `Authorization: Bearer <API_KEY>` on every `/v1/*` call.
- **Keys** are issued per consumer by the operator, scoped: `read` (poll inbound),
  `send` (send messages). Request only what you need; store the key as a secret.
- **Timestamps** are UTC (`…Z`). **Errors:** `401` missing/invalid/revoked key,
  `403` missing scope, `502` upstream wacli error (body includes `wacli_stderr`).

---

## A. Send a message  (scope `send`)

```bash
curl -X POST https://wa.example.com/v1/send/text \
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"to":"15551234567@s.whatsapp.net","message":"hi","no_preview":true}'
# -> {"id":"…","sent":true,"to":"15551234567@s.whatsapp.net"}
```

- `to`: use the **JID** form `<E.164 digits, no +>@s.whatsapp.net` for arbitrary
  numbers (also accepts a contact/group name or group `…@g.us`).
- `sent:true` = WhatsApp **accepted** it (not a read receipt). `502` = number not on
  WhatsApp / send failed.
- ⚠️ **Cold outbound** to numbers you've never messaged is the top account-ban
  pattern. Throttle hard, and prefer the inbound flow (B) for verification.

---

## B. Verify a phone / subscribe  (inbound — preferred, no ban risk)

The **user messages you** (user-initiated inbound), so there's nothing to send and
no cold-outreach risk. You learn their number authoritatively from the sender.

1. Generate a **high-entropy code** per user, e.g. `SUB-9F3A7C2B`; store `code → account_id`.
2. On your **subscribe/unsubscribe page** (or email), present a click-to-chat link:
   `https://wa.me/15551234567?text=SUB-9F3A7C2B`  *(URL-encode the `text` value)*
3. User taps it → WhatsApp opens with the code prefilled → they hit send.
4. **Poll inbound** (scope `read`) and match the code:

```bash
curl -G https://wa.example.com/v1/messages \
  -H "Authorization: Bearer $KEY" \
  --data-urlencode "from_me=false" \
  --data-urlencode "after=<cursor-UTC>" \
  --data-urlencode "limit=50"
```

For each returned row: parse the code from `Text`; the matching row's **`SenderJID`**
(`<number>@s.whatsapp.net`) **is the user's verified number**. Advance `<cursor>` to
the newest `Timestamp` you've seen; dedup on `MsgID`.

Run **one** poller for all pending verifications and route each message by its
embedded code — don't poll per-user.

### Code lifetime
- Link shown **in-session, after login** → short code, **10–15 min, single-use**. Safest.
- Link **in an email / persistent subscribe page** (this use case) → the code is a
  **durable per-user token**: valid through onboarding (days–weeks) and **revocable**.
  Treat it as an account identifier, not a one-time OTP.

### Multiple phones, one account
- Each `(code, SenderJID)` **adds** a number to that account. **First = primary**;
  let the user relabel / re-pick / remove later. Store unique `(account_id, sender_jid)`.
- ⚠️ A durable code on a page/email is a **shared secret** — anyone who sees it can bind
  their number. So: high entropy, **notify the account on every new binding**, allow
  **revoke**, and **never** auto-grant login/recovery/2FA to a freshly-bound number
  (binding ≠ authentication for sensitive actions).

---

## C. Unsubscribe / opt-out

- Remove the phone binding in your DB (stop associating / stop sending).
- If you ever send to users, honor inbound opt-out: poll the same way for keywords
  (e.g. `STOP`) and unbind. Standard practice for messaging.

---

## Reliability notes

- **Inbound latency:** message appears within ~seconds (WhatsApp → sync → store →
  your poll). Poll every few seconds.
- **Send lock:** sends wait up to 15s for the store lock; during rare heavy syncs a
  send may return `502` with `"timed out waiting for store lock"` — **retry with
  backoff** (e.g. 10/20/40s).
- **Group sends** may additionally hit WhatsApp `429 rate-overlimit` — back off, don't hammer.
- It's **one shared WhatsApp number/account** — coordinate volume with the operator.

## Endpoint reference

| Method | Path                                    | Scope  | Use                         |
|--------|-----------------------------------------|--------|-----------------------------|
| `POST` | `/v1/send/text`                         | `send` | send a message              |
| `GET`  | `/v1/messages?from_me=false&after=<ts>` | `read` | poll inbound (verification) |
| `GET`  | `/v1/messages/search?q=<code>`          | `read` | find a specific code        |
| `GET`  | `/v1/status`                            | `read` | pairing/connection health   |
| `GET`  | `/healthz`                              | –      | liveness (no auth)          |
