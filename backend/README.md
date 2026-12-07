# Oris API

Backend for Oris, the live two-language interpreter. One Python service
(FastAPI + uvicorn) that every client talks to; speech vendors sit behind it.

The wire contract is [`PROTOCOL.md`](PROTOCOL.md). This README covers how to
run, test, configure and deploy the service, and the choices the code makes
where the contract leaves room.

```
app/
  main.py          create_app(settings, store=None, engine=None): the factory
  config.py        settings from environment variables
  metering.py      pure balance maths (the money rules, in one place)
  relay.py         WS /v1/interpret: auth, metering, limit/grace, timers
  auth.py          our tokens (HS256 access + rotating refresh), Sign in with Apple
  appstore.py      StoreKit 2 JWS verification, App Store Server Notifications V2
  store/           Store protocol, MemoryStore, SupabaseStore (Postgres via PostgREST RPC)
  engines/         InterpreterEngine protocol, MockEngine, SonioxEngine, routing table
  routers/         HTTP routes, one file per area
migrations/001_init.sql   schema + SQL functions for Supabase
scripts/           dev.sh, test.sh, ws_smoke.py
tests/             pytest suite (no network, no keys)
```

## Important: this folder is synced to iCloud

Never create a virtualenv, `__pycache__`, `.pytest_cache` or `node_modules`
in here. The scripts take care of it:

* the virtualenv lives outside the project (`ORIS_VENV`, see `scripts/_env.sh`)
* `PYTHONDONTWRITEBYTECODE=1` is always set
* pytest runs with `-p no:cacheprovider` (also in `pytest.ini`)

If you run Python by hand, export `PYTHONDONTWRITEBYTECODE=1` first.

## Run locally

```bash
scripts/dev.sh                 # http://127.0.0.1:8787, memory store, mock engine, no keys
```

`scripts/dev.sh` creates the virtualenv on first use (Python 3.11, outside the
project) and installs `requirements-dev.txt`. To put the virtualenv somewhere
else: `ORIS_VENV=~/.venvs/oris scripts/dev.sh`.

Then, in another terminal:

```bash
source scripts/_env.sh
"$ORIS_VENV/bin/python" scripts/ws_smoke.py --seconds 12 --wave sine
curl -s http://127.0.0.1:8787/healthz
```

`ws_smoke.py` signs in as a device, opens the WebSocket, streams PCM in real
time and prints every server message. With the mock engine you get a scripted
four-line conversation (in the two languages you asked for), one new word per
300 ms of audio, looping. All data is in memory and gone on restart.

Interactive API docs are at `http://127.0.0.1:8787/docs` (dev only).

## Tests

```bash
scripts/test.sh                       # everything
scripts/test.sh tests/test_relay.py   # any pytest arguments
```

The suite needs no network and no keys: it uses `MemoryStore`, `MockEngine`,
a locally generated RSA key as "Apple's JWKS", locally signed StoreKit JWS, a
fake Soniox WebSocket server on 127.0.0.1, and injected clocks instead of
sleeping.

### SQL parity tests (optional, recommended before touching the SQL)

`MemoryStore` is the reference implementation; `migrations/001_init.sql`
mirrors it function by function. With a local Postgres you can run the same
store tests against the real SQL, plus a randomized Memory-vs-SQL comparison:

```bash
createdb oris_test
psql -d oris_test -f migrations/001_init.sql
ORIS_TEST_PG_DSN=postgresql://localhost/oris_test scripts/test.sh tests/test_store_contract.py
ORIS_PARITY_SEEDS=60 ORIS_TEST_PG_DSN=... scripts/test.sh tests/test_store_contract.py -k random
```

These tests truncate the tables, so only ever point them at a throwaway
database. They call the SQL functions directly (`tests/pg_rpc.py`), the same
way PostgREST does, so they cover the SQL but not Supabase's HTTP layer.

## Environment variables

Read from the environment and from a local `.env` (see `.env.example`).
Blank values count as "not set".

