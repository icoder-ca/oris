"""Our own tokens, device auth, refresh rotation, and Sign in with Apple
verified against a locally generated JWKS (no network)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta
from typing import Any, Optional

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth import AppleIdentityProvider, AuthError, TokenService
from app.models import hash_install, hash_token
from app.ratelimit import RateLimiter

from .conftest import SECRET, sign_in

BUNDLE = "com.xectalabs.oris"
RAW_NONCE = "raw-nonce-from-the-app"


class FakeApple:
    """A stand-in for appleid.apple.com: one RSA key, a JWKS, and token minting."""

    def __init__(self, kid: str = "test-kid-1") -> None:
        self.kid = kid
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.fetches = 0

    def jwks(self) -> dict[str, Any]:
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        jwk.update({"kid": self.kid, "use": "sig", "alg": "RS256"})
        return {"keys": [jwk]}

    async def fetch(self) -> dict[str, Any]:
        self.fetches += 1
        return self.jwks()

    def token(self, now, *, sub="001234.abcd.5678", aud=BUNDLE, nonce: Optional[str] = RAW_NONCE,
              ttl=600, iss="https://appleid.apple.com", email="ada@privaterelay.appleid.com",
              key=None, kid=None, alg="RS256") -> str:
        claims: dict[str, Any] = {
            "iss": iss, "aud": aud, "sub": sub,
            "iat": int(now.timestamp()), "exp": int(now.timestamp()) + ttl,
            "email": email, "email_verified": True,
        }
        if nonce is not None:
            claims["nonce"] = hashlib.sha256(nonce.encode()).hexdigest()
        return jwt.encode(claims, key or self.key, algorithm=alg, headers={"kid": kid or self.kid})


@pytest.fixture(scope="module")
def apple() -> FakeApple:
    return FakeApple()


@pytest.fixture
def aenv(make_app, apple):
    return make_app(apple_jwks_fetcher=apple.fetch)


# ---------------------------------------------------------------- device auth


def test_device_auth_creates_one_stable_anonymous_user_per_install(env):
    first = sign_in(env.client)
    again = sign_in(env.client, first.install_id)
    other = sign_in(env.client)
    assert first.user_id == again.user_id != other.user_id
    assert first.body["user"] == {"id": first.user_id, "is_anonymous": True}
    assert first.body["expires_in"] == 3600
    assert set(first.body) == {"access_token", "refresh_token", "expires_in", "user"}
    me = env.client.get("/v1/me", headers=first.headers)
    assert me.status_code == 200 and me.json()["user"]["id"] == first.user_id


def test_device_auth_validates_input(env):
    assert env.client.post("/v1/auth/device", json={"install_id": "not-a-uuid"}).status_code == 400
    resp = env.client.post("/v1/auth/device", json={})
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "bad_request"


def test_install_id_and_refresh_token_are_only_stored_hashed(env):
    session = sign_in(env.client)
    assert session.install_id not in repr(env.store.installs)
    assert hash_install(session.install_id) in env.store.installs
    assert session.refresh_token not in repr(env.store.refresh_tokens)
    assert hash_token(session.refresh_token) in env.store.refresh_tokens


def test_requests_without_a_valid_token_are_rejected(env):
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}):
        resp = env.client.get("/v1/me", headers=headers)
        assert resp.status_code == 401
        assert resp.json() == {"error": {"code": "unauthorized", "message": "Missing or invalid access token."}}


def test_expired_access_token_is_rejected(env, clock):
    session = sign_in(env.client)
    clock.advance(seconds=3599)
    assert env.client.get("/v1/me", headers=session.headers).status_code == 200
    clock.advance(seconds=1)
    assert env.client.get("/v1/me", headers=session.headers).status_code == 401


def test_tokens_signed_with_another_key_or_wrong_type_are_rejected(env, clock):
    session = sign_in(env.client)
    claims = jwt.decode(session.access_token, SECRET, algorithms=["HS256"], options={"verify_exp": False})
    forged = jwt.encode(claims, "another-secret-" + "y" * 40, algorithm="HS256")
    assert env.client.get("/v1/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    wrong_type = jwt.encode({**claims, "typ": "refresh"}, SECRET, algorithm="HS256")
    assert env.client.get("/v1/me", headers={"Authorization": f"Bearer {wrong_type}"}).status_code == 401
    unsigned = jwt.encode(claims, None, algorithm="none")
    assert env.client.get("/v1/me", headers={"Authorization": f"Bearer {unsigned}"}).status_code == 401


# ------------------------------------------------------------------- refresh


def test_refresh_rotates_and_old_token_reuse_revokes_the_family(env):
    session = sign_in(env.client)
    r1 = env.client.post("/v1/auth/refresh", json={"refresh_token": session.refresh_token})
    assert r1.status_code == 200
    pair1 = r1.json()
    assert pair1["refresh_token"] != session.refresh_token
    assert pair1["user"]["id"] == session.user_id
    assert env.client.get("/v1/me", headers={"Authorization": f"Bearer {pair1['access_token']}"}).status_code == 200

    r2 = env.client.post("/v1/auth/refresh", json={"refresh_token": pair1["refresh_token"]})
    assert r2.status_code == 200
    # the first token was already used: replaying it is theft or a bug
    replay = env.client.post("/v1/auth/refresh", json={"refresh_token": session.refresh_token})
    assert replay.status_code == 401 and replay.json()["error"]["code"] == "unauthorized"
    # ... and it takes the newest token of that family down with it
    newest = env.client.post("/v1/auth/refresh", json={"refresh_token": r2.json()["refresh_token"]})
    assert newest.status_code == 401
    # a separate sign-in on the same install is a different family and still works
    other = sign_in(env.client, session.install_id)
    assert env.client.post("/v1/auth/refresh", json={"refresh_token": other.refresh_token}).status_code == 200


def test_refresh_with_unknown_or_expired_token(env, clock):
    session = sign_in(env.client)
    assert env.client.post("/v1/auth/refresh", json={"refresh_token": "made-up"}).status_code == 401
    clock.advance(days=60, seconds=1)
    assert env.client.post("/v1/auth/refresh", json={"refresh_token": session.refresh_token}).status_code == 401


def test_signout_revokes_the_refresh_family(env):
    session = sign_in(env.client)
    assert env.client.post("/v1/auth/signout").status_code == 401
    resp = env.client.post("/v1/auth/signout", headers=session.headers)
    assert resp.status_code == 204 and resp.content == b""
    assert env.client.post("/v1/auth/refresh", json={"refresh_token": session.refresh_token}).status_code == 401


def test_auth_routes_are_rate_limited_per_client(make_app):
    env = make_app(rate_auth_per_minute=3)
    codes = [
        env.client.post("/v1/auth/device", json={"install_id": str(uuid.uuid4())}).status_code
        for _ in range(5)
    ]
    assert codes == [200, 200, 200, 429, 429]
    limited = env.client.post("/v1/auth/refresh", json={"refresh_token": "x"})
    assert limited.status_code == 429 and limited.json()["error"]["code"] == "rate_limited"
    assert env.client.get("/healthz").status_code == 200  # other routes are unaffected


def test_rate_limiter_window_slides():
    now = [0.0]
    limiter = RateLimiter(2, 60, lambda: now[0])
    assert [limiter.allow("ip"), limiter.allow("ip"), limiter.allow("ip")] == [True, True, False]
    assert limiter.allow("other") is True
    now[0] = 60.0
    assert limiter.allow("ip") is True


# ------------------------------------------------------- Sign in with Apple


def apple_body(apple: FakeApple, now, install_id: str, **token_kw: Any) -> dict:
    return {
        "identity_token": apple.token(now, **token_kw),
        "nonce": RAW_NONCE,
        "install_id": install_id,
        "name": "Ada Lovelace",
    }


def test_apple_sign_in_upgrades_the_install_anonymous_user(aenv, apple, clock):
    anon = sign_in(aenv.client)
    resp = aenv.client.post("/v1/auth/apple", json=apple_body(apple, clock(), anon.install_id))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["user"] == {
        "id": anon.user_id,  # upgraded in place
        "is_anonymous": False,
        "email": "ada@privaterelay.appleid.com",
        "name": "Ada Lovelace",
    }
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert aenv.client.get("/v1/me", headers=headers).json()["user"]["is_anonymous"] is False
    # device auth on that install now yields a different, anonymous user
    assert sign_in(aenv.client, anon.install_id).user_id != anon.user_id


def test_apple_sign_in_on_a_second_device_returns_the_same_user_and_merges(aenv, apple, clock):
    phone1 = sign_in(aenv.client)
    first = aenv.client.post("/v1/auth/apple", json=apple_body(apple, clock(), phone1.install_id)).json()
    phone2 = sign_in(aenv.client)
    session_id = str(uuid.uuid4())
    put = aenv.client.put(
        f"/v1/sessions/{session_id}",
        headers=phone2.headers,
        json={"id": session_id, "source": "en", "target": "es", "started_at": "2026-12-06T10:00:00Z",
              "seconds": 5, "title": "on phone 2", "turns": []},
    )
    assert put.status_code == 204
    second = aenv.client.post("/v1/auth/apple", json=apple_body(apple, clock(), phone2.install_id)).json()
    assert second["user"]["id"] == first["user"]["id"] == phone1.user_id
    headers = {"Authorization": f"Bearer {second['access_token']}"}
    assert [s["title"] for s in aenv.client.get("/v1/sessions", headers=headers).json()["sessions"]] == ["on phone 2"]
    # the merged anonymous user is gone: its token no longer works
    assert aenv.client.get("/v1/me", headers=phone2.headers).status_code == 401


@pytest.mark.parametrize(
    "token_kw",
    [
        {"aud": "com.someone.else"},
        {"nonce": "a-different-nonce"},
        {"nonce": None},
        {"ttl": -120},
        {"iss": "https://evil.example.com"},
        {"kid": "unknown-kid"},
    ],
    ids=["wrong-audience", "wrong-nonce", "missing-nonce", "expired", "wrong-issuer", "unknown-key"],
)
def test_apple_sign_in_rejects_bad_tokens(aenv, apple, clock, token_kw):
    install_id = str(uuid.uuid4())
    resp = aenv.client.post("/v1/auth/apple", json=apple_body(apple, clock(), install_id, **token_kw))
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "unauthorized"
    assert aenv.store.users == {}  # nothing was created


def test_apple_sign_in_rejects_a_token_signed_by_another_key(aenv, apple, clock):
    impostor = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    body = apple_body(apple, clock(), str(uuid.uuid4()), key=impostor)
    assert aenv.client.post("/v1/auth/apple", json=body).status_code == 401


def test_apple_sign_in_rejects_hs256_tokens_signed_with_the_public_key(aenv, apple, clock):
    """Algorithm confusion: the JWKS is public, so it must never work as an HMAC key."""
    claims = {"iss": "https://appleid.apple.com", "aud": BUNDLE, "sub": "x",
              "iat": int(clock().timestamp()), "exp": int(clock().timestamp()) + 600,
              "nonce": hashlib.sha256(RAW_NONCE.encode()).hexdigest()}
    forged = jwt.encode(claims, "x" * 48, algorithm="HS256", headers={"kid": apple.kid})
    body = {"identity_token": forged, "nonce": RAW_NONCE, "install_id": str(uuid.uuid4())}
    assert aenv.client.post("/v1/auth/apple", json=body).status_code == 401


async def test_apple_provider_checks_and_caches_keys(apple, clock):
    apple.fetches = 0
    provider = AppleIdentityProvider(BUNDLE, clock=clock, jwks_fetcher=apple.fetch)
    identity = await provider.verify(apple.token(clock()), nonce=RAW_NONCE)
    assert (identity.provider, identity.subject) == ("apple", "001234.abcd.5678")
    assert identity.email == "ada@privaterelay.appleid.com"
    await provider.verify(apple.token(clock()), nonce=RAW_NONCE)
    assert apple.fetches == 1  # cached
    with pytest.raises(AuthError, match="nonce"):
        await provider.verify(apple.token(clock()), nonce="other")
    with pytest.raises(AuthError, match="expired"):
        await provider.verify(apple.token(clock() - timedelta(hours=2)), nonce=RAW_NONCE)
    with pytest.raises(AuthError, match="audience"):
        await provider.verify(apple.token(clock(), aud="nope"), nonce=RAW_NONCE)
    # an unknown key id triggers at most one refetch per minute
    with pytest.raises(AuthError):
        await provider.verify(apple.token(clock(), kid="rotated"), nonce=RAW_NONCE)
    assert apple.fetches == 1
    clock.advance(seconds=61)
    with pytest.raises(AuthError):
        await provider.verify(apple.token(clock(), kid="rotated"), nonce=RAW_NONCE)
    assert apple.fetches == 2


async def test_apple_provider_fails_closed_when_keys_cannot_be_fetched(clock, apple):
    async def broken() -> dict:
        raise OSError("network down")

    provider = AppleIdentityProvider(BUNDLE, clock=clock, jwks_fetcher=broken)
    with pytest.raises(AuthError, match="Apple keys"):
        await provider.verify(apple.token(clock()), nonce=RAW_NONCE)


def test_apple_sign_in_is_503_not_401_when_apple_keys_are_unreachable(make_app, apple, clock):
    async def broken() -> dict:
        raise OSError("network down")

    env = make_app(apple_jwks_fetcher=broken)
    resp = env.client.post("/v1/auth/apple", json=apple_body(apple, clock(), str(uuid.uuid4())))
    assert resp.status_code == 503 and resp.json()["error"]["code"] == "unavailable"


def test_token_service_needs_a_secret(env):
    with pytest.raises(ValueError):
        TokenService("", env.store)
