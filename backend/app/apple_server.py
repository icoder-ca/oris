"""Apple's two server APIs that Oris needs, behind one developer key.

DeviceCheck
    Apple keeps two bits for every physical iPhone and our team. They survive
    deleting the app, erasing the phone and switching Apple accounts, and only
    a genuine Oris build on a genuine iPhone can produce the token that reads
    them. That is what the one-time free minutes hang on:

        bit 0  this iPhone has had its welcome minutes
        bit 1  this iPhone is blocked from free minutes

Sign in with Apple
    The authorization code is exchanged for a refresh token at sign-in, kept
    only so deleting an account can also revoke Oris at Apple (App Review
    guideline 5.1.1).

The rule in `settle_install`: Apple being down never costs an honest person
their minutes (nothing is recorded, and the next check settles it), but a
missing or fake token does. Anyone can leave a token out of a request.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Optional

import httpx
import jwt

from .store.base import Store

log = logging.getLogger("oris.apple")

# Development-signed builds (Xcode onto a phone) live on the second host.
# Only our own team can sign one, so accepting both opens nothing up.
DEVICECHECK_HOSTS = (
    "https://api.devicecheck.apple.com",
    "https://api.development.devicecheck.apple.com",
)
APPLE_ID = "https://appleid.apple.com"

# install_access states
GRANTED = "granted"
SPENT = "spent"
UNVERIFIED = "unverified"
BLOCKED = "blocked"


class AppleUnavailable(Exception):
    """Apple could not answer, or refused our key. Says nothing about the device."""


class InvalidDeviceToken(Exception):
    """Apple looked at the token and it is not from a genuine Oris install."""


@dataclass(frozen=True)
class DeviceBits:
    host: str
    trial_used: bool
    blocked: bool


class AppleServer:
    def __init__(
        self,
        team_id: str,
        key_id: str,
        private_key: str,
        bundle_id: str,
        *,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._team_id = team_id
        self._key_id = key_id
        self._key = private_key.replace("\\n", "\n")
        self._bundle_id = bundle_id
        self._http = httpx.AsyncClient(timeout=5.0, transport=transport)
        # Read-then-set is two calls, so checks are taken one at a time: two
        # accounts signing in at once on one iPhone cannot both find bit 0 clear.
        self._lock = asyncio.Lock()

    def _jwt(self, **claims: object) -> str:
        now = int(time.time())
        return jwt.encode(
            {"iss": self._team_id, "iat": now, "exp": now + 1200, **claims},
            self._key,
            algorithm="ES256",
            headers={"kid": self._key_id},
        )

    # ------------------------------------------------------------- DeviceCheck

    async def _device_call(self, host: str, path: str, token: str, **body: object) -> httpx.Response:
        try:
            resp = await self._http.post(
                host + path,
                headers={"Authorization": f"Bearer {self._jwt()}"},
                json={
                    "device_token": token,
                    "transaction_id": str(uuid.uuid4()),
                    "timestamp": int(time.time() * 1000),
                    **body,
                },
            )
        except httpx.HTTPError as exc:
            raise AppleUnavailable(type(exc).__name__) from exc
        if resp.status_code not in (200, 400):
            raise AppleUnavailable(f"http {resp.status_code}")
        return resp

    async def read_bits(self, token: str) -> DeviceBits:
        for host in DEVICECHECK_HOSTS:
            resp = await self._device_call(host, "/v1/query_two_bits", token)
            if resp.status_code == 400:
                continue  # not a token of this environment
            try:
                data = resp.json()
            except ValueError:
                data = {}  # "Failed to find bit state": never set, so both clear
            if not isinstance(data, dict):
                data = {}
            return DeviceBits(host, bool(data.get("bit0")), bool(data.get("bit1")))
        raise InvalidDeviceToken

    async def write_bits(self, token: str, host: str, *, trial_used: bool, blocked: bool) -> None:
        resp = await self._device_call(
            host, "/v1/update_two_bits", token, bit0=trial_used, bit1=blocked
        )
        if resp.status_code != 200:
            raise AppleUnavailable(f"update refused: http {resp.status_code}")

    async def settle_install(
        self, store: Store, install_hash: str, subject_hash: str, token: Optional[str]
    ) -> None:
        """Decide once per install whether it gets the welcome minutes."""
        async with self._lock:
            state = await store.install_access(install_hash)
            if state in (GRANTED, SPENT):
                return
            try:
                if not token:
                    raise InvalidDeviceToken
                bits = await self.read_bits(token)
                if state == BLOCKED:
                    # Make the block outlive this install: an erased iPhone
                    # comes back as a new install, with the same two bits.
                    if not bits.blocked:
                        await self.write_bits(token, bits.host, trial_used=True, blocked=True)
                    return
                if bits.blocked:
                    verdict = BLOCKED
                elif not bits.trial_used:
                    await self.write_bits(token, bits.host, trial_used=True, blocked=False)
                    verdict = GRANTED
                elif await store.subject_had_trial(subject_hash):
                    # Their own erased iPhone: they keep whatever was left.
                    verdict = GRANTED
                else:
                    verdict = SPENT
            except InvalidDeviceToken:
                if state is not None:
                    return
                verdict = UNVERIFIED
            except AppleUnavailable as exc:
                log.error("device check unavailable", extra={"reason": str(exc)})
                return
            await store.set_install_access(install_hash, verdict, subject_hash)
            log.info("device check", extra={"verdict": verdict})

    # ------------------------------------------------------ Sign in with Apple

    async def _id_call(self, path: str, **form: str) -> httpx.Response:
        try:
            return await self._http.post(
                APPLE_ID + path,
                data={
                    "client_id": self._bundle_id,
                    "client_secret": self._jwt(sub=self._bundle_id, aud=APPLE_ID),
                    **form,
                },
            )
        except httpx.HTTPError as exc:
            raise AppleUnavailable(type(exc).__name__) from exc

    async def exchange_code(self, code: str) -> Optional[str]:
        """The refresh token for a sign-in, or None. Never fails the sign-in."""
        try:
            resp = await self._id_call("/auth/token", grant_type="authorization_code", code=code)
            token = resp.json().get("refresh_token") if resp.status_code == 200 else None
        except (AppleUnavailable, ValueError):
            return None
        return token if isinstance(token, str) else None

    async def revoke(self, refresh_token: str) -> bool:
        try:
            resp = await self._id_call(
                "/auth/revoke", token=refresh_token, token_type_hint="refresh_token"
            )
        except AppleUnavailable:
            return False
        return resp.status_code == 200

    async def aclose(self) -> None:
        await self._http.aclose()
