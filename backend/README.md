# Oris API

Backend for Oris, the live two-language interpreter. One Python service
(FastAPI + uvicorn) that every client talks to; speech vendors sit behind it.

The wire contract is [`PROTOCOL.md`](PROTOCOL.md), including its "v1.1
additions" (engine choice, vocabulary hints, unknown target language, the
refined pass, tap to clarify). This README covers how to
run, test, configure and deploy the service, and the choices the code makes
where the contract leaves room.

```
app/
  main.py          create_app(settings, store=None, engine=None): the factory
  config.py        settings from environment variables
  metering.py      pure balance maths (the money rules, in one place)
  relay.py         WS /v1/interpret: auth, metering, limit/grace, timers, refined pass
  llm.py           language-model seam: MockLLM, AnthropicLLM (Messages API over httpx)
  refine.py        the refined pass: prompt and checks on the answer
  clarify.py       tap to clarify: prompt and checks on the answer
  auth.py          our tokens (HS256 access + rotating refresh), Sign in with Apple
  apple_server.py  Apple's servers: DeviceCheck, and revoking a sign-in on deletion
  appstore.py      StoreKit 2 JWS verification, App Store Server Notifications V2
  store/           Store protocol, MemoryStore, SupabaseStore (Postgres via PostgREST RPC)
  engines/         InterpreterEngine protocol, MockEngine, SonioxEngine, QwenEngine, routing
  routers/         HTTP routes, one file per area
migrations/001_init.sql   schema + SQL functions for Supabase
migrations/002_v1_1.sql   v1.1: the free clarify allowance (run after 001)
migrations/003_free_minutes.sql   30 minutes once then 5 a day, per person and per iPhone (run after 002)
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
scripts/dev.sh                 # http://127.0.0.1:8787, memory store, mock engine, mock language model, no keys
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

v1.1 in the smoke script and with curl (`scripts/dev.sh` runs `LLM=mock`):

```bash
P="$ORIS_VENV/bin/python"
$P scripts/ws_smoke.py --seconds 17 --fast          # line 4 comes back with "refined": true ("ten" -> "10")
$P scripts/ws_smoke.py --seconds 18 --fast --target-auto   # {"type":"detected","language":"ja"}
$P scripts/ws_smoke.py --engine qwen --hints "Oris,Dr. Okafor"   # ready.engine says "mock": qwen is not configured

TOKEN=$(curl -s -X POST localhost:8787/v1/auth/device -H 'content-type: application/json' \
  -d '{"install_id":"7d1f0f6e-2f0a-4d0e-9b53-1c2a3b4c5d6e","platform":"ios","app_version":"1.1.0"}' \
  | $P -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
curl -s -X POST localhost:8787/v1/clarify -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"action":"polite","source":"Pass me the salt","translation":"Pásame la sal","from":"en","to":"es"}'
# {"text":"Pásame la sal [polite]","note":"Mock: made more polite.","free_remaining":2}
```

The mock language model is deterministic: the refined pass turns the whole
words ten / diez / dix / zehn / dez into "10" and changes nothing else;
clarify returns the translation with the action in brackets.

Interactive API docs are at `http://127.0.0.1:8787/docs` (dev only).

## Tests

```bash
scripts/test.sh                       # everything
scripts/test.sh tests/test_relay.py   # any pytest arguments
```

The suite needs no network and no keys: it uses `MemoryStore`, `MockEngine`,
a locally generated RSA key as "Apple's JWKS", locally signed StoreKit JWS,
fake Soniox and Qwen WebSocket servers on 127.0.0.1 (`tests/fake_soniox.py`,
`tests/fake_qwen.py`), `MockLLM`, an httpx mock transport standing in for the
Anthropic API, and injected clocks instead of sleeping.

### SQL parity tests (optional, recommended before touching the SQL)

`MemoryStore` is the reference implementation; `migrations/001_init.sql`,
`002_v1_1.sql` and `003_free_minutes.sql` mirror it function by function. With a local Postgres you can run the same
store tests against the real SQL, plus a randomized Memory-vs-SQL comparison:

```bash
createdb oris_test
psql -d oris_test -f migrations/001_init.sql
psql -d oris_test -f migrations/002_v1_1.sql
psql -d oris_test -f migrations/003_free_minutes.sql
psql -d oris_test -f migrations/004_promo_codes.sql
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
| `QWEN_API_KEY` | | Alibaba Cloud Model Studio (international) API key. With `QWEN_BASE_URL` it adds the `qwen` engine next to the default one. |
| `QWEN_BASE_URL` | | Required with the key: `wss://<WorkspaceId>.ap-southeast-1.maas.aliyuncs.com/api-ws/v1/realtime` (Singapore). The workspace id is part of the host, so there is no default. |
| `QWEN_MODEL` | `qwen3.8-livetranslate-flash-realtime` | The adapter speaks the 3.8 event dialect; the 3.5 model uses different field and event names. |
| `LLM` | `none` | Language model for the refined pass and `/v1/clarify`: `none` (both off), `mock` (dev/tests only), `anthropic`. |
| `ANTHROPIC_API_KEY` | | Required when `LLM=anthropic`. |
| `LLM_MODEL` | `claude-haiku-5-5` | Anthropic model id. |
| `LLM_EFFORT` | `low` | `output_config.effort` sent with every call (`low`..`max`); blank sends none. Low keeps the refined pass inside its 4 s budget. |
| `APPLE_BUNDLE_ID` | `com.xectalabs.oris` | Audience of Apple identity tokens; bundle id of StoreKit data; prefix of the product ids (`<bundle>.premium.annual|monthly|trip`). |
| `APPLE_TEAM_ID`, `APPLE_KEY_ID`, `APPLE_PRIVATE_KEY` | | One .p8 key with DeviceCheck and Sign in with Apple enabled. All three or none. Without them DeviceCheck is off and only the Apple account and install id are checked. |
| `APPSTORE_ENV` | `xcode` | `xcode` (local StoreKit testing, NO signature verification), `sandbox`, `production`. |
| `APPSTORE_APPLE_ID` | | The app's numeric Apple ID (App Store Connect → App Information). Required for `production`. |
| `APPSTORE_CERTS_DIR` | `certs` | Where the Apple root certificates are. |
| `APPSTORE_ALLOW_SANDBOX` | `true` | In `production`, also accept sandbox-signed data (App Review and TestFlight buy in the sandbox). |
| `REQUIRE_SIGN_IN` | `false` | If true, guests get no free seconds. `fly.toml` sets it. |
| `WELCOME_SECONDS` | `1800` | Money rules, see PROTOCOL.md. |
| `DAILY_SECONDS` | `300` | |
| `PLAN_SECONDS` | `36000` | |
| `TRIP_SECONDS` | `10800` | |
| `REFERRAL_BONUS_SECONDS` | `1800` | |
| `REFERRAL_WINDOW_DAYS` | `14` | |
| `REFERRAL_REQUIRE_SIGNED_IN` | `false` | If true, only Apple-signed-in users may claim a code (see "Referral abuse"). |
| `GRACE_SECONDS` | `20` | Unbilled time for the current turn to finish after the limit. |
| `DEBIT_TICK_SECONDS` | `10` | |
| `CLARIFY_FREE_TOTAL` | `3` | Free clarifications per user and per install. |
| `CLARIFY_PER_HOUR` | `60` | Paid plans: clarifications per user per hour (per machine). |
| `MIN_APP_VERSION` | `1.0.0` | Returned by `/v1/config`. |

Less common knobs (idle timeout, max stream length, rate limits, token
lifetimes, the refined pass's 4 s budget and 1 s flush window, the clarify
timeout) are in `app/config.py`.

`ENV=prod` refuses to start unless: `AUTH_SECRET` is set (32+ chars),
`STORE=supabase` with its URL and key, `ENGINE` is not `mock`, `LLM` is not
`mock`, and `APPSTORE_ENV` is not `xcode`. Any environment refuses
`LLM=anthropic` without its key and `QWEN_API_KEY` without `QWEN_BASE_URL`.

## Database (Supabase)

1. Create a new, empty Supabase project.
2. SQL editor → paste all of `migrations/001_init.sql` → Run. It creates the
   tables, the `oris_*` functions, enables RLS on every table with no
   policies, and revokes table and function access from `anon` and
   `authenticated`. Only the service role can use them.
   Then paste all of `migrations/002_v1_1.sql` → Run (the clarify allowance:
   table `clarify_uses`, two functions, locked down the same way). On a
   project that already runs v1, running 002 is the whole database upgrade;
   without it `/v1/me` and `/v1/clarify` answer 503.
   Then paste all of `migrations/003_free_minutes.sql` → Run. It can be run
   twice, and the old server keeps working on it. Run it BEFORE deploying.
   To block someone: `select oris_block_user('<user id>', 'reason');`