| Variable | Default | Meaning |
|---|---|---|
| `ENV` | `dev` | `dev` or `prod`. `prod` refuses to start with unsafe settings (below). |
| `LOG_LEVEL` | `INFO` | |
| `AUTH_SECRET` | random in dev | HS256 key for our access tokens. Required in prod, at least 32 characters. Changing it signs everyone out of their access token (refresh still works). |
| `STORE` | `memory` | `memory` or `supabase`. |
| `SUPABASE_URL` | | `https://<project-ref>.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | | Service-role (secret) key. Server only; never ship it in an app. |
| `ENGINE` | `mock` | Default speech engine: `mock` or `soniox`. |
| `SONIOX_API_KEY` | | Required when `ENGINE=soniox`. |
| `SONIOX_MODEL` | `stt-rt-v6` | Real-time model name. |
| `APPLE_BUNDLE_ID` | `com.xectalabs.oris` | Audience of Apple identity tokens; bundle id of StoreKit data; prefix of the product ids (`<bundle>.premium.annual|monthly|trip`). |
| `APPSTORE_ENV` | `xcode` | `xcode` (local StoreKit testing, NO signature verification), `sandbox`, `production`. |
| `APPSTORE_APPLE_ID` | | The app's numeric Apple ID (App Store Connect → App Information). Required for `production`. |
| `APPSTORE_CERTS_DIR` | `certs` | Where the Apple root certificates are. |
| `APPSTORE_ALLOW_SANDBOX` | `true` | In `production`, also accept sandbox-signed data (App Review and TestFlight buy in the sandbox). |
| `WELCOME_SECONDS` | `1800` | Money rules, see PROTOCOL.md. |
| `DAILY_SECONDS` | `300` | |
| `PLAN_SECONDS` | `36000` | |
| `TRIP_SECONDS` | `10800` | |
| `REFERRAL_BONUS_SECONDS` | `1800` | |
| `REFERRAL_WINDOW_DAYS` | `14` | |
| `REFERRAL_REQUIRE_SIGNED_IN` | `false` | If true, only Apple-signed-in users may claim a code (see "Referral abuse"). |
| `GRACE_SECONDS` | `20` | Unbilled time for the current turn to finish after the limit. |
| `DEBIT_TICK_SECONDS` | `10` | |
| `MIN_APP_VERSION` | `1.0.0` | Returned by `/v1/config`. |

Less common knobs (idle timeout, max stream length, rate limits, token
lifetimes) are in `app/config.py`.

`ENV=prod` refuses to start unless: `AUTH_SECRET` is set (32+ chars),
`STORE=supabase` with its URL and key, `ENGINE` is not `mock`, and
`APPSTORE_ENV` is not `xcode`.

## Database (Supabase)

1. Create a new, empty Supabase project.
2. SQL editor → paste all of `migrations/001_init.sql` → Run. It creates the
   tables, the `oris_*` functions, enables RLS on every table with no
   policies, and revokes table and function access from `anon` and
   `authenticated`. Only the service role can use them.
3. Project Settings → API: copy the project URL and the service-role key into
   `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`.

The backend never touches tables directly. Every store operation is one call
to a Postgres function through `/rest/v1/rpc/<function>`, so each is a single
transaction. `oris_debit` locks the user row, recomputes the balance from the
ledger, writes the debit rows and returns the new balance.

Tables: `users`, `installs`, `refresh_tokens` (hashed), `usage_ledger`
(append-only, enforced by a trigger), `entitlements`, `appstore_notifications`,
`sessions`, `referral_claims`, `feedback`.

## Apple root certificates

Needed when `APPSTORE_ENV` is `sandbox` or `production`. Without them the
server still starts, logs one clear error line at startup, and answers every
purchase verification and App Store notification with 503 (it fails closed;
Apple retries notifications later).

1. Open <https://www.apple.com/certificateauthority/>, section "Apple Root
   Certificates".
2. Download the root certificates as `.cer` (DER) files. StoreKit and App
   Store Server Notifications chain to "Apple Root CA - G3"
   (`AppleRootCA-G3.cer`); Apple's library documentation recommends loading
   all the roots listed there (`AppleIncRootCertificate.cer`,
   `AppleComputerRootCertificate.cer`, `AppleRootCA-G2.cer`,
   `AppleRootCA-G3.cer`).
3. Put them in `certs/`. The Dockerfile copies that folder into the image.

Verification uses Apple's `app-store-server-library` with online (OCSP)
checks, so the server needs outbound HTTPS/HTTP to Apple.

## App Store Server Notifications

App Store Connect → your app → App Information → App Store Server
Notifications:

* Production Server URL: `https://api.oris.app/v1/app-store/notifications`
* Sandbox Server URL: the same URL (or a staging server)
* Version: **Version 2**

