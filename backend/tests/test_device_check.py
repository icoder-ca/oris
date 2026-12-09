"""One welcome per physical iPhone (DeviceCheck), and leaving properly.

`FakeAppleServer` stands in for Apple's DeviceCheck and Sign in with Apple
endpoints: two bits per phone, tokens that name the phone they came from.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, Optional
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.apple_server import AppleServer
from app.models import hash_install, hash_subject

from .conftest import drain, recv, send_audio, sign_in, start_message
from .test_auth import FakeApple, RAW_NONCE

KEY = ec.generate_private_key(ec.SECP256R1())
PEM = KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
).decode()


class FakeAppleServer:
    def __init__(self) -> None:
        self.bits: dict[str, tuple[bool, bool]] = {}
        self.down = False
        self.revoked: list[str] = []
        self.queries = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        if request.url.host == "appleid.apple.com":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            claims = jwt.decode(form["client_secret"], KEY.public_key(), algorithms=["ES256"],
                                audience="https://appleid.apple.com")
            assert (claims["iss"], claims["sub"], form["client_id"]) == ("TEAM", "com.xectalabs.oris", claims["sub"])
            if request.url.path == "/auth/token":
                if form["code"] != "good-code":
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(200, json={"refresh_token": "apple-refresh"})
            self.revoked.append(form["token"])
            return httpx.Response(200)
        jwt.decode(request.headers["authorization"].split()[1], KEY.public_key(), algorithms=["ES256"])
        body = json.loads(request.content)
        environment, _, phone = body["device_token"].partition(":")
        wanted = "dev" if "development" in request.url.host else "prod"
        if environment != wanted:
            return httpx.Response(400, text="Missing or incorrectly formatted device token payload")
        if request.url.path.endswith("query_two_bits"):
            self.queries += 1
            if phone not in self.bits:
                return httpx.Response(200, text="Failed to find bit state")
            bit0, bit1 = self.bits[phone]
            return httpx.Response(200, json={"bit0": bit0, "bit1": bit1, "last_update_time": "2026-12"})
        self.bits[phone] = (body["bit0"], body["bit1"])
        return httpx.Response(200)


@pytest.fixture
def apple() -> FakeApple:
    return FakeApple()


@pytest.fixture
def server() -> FakeAppleServer:
    return FakeAppleServer()


@pytest.fixture
def denv(make_app, apple, server, monkeypatch):
    import app.main as main

    class Wired(AppleServer):
        def __init__(self, *args: Any) -> None:
            super().__init__(*args, transport=httpx.MockTransport(server))

    monkeypatch.setattr(main, "AppleServer", Wired)
    return make_app(
        apple_jwks_fetcher=apple.fetch, require_sign_in=True,
        apple_team_id="TEAM", apple_key_id="KEY", apple_private_key=PEM.replace("\n", "\\n"),
    )


def join(env, apple, clock, person: str, install: str, token: Optional[str], **extra: Any) -> dict:
    body = {"identity_token": apple.token(clock(), sub=person), "nonce": RAW_NONCE, "install_id": install, **extra}
    if token is not None:
        body["device_token"] = token
    resp = env.client.post("/v1/auth/apple", json=body)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def me(env, headers) -> dict:
    return env.client.get("/v1/me", headers=headers).json()


def left(env, headers) -> int:
    return me(env, headers)["usage"]["remaining_seconds"]


def new() -> str:
    return str(uuid.uuid4())


def test_one_welcome_per_phone_however_many_accounts_and_resets(denv, apple, clock, server):
    first = join(denv, apple, clock, "ann", new(), "prod:phone-1")
    assert left(denv, first) == 1800 and server.bits == {"phone-1": (True, False)}
    # phone erased (a new install id) and a new Apple account each time
    for person in ("puppet-1", "puppet-2"):
        headers = join(denv, apple, clock, person, new(), "prod:phone-1")
        assert left(denv, headers) == 300  # the daily minutes, not another welcome
    # a different phone is a different phone
    assert left(denv, join(denv, apple, clock, "bob", new(), "prod:phone-2")) == 1800


def test_signing_out_and_back_in_keeps_what_is_left(denv, apple, clock, server):
    install = new()
    headers = join(denv, apple, clock, "ann", install, "prod:phone-1")
    user = me(denv, headers)["user"]["id"]
    asyncio.run(denv.store.debit(user, hash_install(install), 500, "s:0"))
    assert left(denv, join(denv, apple, clock, "ann", install, "prod:phone-1")) == 1300
    assert server.queries == 1  # settled installs are not asked about again
    # her own phone, erased: what was left, no more
    assert left(denv, join(denv, apple, clock, "ann", new(), "prod:phone-1")) == 1300


def test_a_request_without_a_real_phone_behind_it_gets_no_welcome(denv, apple, clock):
    for token in (None, "made-up", "prod"):
        headers = join(denv, apple, clock, f"bot-{token}", new(), token)
        if token != "prod":
            assert left(denv, headers) == 300
            assert me(denv, headers)["needs_device_check"] is True


def test_a_phone_that_could_not_prove_itself_gets_a_second_chance(denv, apple, clock):
    headers = join(denv, apple, clock, "ann", new(), None)
    assert left(denv, headers) == 300
    resp = denv.client.post("/v1/me/device", headers=headers, json={"device_token": "dev:phone-1"})
    assert resp.json()["usage"]["remaining_seconds"] == 1800
    assert me(denv, headers)["needs_device_check"] is False


def test_apple_being_down_never_costs_an_honest_person_their_minutes(denv, apple, clock, server):
    server.down = True
    headers = join(denv, apple, clock, "ann", new(), "prod:phone-1", authorization_code="good-code")
    assert left(denv, headers) == 1800 and me(denv, headers)["needs_device_check"] is True
    server.down = False
    denv.client.post("/v1/me/device", headers=headers, json={"device_token": "prod:phone-1"})
    assert server.bits["phone-1"] == (True, False) and me(denv, headers)["needs_device_check"] is False


def test_a_block_follows_the_phone_through_an_erase(denv, apple, clock, server):
    install = new()
    headers = join(denv, apple, clock, "thief", install, "prod:phone-1")
    asyncio.run(denv.store.block_user(me(denv, headers)["user"]["id"], "farming"))
    assert left(denv, headers) == 0
    # any account on that install marks the phone itself at Apple ...
    assert left(denv, join(denv, apple, clock, "puppet-1", install, "prod:phone-1")) == 0
    assert server.bits["phone-1"] == (True, True)
    # ... so erasing it and using a fresh Apple account changes nothing
    assert left(denv, join(denv, apple, clock, "puppet-2", new(), "prod:phone-1")) == 0


def test_simultaneous_sign_ins_on_one_phone_grant_one_welcome(server, denv):
    async def race() -> list[Optional[str]]:
        check = denv.app.state.ctx.apple_server
        installs = [f"install-{i}" for i in range(5)]
        await asyncio.gather(*(
            check.settle_install(denv.store, i, hash_subject(i), "prod:phone-1") for i in installs
        ))
        return [await denv.store.install_access(i) for i in installs]

    assert sorted(asyncio.run(race())) == ["granted"] + ["spent"] * 4


def test_guests_have_no_minutes_once_sign_in_is_required(denv):
    from starlette.websockets import WebSocketDisconnect  # noqa: F401 - documents what drain() reads

    guest = sign_in(denv.client)
    with denv.client.websocket_connect("/v1/interpret", headers=guest.headers) as ws:
        ws.send_text(start_message())
        messages, code = drain(ws)
    assert (messages[0]["code"], code) == ("sign_in_required", 4401)
    assert denv.store.ledger == []


def test_a_signed_in_person_can_stream(denv, apple, clock):
    headers = join(denv, apple, clock, "ann", new(), "prod:phone-1")
    with denv.client.websocket_connect("/v1/interpret", headers=headers) as ws:
        ws.send_text(start_message())
        assert recv(ws)["type"] == "ready"
        send_audio(ws, 2)
        ws.send_text('{"type":"stop"}')
        messages, _ = drain(ws)
    assert messages[-1] == {"type": "ended", "seconds": 2, "remaining_seconds": 1798}


# ------------------------------------------------------------------- leaving


def test_deleting_with_a_reason_revokes_apple_and_keeps_no_link_to_the_person(denv, apple, clock, server):
    headers = join(denv, apple, clock, "ann", new(), "prod:phone-1", authorization_code="good-code")
    clock.advance(days=3)
    headers = join(denv, apple, clock, "ann", new(), "prod:phone-1")
    resp = denv.client.post("/v1/me/delete", headers=headers, json={"reason": "price", "comment": "  too much "})
    assert resp.status_code == 204
    assert server.revoked == ["apple-refresh"]
    assert denv.store.deletion_reasons == [
        {"reason": "price", "comment": "too much", "plan": "free", "account_age_days": 3}
    ]
    assert denv.store.users == {} and denv.client.get("/v1/me", headers=headers).status_code == 401


def test_the_reason_is_optional_and_checked(env):
    user = sign_in(env.client)
    bad = env.client.post("/v1/me/delete", headers=user.headers, json={"reason": "because"})
    assert bad.status_code == 400 and len(env.store.users) == 1
    assert env.client.post("/v1/me/delete", headers=user.headers, json={}).status_code == 204
    assert env.store.users == {} and env.store.deletion_reasons == []


def test_apple_failing_to_revoke_does_not_stop_the_deletion(denv, apple, clock, server):
    headers = join(denv, apple, clock, "ann", new(), "prod:phone-1", authorization_code="good-code")
    server.down = True
    assert denv.client.post("/v1/me/delete", headers=headers, json={}).status_code == 204
    assert denv.store.users == {}