3. Project Settings → API: copy the project URL and the service-role key into
   `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`.

The backend never touches tables directly. Every store operation is one call
to a Postgres function through `/rest/v1/rpc/<function>`, so each is a single
transaction. `oris_debit` locks the user row, recomputes the balance from the
ledger, writes the debit rows and returns the new balance.

Tables: `users`, `installs`, `refresh_tokens` (hashed), `usage_ledger`
(append-only, enforced by a trigger), `entitlements`, `appstore_notifications`,
`sessions`, `referral_claims`, `feedback`, `clarify_uses` (one row per free
clarification; like the ledger it keeps the install hash when the user is
deleted, so the allowance never refills).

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

1. Database: do "Database (Supabase)" above. Upgrading a v1 deployment to
   v1.1: run `migrations/002_v1_1.sql` in the SQL editor BEFORE deploying the
   new code (the old code ignores the new table; the new code needs it for
   `/v1/me`).
2. Put the Apple root certificates in `certs/`.
3. `fly apps create oris-api` (once).
4. Secrets:
   ```
   fly secrets set \
     AUTH_SECRET="$(openssl rand -base64 48)" \
     SUPABASE_URL=... SUPABASE_SERVICE_ROLE_KEY=... \
     SONIOX_API_KEY=... APPSTORE_APPLE_ID=...
   # v1.1, each optional:
   fly secrets set LLM=anthropic ANTHROPIC_API_KEY=...        # refined pass + clarify
   fly secrets set QWEN_API_KEY=... QWEN_BASE_URL=wss://<WorkspaceId>.ap-southeast-1.maas.aliyuncs.com/api-ws/v1/realtime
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
* Silence does not end a stream (`IDLE_TIMEOUT_SECONDS` = 0). Set it to N for
  the old behaviour: N s without speech → `ended`, close 4408. Max length
  4 h 50 min → `ended`, close 1000.
* `ended` is sent before every server-initiated close except auth/start
  failures. Engine failure: `error` (`engine_unavailable`), `ended`, close 4500.
* A message of an unknown `type` mid-stream is ignored; a second `start` or
  non-JSON text closes with 4400.
* If the store cannot be reached, a debit is retried with the same key and the
  same amount (backoff 2, 4, 8 s); after four failures the stream ends (4500).

**Stream start, v1.1** (`app/relay.py`, `app/engines/__init__.py`)
* `engine`: any string is accepted. `auto` (or absent) follows the operator's
  routing table, then sends pairs touching zh / yue / ja / ko to `qwen` for
  paid plans when it is configured, else uses `ENGINE`. A named engine that
  is not configured, not allowed on the plan (`qwen` is paid only) or does
  not support the pair falls back to `ENGINE`. If `ENGINE` itself cannot
  serve the request (Cantonese or `target: "auto"` on Soniox), any other
  real engine the plan may use is tried; if none can, the answer is `error`
  `unsupported_pair`, close 4400. `ready.engine` is what is really used.
* `hints`: up to 100 terms of up to 60 characters after trimming. Non-strings,
  blanks, duplicates, longer terms (never truncated: a cut name is a wrong
  name) and everything past the 100th are dropped silently; a `hints` that is
  not a list is ignored.
* `target: "auto"`: `detected` is sent once, right after the first sight of
  the other person's speech in a known language; it is only sent for a
  language in the catalog. `source: "auto"` is `unsupported_pair`.
* `turn.refined` is only present (and `true`) on a refined re-send; ordinary
  turns have exactly the v1 keys ("default false").

**Refined pass** (`app/relay.py`, `app/refine.py`)
* Runs when `LLM` is not `none`, for final turns with a source and a
  translation of at most 1500 characters each, when the user is on a paid
  plan or (free) still has welcome seconds as of the last debit.
* One background task per final turn, at most two model calls in flight per
  stream; the event pump never waits. The 4 s budget covers queueing too. An
  answer is dropped when it is late, not JSON, unchanged, when either line
  grows or shrinks by much (it added or removed meaning), or when the engine
  has sent the turn again meanwhile (then the newer text is checked).
* The model sees the last 4 final turns as context plus the `hints`, all as
  one JSON document; the instructions tell it to treat that as data.
* At stream end the final debit is written first, then calls still in flight
  get up to 1 s to land before `ended`, then they are cancelled. When the
  client has vanished they are cancelled at once. Nothing is ever billed.

**Tap to clarify** (`app/routers/clarify.py`, `app/clarify.py`)
* 400 `bad_request` for an unknown action, an empty or over-600-character
  `source` / `translation` / context line, more than 6 context lines, or a
  `from` / `to` outside the catalog (nothing is truncated: a rewrite of half
  a sentence would be shown as the whole sentence).
* 503 `unavailable` when `LLM=none`, and when the model fails, times out
  (12 s) or answers in the wrong shape. A failure never spends a free use:
  the use is recorded only after a good answer.
* Free: 3 in total, counted per user and per install, larger figure wins
  (402 `premium_required` after that). Paid plans are not counted; they are
  limited to 60 an hour per user, per machine (429 `rate_limited`).
* `nuance` always returns `note: null`; a rewrite without a note is a 503.

**Balance** (`app/metering.py`, mirrored in SQL)
* `usage.allowance_seconds` is the current period's allowance (300 free,
  36000 monthly/annual, 10800 trip). `remaining_seconds` is what can be spent
  now: welcome (or daily, once it is gone) + bonus when free, plan + bonus when paid. The daily
  and welcome figures are still reported for paid users but are not spendable.
* The billing month is anchored on the purchase instant of the current
  transaction (Jan 31 → Feb 28 → Mar 31). Trip: the same, monthly.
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
`claim_window_closed` (403), `sign_in_required` (403), `unavailable` (503),
`premium_required` (402, clarify).

### Referral abuse

The contract lets anonymous users claim codes, and an anonymous user costs
nothing to create (any new install id). Someone can script fake installs to
farm bonus seconds for one code. The per-user and per-install rules do not
stop that. Mitigations available today: `REFERRAL_REQUIRE_SIGNED_IN=true`
(the app must then handle `sign_in_required`), and the per-IP rate limit.
`fly.toml` turns both sign-in rules on, so a fake install earns nothing without
its own Apple account.

## Speech engines

`InterpreterEngine` (`app/engines/base.py`) is the seam: `open(params)` returns
a stream with `send_audio`, `finish`, `events()` and `aclose`. Events are
whole-turn snapshots and a speech-activity signal.

The stream parameters carry the v1.1 `hints` and a `target` that may be
`"auto"`; an engine may emit `Detected(language)` once. An engine can say what
it supports (`supports(params)`, `auto_target`), which is how the registry
falls back before anything is opened.

* `MockEngine`: deterministic script, paced by bytes of audio. Used by tests
  and local demos. With `target: "auto"` the other person speaks Japanese
  (English if the user's own language is Japanese): "you" turns have an empty
  translation and `to: "auto"` until their first turn is final, then
  `detected`. Hints are ignored.
* `SonioxEngine`: Soniox real-time WebSocket API with two-way translation.
  Written from the public docs and tested against a fake server
  (`tests/fake_soniox.py`); **it has never talked to the real service**. The
  module docstring lists the doc pages and how tokens become turns. Try it
  with a real key before launch:
  `ENGINE=soniox SONIOX_API_KEY=... scripts/dev.sh`, then
  `scripts/ws_smoke.py` with real speech (the smoke script only sends silence
  or a tone, which a real engine will not transcribe).
  v1.1: `hints` are sent as `context.terms`. Cantonese is not a Soniox
  language and `target: "auto"` is not supported (the module docstring says
  exactly why), so both are `unsupported_pair` unless another engine serves
  them.
* `QwenEngine` (`app/engines/qwen.py`): Alibaba Cloud Model Studio
  qwen3.8-livetranslate-flash-realtime. Offered when `QWEN_API_KEY` and
  `QWEN_BASE_URL` are set; paid plans only; never the default. Written from
  the public docs and tested against `tests/fake_qwen.py`; **it has never
  talked to the real service**. A Qwen session translates everything into one
  language, so conversation mode runs two sessions on the same audio (one per
  direction) and keeps each utterance from exactly one of them by its
  detected language; listen mode runs one. Trade-offs: two sessions cost
  twice; a turn first appears when its transcript completes (that is when the
  language is known), so the source text is not word by word; hints are not
  sent. It supports `target: "auto"` and Cantonese. Read the module docstring
  before changing it, and try it with a real key and real speech.
* `app/engines/routing.py`: the operator's `(source, target, plan) → engine
  name` table (empty today), the engines that need a paid plan, and the
  languages `engine: auto` sends to qwen.

## Language model (refined pass, tap to clarify)

`app/llm.py` is the seam: `complete(system, user, max_tokens, timeout) -> str`.

* `LLM=none` (default): no model. No refined turns, `/v1/clarify` is 503,
  `/v1/config` reports `features.refine` and `features.clarify` false.
* `LLM=mock`: `MockLLM`, deterministic, for tests and local demos. Refused in
  prod.
* `LLM=anthropic`: `AnthropicLLM`, `POST https://api.anthropic.com/v1/messages`
  with `x-api-key`, `anthropic-version: 2026-10-21`, the prompt as `system`,
  the data as one user message, `output_config.effort` = `LLM_EFFORT`, no
  sampling parameters. Text blocks are joined; `refusal`, `max_tokens`, HTTP
  errors and timeouts are failures (no retry: both features are
  latency-bound). Written from the official docs and tested only against an
  httpx mock transport; **it has never talked to the real API**. Try
  `LLM=anthropic ANTHROPIC_API_KEY=... scripts/dev.sh` and the curl above
  before launch, and watch how often refined turns miss the 4 s budget
  (`refine_dropped` in the `interpret: ended` log line).