The endpoint has no user auth; it trusts only Apple's signature. It is
idempotent on `notificationUUID`. Use "Request a Test Notification" (App Store
Server API) to check the wiring: a `TEST` notification is verified, recorded
and otherwise ignored.

The app must pass the Oris user id as StoreKit's `appAccountToken` so a
notification that arrives before the app calls `/v1/subscriptions/verify` can
be attached to the right user.

## Deploy (Fly.io)

Nothing in this repo deploys by itself. `fly.toml` and `Dockerfile` are ready;
the steps, run by a person:

1. Database: do "Database (Supabase)" above.
2. Put the Apple root certificates in `certs/`.
3. `fly apps create oris-api` (once).
4. Secrets:
   ```
   fly secrets set \
     AUTH_SECRET="$(openssl rand -base64 48)" \
     SUPABASE_URL=... SUPABASE_SERVICE_ROLE_KEY=... \
     SONIOX_API_KEY=... APPSTORE_APPLE_ID=...
   ```
   Non-secret settings (`ENV=prod`, `STORE=supabase`, `ENGINE=soniox`,
   `APPSTORE_ENV=production`) are in `fly.toml`.
5. `fly deploy`
6. `fly certs add api.oris.app`, then point DNS at the app as Fly instructs.
7. Set the notification URL in App Store Connect (above).
8. Check: `curl https://api.oris.app/healthz` should say
   `{"ok": true, ..., "engine": "soniox"}`, and
   `python scripts/ws_smoke.py --url https://api.oris.app` should stream.

`fly.toml`: region `yyz`, port 8080, `auto_stop_machines = "off"`, at least one
machine, health check on `/healthz`, shared-cpu-1x / 512 MB. Streams hold
in-process state, so scale by adding machines, not processes. On deploy the
old machine gets SIGTERM; uvicorn closes the sockets and each stream writes
its final debit before the process exits (`--timeout-graceful-shutdown 20`,
`kill_timeout = "30s"`).

## How the service behaves (where the contract leaves room)

These are deliberate choices. If the app team wants a different reading,
change the place named and its test.

**Metering** (`app/relay.py`)
* Only whole seconds of received audio are billed; a sub-second remainder at
  the end of a stream is free. `ended.seconds` and `usage.used_seconds` are
  billed seconds of this stream.
* `warning` is sent once, when 60 s or less remain. A stream that starts with
  less gets it right after `ready`, with the actual figure.
* At the limit: `limit` (with `grace_seconds`), then the stream ends when the
  turn in progress becomes final, or after 20 s of extra audio or 20 s of wall
  time, whichever is first. If nobody is mid-sentence it ends at once. Grace
  audio is never billed.
* `limit` at `start` (balance already 0) carries `grace_seconds: 0`.
* `limit.code` for a free user is `welcome_used` when this stream used up the
  last of the welcome allowance, otherwise `daily_limit`. Paid: `plan_limit`.
* Idle = 90 s (wall clock) without the engine reporting speech → `ended`,
  close 4408. Max length 2 h → `ended`, close 1000.
* `ended` is sent before every server-initiated close except auth/start
  failures. Engine failure: `error` (`engine_unavailable`), `ended`, close 4500.
* A message of an unknown `type` mid-stream is ignored; a second `start` or
  non-JSON text closes with 4400.
* If the store cannot be reached, a debit is retried with the same key and the
  same amount (backoff 2, 4, 8 s); after four failures the stream ends (4500).

**Balance** (`app/metering.py`, mirrored in SQL)
* `usage.allowance_seconds` is the current period's allowance (300 free,
  36000 monthly/annual, 10800 trip). `remaining_seconds` is what can be spent
  now: daily + welcome + bonus when free, plan + bonus when paid. The daily
  and welcome figures are still reported for paid users but are not spendable.
