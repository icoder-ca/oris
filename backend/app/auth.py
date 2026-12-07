"""Authentication.

Two halves:

* Our own session tokens (`TokenService`): a 1-hour HS256 access JWT plus an
  opaque refresh token that rotates on every use. Refresh tokens are stored
  hashed; presenting one that was already used revokes its whole family.

* External identity (`IdentityProvider`): turns a credential from a sign-in
  provider into a stable subject. `AppleIdentityProvider` verifies Sign in
  with Apple identity tokens against Apple's JWKS. A Supabase Auth provider
  can be added later by implementing the same two-member protocol; nothing
  else in the app knows which provider a user came from.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable, Optional, Protocol

import httpx
import jwt

from .config import APPLE_JWKS_URL
from .models import User, hash_token
from .store.base import Store

log = logging.getLogger("oris.auth")

ACCESS_ISSUER = "oris"
APPLE_ISSUER = "https://appleid.apple.com"
CLOCK_LEEWAY_SECONDS = 30


class AuthError(Exception):
    """Authentication failed. `reason` is safe to log; never shown verbatim to clients."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class AuthUnavailable(AuthError):
    """Verification could not be attempted (e.g. Apple's key server is unreachable)."""


# ======================================================================= our tokens


@dataclass(frozen=True)
class AccessClaims:
    user_id: str
    install_hash: str
    family_id: str
    expires_at: int


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int


class TokenService:
    def __init__(
        self,
        secret: str,
        store: Store,
        *,
        access_ttl_seconds: int = 3600,
        refresh_ttl_days: int = 60,
    ) -> None:
        if not secret:
            raise ValueError("auth secret is empty")
        self._secret = secret
        self._store = store
        self._access_ttl = access_ttl_seconds
        self._refresh_ttl = timedelta(days=refresh_ttl_days)

    # ---- access tokens

    def issue_access(self, user_id: str, install_hash: str, family_id: str) -> str:
        now = int(self._store.now().timestamp())
        return jwt.encode(
            {
                "iss": ACCESS_ISSUER,
                "typ": "access",
                "sub": user_id,
                "ih": install_hash,
                "fam": family_id,
                "iat": now,
                "exp": now + self._access_ttl,
            },
            self._secret,
            algorithm="HS256",
        )

    def verify_access(self, token: str) -> AccessClaims:
        try:
            claims = jwt.decode(
                token,
                self._secret,
                algorithms=["HS256"],
                issuer=ACCESS_ISSUER,
                # exp is checked below against the injected clock
                options={"verify_exp": False, "verify_iat": False, "require": ["exp", "sub", "iss"]},
            )
        except jwt.PyJWTError as exc:
            raise AuthError(f"invalid access token: {type(exc).__name__}") from exc
        if claims.get("typ") != "access":
            raise AuthError("not an access token")
        if int(claims["exp"]) <= int(self._store.now().timestamp()):
            raise AuthError("access token expired")
        install_hash, family_id = claims.get("ih"), claims.get("fam")
        if not isinstance(install_hash, str) or not isinstance(family_id, str):
            raise AuthError("access token is missing claims")
        return AccessClaims(str(claims["sub"]), install_hash, family_id, int(claims["exp"]))

    # ---- refresh tokens

    async def issue_pair(self, user: User, install_hash: str) -> TokenPair:
        """Start a new refresh family (a fresh sign-in)."""
        family_id = str(uuid.uuid4())
        refresh = secrets.token_urlsafe(32)
        await self._store.insert_refresh_token(
            token_hash=hash_token(refresh),
            user_id=user.id,
            install_hash=install_hash,
            family_id=family_id,
            expires_at=self._store.now() + self._refresh_ttl,
        )
        return TokenPair(self.issue_access(user.id, install_hash, family_id), refresh, self._access_ttl)

    async def refresh(self, refresh_token: str) -> tuple[TokenPair, User]:
        new_refresh = secrets.token_urlsafe(32)
        result = await self._store.rotate_refresh_token(
            old_hash=hash_token(refresh_token),
            new_hash=hash_token(new_refresh),
            new_expires_at=self._store.now() + self._refresh_ttl,
        )
        if result.status != "ok" or not (result.user_id and result.install_hash and result.family_id):
            if result.status == "reused":
                log.warning("refresh token reuse: family revoked")
            raise AuthError(f"refresh token {result.status}")
        user = await self._store.get_user(result.user_id)
        if user is None:
            raise AuthError("user no longer exists")
        access = self.issue_access(user.id, result.install_hash, result.family_id)
        return TokenPair(access, new_refresh, self._access_ttl), user

    async def sign_out(self, family_id: str) -> None:
        await self._store.revoke_refresh_family(family_id)


