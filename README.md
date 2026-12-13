# Oris — a live interpreter in your pocket

Oris is an iOS app that interprets a face-to-face conversation between two languages in real time. Two people talk; each one hears and reads the other in their own language. It also translates the lyrics of the song playing around you, line by line, in sync.

Built solo, end to end: native iOS client, real-time streaming backend, AI translation pipeline, subscriptions, and App Store release.

<p align="center">
  <img src="docs/screenshots/home.png" width="200" alt="Home: choose the two languages" />
  <img src="docs/screenshots/live.png" width="200" alt="A live English–Japanese conversation" />
  <img src="docs/screenshots/songs.png" width="200" alt="Songs: synced lyrics with translation" />
</p>
<p align="center">
  <img src="docs/screenshots/plans.png" width="200" alt="Premium plans" />
  <img src="docs/screenshots/profile.png" width="200" alt="Profile and settings" />
  <img src="docs/screenshots/home-dark.png" width="200" alt="Home in dark mode" />
</p>

## What it does

- **Live conversation.** Streams microphone audio to the server, which returns partial and final transcripts plus translations as each person speaks. It detects who is talking from the language they speak, so nobody has to press a button to take turns.
- **Context-aware second pass.** When a sentence is final, a large language model re-reads it against the recent conversation. It fixes misheard words, word sense, pronouns and formality, idioms and numbers before the line settles.
- **Just listen mode.** One-way translation for a tour guide, a lecture or an announcement.
- **Songs.** ShazamKit recognises the song, the server fetches time-synced lyrics, and the app highlights and translates each line as it is sung. It uses Apple's on-device Translation framework, or the server's AI translation for Premium users.
- **Tap to clarify.** Tap any line to get its nuance explained or rephrase it more politely or more casually.
- **Live Activity and Dynamic Island captions** keep the latest line on screen while the phone is locked.
- **Offline fallback.** Uses Apple's on-device speech recognition and translation when the user chooses to keep everything on the phone.
- **Subscriptions and metering.** StoreKit 2 plans, free daily minutes, server-side minute accounting, referrals and promo codes.

## Architecture

```
iPhone (SwiftUI)                         Server (FastAPI on Fly.io)                 Providers
────────────────                         ──────────────────────────                 ─────────
AVAudioEngine ── 16 kHz PCM ──▶ WebSocket relay ──▶ streaming speech AI
  mic capture                    │  auth, metering, rate limits                   (recognition +
                                 │◀── partial / final tokens ──────────────────    translation)
SwiftUI live transcript ◀── JSON events ──┤
                                 └─▶ refine pass (LLM, conversation context)
StoreKit 2 ── signed JWS ──▶ App Store Server API verification
ShazamKit ── song id ──▶ lyrics + AI translation (cached)
                                 │
                                 ▼
                         Postgres (Supabase): users, minutes ledger,
                         sessions, referrals, promo codes
```

## Tech

**iOS app** — Swift 6 with strict concurrency (MainActor default isolation, actors, `async/await`, `AsyncStream`), SwiftUI with iOS 26 Liquid Glass, Observation, AVFoundation / AVAudioEngine, Speech, the Translation framework, NaturalLanguage, ShazamKit, MediaPlayer, ActivityKit and WidgetKit (Live Activities, Dynamic Island), StoreKit 2, Sign in with Apple, DeviceCheck, CryptoKit, Keychain. The project is generated with XcodeGen.

**Backend** — Python 3.11, FastAPI, asyncio WebSockets, Pydantic settings, a pluggable engine layer (streaming speech and translation providers behind one interface), Anthropic Claude for the context-aware refine pass and song translation, App Store Server API and Server Notifications V2 (JWS chain verification), JWT auth, per-user rate limiting, Postgres / Supabase with SQL migrations and RPC functions. Deployed in Docker on Fly.io.

**Quality** — 299 pytest tests run against fake provider WebSocket servers, a fake Apple JWKS and locally signed StoreKit transactions, so the whole flow is tested offline. A wire protocol spec lives in [`backend/PROTOCOL.md`](backend/PROTOCOL.md).

## Repository layout

```
Oris/            iOS app (Features/, Services/, DesignSystem/, Models/)
OrisCaptions/    Live Activity / Dynamic Island widget extension
Shared/          Code shared by the app and the extension
backend/         FastAPI server, tests, SQL migrations, Fly.io config
Design/          Icons and design assets
project.yml      XcodeGen project definition
```

## Running it

```bash
# iOS
brew install xcodegen
xcodegen generate
open Oris.xcodeproj

# Server
cd backend
cp .env.example .env      # fill in your own keys
scripts/test.sh -q        # run the test suite
scripts/dev.sh            # local server on :8787 (the simulator build points here)
```

Secrets are never committed. Use `.env.example` for the list of variables and `backend/README.md` for setup.

## Status

In final preparation for App Store release.