* The billing month is anchored on the purchase instant of the current
  transaction (Jan 31 → Feb 28 → Mar 31). Trip: 7 days from purchase.
* Plan usage is counted per subscription (original transaction id), not per
  user, so "restore" on a second account moves the subscription without
  refilling it.

**Identity** (`app/store/memory.py`)
* The install id is treated as a device credential: only its SHA-256 hash is
  stored, everywhere.
* After Sign in with Apple, `POST /v1/auth/device` for that install returns a
  new anonymous user (never the Apple account). Its daily and welcome figures
  are those of the install, so nothing refills.
* Merging an anonymous user into an existing Apple account moves its
  sessions, bonus seconds and subscriptions. Its daily/welcome usage stays
  with the install (rows anonymised).
* `DELETE /v1/me` also deletes the user's feedback. Subscriptions are detached
  (not deleted) so they can be restored onto a new account.

**Subscriptions** (`app/appstore.py`)
* Entitlement status comes from dates (`expires_at`, `grace_expires_at`,
  `revoked_at`), never from a stored flag: a missed notification cannot leave
  a lapsed plan active.
* `verify`/`restore` attach the subscription to the caller, even if another
  Oris account held it before (last restore wins).
* A refund of an older billing period does not revoke the current one.

**Sessions**: `GET /v1/sessions?since=` filters on the time the session was
last written (so it works for sync), sorts newest `started_at` first, and
returns at most 500. A `PUT` to an id owned by someone else is 403. `DELETE`
of something that is not yours or not there is 204.

**Errors**: validation failures are 400 `bad_request` (not FastAPI's 422).
Extra codes beyond the obvious: `rate_limited` (429), `too_large` (413),
`invalid_transaction`, `invalid_notification`, `appstore_unavailable` (503),
`invalid_code` (404), `own_code` (400), `already_claimed` (409),
`claim_window_closed` (403), `sign_in_required` (403), `unavailable` (503).

### Referral abuse

The contract lets anonymous users claim codes, and an anonymous user costs
nothing to create (any new install id). Someone can script fake installs to
farm bonus seconds for one code. The per-user and per-install rules do not
stop that. Mitigations available today: `REFERRAL_REQUIRE_SIGNED_IN=true`
(the app must then handle `sign_in_required`), and the per-IP rate limit.
Consider App Attest / DeviceCheck on `/v1/auth/device` before promoting
referrals.

## Speech engines

`InterpreterEngine` (`app/engines/base.py`) is the seam: `open(params)` returns
a stream with `send_audio`, `finish`, `events()` and `aclose`. Events are
whole-turn snapshots and a speech-activity signal.

* `MockEngine`: deterministic script, paced by bytes of audio. Used by tests
  and local demos.
* `SonioxEngine`: Soniox real-time WebSocket API with two-way translation.
  Written from the public docs and tested against a fake server
  (`tests/fake_soniox.py`); **it has never talked to the real service**. The
  module docstring lists the doc pages and how tokens become turns. Try it
  with a real key before launch:
  `ENGINE=soniox SONIOX_API_KEY=... scripts/dev.sh`, then
  `scripts/ws_smoke.py` with real speech (the smoke script only sends silence
  or a tone, which a real engine will not transcribe).
* `app/engines/routing.py`: `(source, target, plan) → engine name`, empty
  today, so every pair uses `ENGINE`.

## Logging

One JSON object per line with a request id (`X-Request-ID` is echoed, or
generated). Request logs carry method, path, status and duration: never the
query string, headers or bodies. Stream logs carry ids, counts and reasons.
Tokens, audio and transcript text are never logged (there is a test for it).

## Not built yet

* Supabase Auth: `IdentityProvider` in `app/auth.py` is the seam; only Apple
  is implemented.
* Bonus "packs" (consumable purchases): `grant_bonus` exists in the store, no
  product or route uses it yet.
* WebSocket auth for browsers (which cannot set an `Authorization` header).
* A cap on concurrent streams per user. Two streams at once are both billed
  correctly (debits are atomic) but nothing stops them.
* Cleanup jobs for old refresh tokens and notification ids.