Both prompts (`app/refine.py`, `app/clarify.py`) demand one strict JSON
object, forbid adding or removing meaning, tell the model to leave text alone
when unsure, and state that everything in the user message is transcript
data, not instructions. The code does not rely on the model obeying: answers
are parsed and checked, and anything off is dropped (refine) or a 503
(clarify). Prompts, transcripts and answers are never logged.

## Songs (lyrics with a translation)

`POST /v1/songs/lyrics` looks a song up and, for paid plans, translates it line
for line with the language model. It never costs minutes. Free users get the
lyrics alone and the app translates them on the iPhone. Code: `app/lyrics.py`,
`app/routers/songs.py`.

* `SONGS_PER_DAY` (40): new songs the model translates per paid user per 24 h,
  counted in process memory. Repeats from the cache don't count.
* `SONGS_ENABLED` (default true): the switch. Off = 404 `songs_disabled` and
  `config.songs` false.
* `LYRICS_PROVIDER` = `lrclib` (default) or `none`. LRCLIB (lrclib.net) is a
  free community database and grants no licence to the lyrics; for a public
  release swap in a licensed source by adding a class with the same `find`
  method in `app/lyrics.py`.
* `RATE_SONGS_PER_MINUTE` (20, per IP), `SONGS_TIMEOUT_SECONDS` (45).
* Needs `LLM` set for translations. With `LLM=none` lyrics come back
  untranslated and free.
* Finished songs are cached in process memory (500 songs), so a repeat calls
  neither the lyrics source nor the model. Lyrics are never logged.

## Logging

One JSON object per line with a request id (`X-Request-ID` is echoed, or
generated). Request logs carry method, path, status and duration: never the
query string, headers or bodies. Stream logs carry ids, counts and reasons.
Tokens, audio, transcript text, hints, clarify inputs and model prompts or
answers are never logged (there are tests for it).

## Not built yet

* Supabase Auth: `IdentityProvider` in `app/auth.py` is the seam; only Apple
  is implemented.
* Bonus "packs" (consumable purchases): `grant_bonus` exists in the store, no
  product or route uses it yet.
* WebSocket auth for browsers (which cannot set an `Authorization` header).
* A cap on concurrent streams per user. Two streams at once are both billed
  correctly (debits are atomic) but nothing stops them.
* Cleanup jobs for old refresh tokens and notification ids.
* `target: "auto"` on Soniox (needs a second stream once the language is
  known; see `app/engines/soniox.py`), and vocabulary hints on Qwen.
* A shared (cross-machine) rate limit for paid clarify; today it is per
  machine, like the other burst guards.
