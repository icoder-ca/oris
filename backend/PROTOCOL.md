# Oris API contract (v1)

One backend serves iOS now and web, Android, macOS and Windows later. The
client only ever talks to this API. Vendors (speech, translation, voices)
sit behind it and can be swapped per language pair without an app update.

Base URL: `https://api.oris.app` (prod), `http://127.0.0.1:8787` (local).
All bodies are JSON, snake_case. Times are ISO 8601 UTC. Errors are
`{"error": {"code": "...", "message": "..."}}` with a matching HTTP status.
Every authenticated call sends `Authorization: Bearer <access_token>`.

## Money rules (server is the source of truth)

| Plan | Allowance | Period |
|---|---|---|
| free | 1800 s welcome, once per person and per iPhone | never resets |
| free | 300 s daily, from the first 00:00 UTC after the welcome is gone | resets 00:00 UTC |
| monthly, annual | 36000 s | each billing month, anchored on purchase day |
| trip | 10800 s | each billing month, anchored on purchase day |
| bonus (referrals, packs) | added seconds | never expire, spent last |

Spend order. Free: welcome, then daily, then bonus. Paid: plan, then bonus.
The day the welcome runs out ends at the paywall; daily seconds start at the
next 00:00 UTC.

"Used" is the largest of three figures: by user, by install id, and by Apple
account (a hash of Apple's `sub`, which survives deleting the account). So
signing out, reinstalling, or deleting the account and coming back never
refills anything. On top of that, Apple's DeviceCheck remembers on its own
servers that an iPhone has had its welcome, even after an erase. A new account
on such an iPhone gets the daily seconds only. A blocked person or iPhone gets
no free seconds at all; paid seconds are never affected.

With `REQUIRE_SIGN_IN=true` (production), guests have no free seconds: the
socket answers `error` `sign_in_required` and closes 4401.

Usage is an append-only ledger. A debit carries an idempotency key
(`<stream_id>:<tick>`), so a retried write can never charge twice. The
balance is always computed from the ledger; no mutable "seconds left" field
exists anywhere.

## Auth

`POST /v1/auth/device` `{install_id, platform, app_version}`
→ `{access_token, refresh_token, expires_in, user}`. Creates or returns the
anonymous user for this install. `install_id` is a UUID the app keeps in the
Keychain.

`POST /v1/auth/apple` `{identity_token, nonce, install_id, name?, device_token?,
authorization_code?}` → same shape. `device_token` is a DeviceCheck token
(base64); `authorization_code` lets deletion revoke the Apple sign-in. Verifies the Apple identity token (Apple JWKS, audience = bundle id,
nonce = sha256 of the raw nonce). If the Apple user is new, the calling
install's anonymous user is upgraded in place (keeps sessions and usage).
If the Apple user already exists, that user is returned and the anonymous
user's sessions and bonus seconds are merged into it.

`POST /v1/auth/refresh` `{refresh_token}` → new pair. Refresh tokens rotate;
reuse of an old one revokes the family.

`POST /v1/auth/signout` → 204. Revokes the refresh token family.

`user` = `{id, is_anonymous, email?, name?}`.

## Account

`GET /v1/me` →
```
{ "user": {...},
  "plan": {"id": "free|monthly|annual|trip", "product_id": null|str,
           "renews_at": null|iso, "expires_at": null|iso, "status": "active|grace|expired|revoked|none"},
  "usage": {"remaining_seconds": int, "allowance_seconds": int,
            "period": "day|month|week", "resets_at": iso,
            "daily_remaining_seconds": int, "welcome_remaining_seconds": int,
            "bonus_remaining_seconds": int, "used_today_seconds": int,
            "phase": "welcome|daily|plan",
            "limit_code": null|"welcome_used|daily_limit|plan_limit"},
  "needs_device_check": bool,
  "referral": {"code": "ORIS-XXXXXX", "claimed": int, "bonus_seconds_each": 1800,
               "can_claim": bool} }
```
`limit_code` says why nothing is left, and is null while anything is.

`POST /v1/me/device` `{device_token}`: the answer to `needs_device_check`.

`POST /v1/me/delete` `{reason?, comment?}` → 204. Deletes the user, sessions
and tokens, and revokes the Apple sign-in when the Apple key is set. `reason`
is one of `not_needed, accuracy, price, minutes, languages, other_app, privacy,
other`, stored without the user id. Ledger rows are anonymised (user id nulled,
install id and Apple account kept hashed) so the limits survive.
`DELETE /v1/me` does the same without a reason.

`GET /v1/config` (no auth) →
`{languages: [{id, name, native_name, cloud: bool}], limits: {welcome_seconds, daily_seconds, plan_seconds, trip_seconds}, min_app_version, engines: {default: "soniox"}}`

## Live interpreting: `WS /v1/interpret`

Headers: `Authorization: Bearer ...`. First client message, text:
```
{"type":"start","source":"en","target":"es","mode":"conversation|listen",
 "tone":"Natural|Formal|Casual","client_session_id":"uuid",
 "audio":{"format":"pcm_s16le","sample_rate":16000,"channels":1}}
```
Then binary frames of raw PCM (about 100 ms each). `{"type":"stop"}` asks
for a clean finish. `{"type":"ping"}` → `{"type":"pong"}`.

Server messages, text:
```
{"type":"ready","stream_id":"uuid","engine":"soniox","plan":"free","remaining_seconds":287}
{"type":"turn","id":"uuid","speaker":"you|them","from":"en","to":"es",
 "source":"all words so far","translation":"all words so far","final":false}
{"type":"usage","used_seconds":40,"remaining_seconds":247}
{"type":"warning","code":"low_balance","remaining_seconds":60}
{"type":"limit","code":"daily_limit|welcome_used|plan_limit","resets_at":iso,"grace_seconds":20}
{"type":"error","code":"unsupported_pair|engine_unavailable|bad_request|unauthorized|sign_in_required","message":"..."}
{"type":"ended","seconds":93,"remaining_seconds":194}
```
`turn` messages are whole-turn snapshots, not deltas: the client replaces
the turn with that id. `speaker` is `you` when the spoken language is
`source`, `them` when it is `target`. In `listen` mode only `target`
speech is transcribed and translated into `source`.

Metering: seconds = PCM bytes received / (sample_rate * 2). Debited every
10 s of audio and at close. If the balance is 0 at `start`, the server sends
`limit` and closes (code 4402). When it reaches 0 mid-stream the server
sends `limit`, lets the current turn finish for up to `grace_seconds`
(unbilled), sends `ended` and closes (4402). `warning` is sent once at 60 s.
Other close codes: 4401 unauthorized, 4400 bad start, 4408 idle (only when
`IDLE_TIMEOUT_SECONDS` is set; off by default, so silence never ends a
stream), 4500 engine failure. Max stream length 4 h 50 min.

## Subscriptions (Apple In-App Purchase)

Product ids: `com.xectalabs.oris.premium.annual`, `.monthly`, `.trip`.
The app passes the user's id as StoreKit's `appAccountToken`.

`POST /v1/subscriptions/verify` `{signed_transaction}` → `{plan, usage}`.
Verifies the StoreKit 2 JWS (Apple's App Store Server Library; in the
Xcode/local StoreKit environment the certificate chain is not Apple's, so
it is decoded without chain validation only when `APPSTORE_ENV=xcode`).
Stores the transaction against the caller, idempotent on transaction id.

`POST /v1/subscriptions/restore` `{signed_transactions: [..]}` → `{plan, usage}`.

`POST /v1/app-store/notifications` `{signedPayload}` (App Store Server
Notifications V2, no user auth, verified by signature). Handles
SUBSCRIBED, DID_RENEW, EXPIRED, DID_FAIL_TO_RENEW, GRACE_PERIOD_EXPIRED,
REFUND, REVOKE, DID_CHANGE_RENEWAL_STATUS. Idempotent on notificationUUID.

## Sessions (saved transcripts)

`GET /v1/sessions?since=<iso>` → `{sessions: [Session]}` (newest first).
`PUT /v1/sessions/{id}` `Session` → 204 (upsert, owner only).
`DELETE /v1/sessions/{id}` → 204. `DELETE /v1/sessions` → 204 (all).

`Session` = `{id, source, target, started_at, seconds, title,
turns: [{id, speaker, from, to, source, translation}]}`. Max 2000 turns,
256 KB.

## Referrals and feedback

`POST /v1/referrals/claim` `{code}` → `{bonus_seconds, usage}`. Both people
get 1800 bonus seconds. One claim per user and per install, never your own
code, only within 14 days of the account's first use.

`POST /v1/promo/redeem` `{code}` → `{bonus_seconds, plan, plan_days,
plan_expires_at, current_plan, usage}`. Codes are rows added by hand to
`promo_codes` (see `migrations/004_promo_codes.sql`): each gives bonus seconds,
a plan for a number of days with no purchase, or both. Signed-in people only;
one redemption per code per account and per install. Errors: 404
`invalid_code`, 403 `code_expired`, 403 `code_used_up`, 409 `already_redeemed`,
403 `sign_in_required`.

`POST /v1/songs/lyrics` `{title, artist, album?, duration_seconds?, target}` →
`{found, synced, title, artist, source_language, lines: [{at, text,
translation}], charged_seconds, usage}`. `at` is seconds from the start of the
song (null when the lyrics are not time-synced); `translation` is null when the
song is already in `target`, the translation failed, the person has no paid
plan, or they passed `SONGS_PER_DAY` new songs; the app then translates on the
iPhone. Songs never cost minutes: `charged_seconds` is always 0 and running out
of time does not block them. An unknown song is `found: false`, empty `lines`.
Signed-in people only. Errors: 404 `songs_disabled`, 403 `sign_in_required`,
429 `rate_limited`.
`GET /v1/config` has `songs: bool` (true when this endpoint is on).

`POST /v1/feedback` `{message, email?, context?}` → 204. Max 4000 chars,
rate limited to 5 a day per user.

## Health

`GET /healthz` → `{"ok": true, "version": "...", "engine": "soniox|mock"}`.

---

# v1.1 additions

All additive: a v1 client keeps working unchanged.

## Stream start: new optional fields

```
{"type":"start", ..., "engine":"auto|soniox|qwen", "hints":["Oris","Dr. Okafor"], "target":"auto"}
```
- `engine`: the model the person picked. `auto` (default) lets the routing
  table choose (qwen for pairs touching zh, yue, ja, ko when qwen is
  configured, else the default). A named engine that is not configured, or
  does not support the pair, falls back to the default engine; `ready.engine`
  always reports what is actually used. `qwen` requires a paid plan; free
  users asking for it get the default engine.
- `hints`: custom vocabulary (names, places, product terms). Max 100
  entries, 60 characters each; extras are dropped silently. Passed to the
  engine as context.
- `target: "auto"`: the other person's language is unknown. `source` must
  be a real language. The engine identifies the other language from the
  first non-`source` speech, then the server sends
  `{"type":"detected","language":"ja"}` once and uses it as the target for
  the rest of the stream. Until then `them` turns carry their detected
  `from`, and `you` turns have an empty translation with `to:"auto"`.
  Engines that cannot do this answer `error`/`unsupported_pair`.

## Turn: refined pass

`turn` gains `"refined": true|false` (default false). After a turn is final
the server may run a fast language-model pass that fixes obvious
mis-hearings using the last few turns as context, and re-send the same turn
id with `final: true, refined: true` and corrected `source`/`translation`.
It never delays the live turn, is skipped when nothing changes, is not
billed as audio, and is dropped if it takes longer than 4 s. Enabled for
paid plans, and for free users while welcome seconds remain.

## Tap to clarify

`POST /v1/clarify`
`{action: "nuance|polite|casual|simpler", source, translation, from, to, context?: [{source, translation}] (max 6)}`
→ `{text, note, free_remaining}`.
- `nuance`: `text` is a 1-3 sentence plain explanation, in the `from`
  language, of tone, formality or cultural meaning the listener should know;
  `note` is null.
- `polite` / `casual` / `simpler`: `text` is the translation rewritten in
  the `to` language; `note` is one short line in the `from` language saying
  what changed.
Paid plans: unlimited within 60 an hour. Free: 3 in total per user and per
install, then 402 `premium_required`. `free_remaining` is null for paid.
`GET /v1/me` gains `clarify_free_remaining` (null for paid).
Inputs are capped at 600 characters each.

## Config

`GET /v1/config` gains
`engines: {default, available: [{id: "soniox|qwen", label, requires_paid}]}`
and `features: {refine: bool, clarify: bool, auto_target: bool}` (true only
when a language model / capable engine is configured).