# ================================================================ external identity


@dataclass(frozen=True)
class ExternalIdentity:
    provider: str
    subject: str
    email: Optional[str] = None


class IdentityProvider(Protocol):
    """The seam for sign-in providers (Apple today; Supabase Auth could be next)."""

    name: str

    async def verify(self, credential: str, *, nonce: Optional[str] = None) -> ExternalIdentity:
        """Return the verified identity or raise AuthError."""


JwksFetcher = Callable[[], Awaitable[dict[str, Any]]]


async def fetch_apple_jwks() -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(APPLE_JWKS_URL)
        resp.raise_for_status()
        return resp.json()


class AppleIdentityProvider:
    """Verifies a Sign in with Apple identity token.

    Checks: RS256 signature with a key from Apple's JWKS, issuer, audience
    (= bundle id), expiry, and that the token's `nonce` claim equals the
    SHA-256 hex digest of the raw nonce the app sends us.
    """

    name = "apple"

    def __init__(
        self,
        bundle_id: str,
        *,
        clock: Callable[[], datetime],
        jwks_fetcher: JwksFetcher = fetch_apple_jwks,
        cache_seconds: int = 3600,
        min_refetch_seconds: int = 60,
    ) -> None:
        self._bundle_id = bundle_id
        self._clock = clock
        self._fetch = jwks_fetcher
        self._cache_seconds = cache_seconds
        self._min_refetch = min_refetch_seconds
        self._keys: dict[str, Any] = {}
        self._fetched_at: Optional[datetime] = None

    async def _load_keys(self) -> None:
        try:
            jwks = await self._fetch()
            keys = {}
            for jwk in jwks.get("keys", []):
                if jwk.get("kty") == "RSA" and jwk.get("kid"):
                    keys[jwk["kid"]] = jwt.PyJWK(jwk).key
        except Exception as exc:  # noqa: BLE001 - network, JSON, key parsing
            raise AuthUnavailable(f"could not load Apple keys: {type(exc).__name__}") from exc
        self._keys = keys
        self._fetched_at = self._clock()

    async def _key_for(self, kid: str) -> Any:
        now = self._clock()
        age = (now - self._fetched_at).total_seconds() if self._fetched_at else None
        if age is None or age > self._cache_seconds:
            await self._load_keys()
        elif kid not in self._keys and age > self._min_refetch:
            await self._load_keys()  # Apple rotated its keys
        key = self._keys.get(kid)
        if key is None:
            raise AuthError("unknown Apple signing key")
        return key

    async def verify(self, credential: str, *, nonce: Optional[str] = None) -> ExternalIdentity:
        if not nonce:
            raise AuthError("nonce required")
        try:
            header = jwt.get_unverified_header(credential)
        except jwt.PyJWTError as exc:
            raise AuthError("malformed identity token") from exc
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise AuthError("unexpected identity token header")
        key = await self._key_for(header["kid"])
        try:
            claims = jwt.decode(
                credential,
                key,
                algorithms=["RS256"],
                audience=self._bundle_id,
                issuer=APPLE_ISSUER,
                options={
                    "verify_exp": False,  # checked below against the injected clock
                    "verify_iat": False,
                    "require": ["exp", "iat", "sub", "aud", "iss"],
                },
            )
        except jwt.InvalidAudienceError as exc:
            raise AuthError("wrong audience") from exc
        except jwt.PyJWTError as exc:
            raise AuthError(f"invalid identity token: {type(exc).__name__}") from exc

        now = self._clock().timestamp()
        if float(claims["exp"]) + CLOCK_LEEWAY_SECONDS <= now:
            raise AuthError("identity token expired")
        expected = hashlib.sha256(nonce.encode()).hexdigest()
        if not hmac.compare_digest(str(claims.get("nonce", "")), expected):
            raise AuthError("nonce mismatch")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise AuthError("identity token has no subject")
        email = claims.get("email")
        return ExternalIdentity("apple", subject, email if isinstance(email, str) and email else None)
