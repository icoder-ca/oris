"""/v1/me, account deletion, /v1/config, /healthz, feedback, error shape, logging."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid

import pytest

from app import __version__
from app.config import ConfigError, Settings
from app.engines.routing import resolve_engine_name
from app.logs import JsonFormatter, request_id_var
from app.main import create_app
from app.models import hash_install

from .conftest import SECRET, drain, make_settings, recv, send_audio, sign_in, start_message


def test_me_for_a_new_user(env):
    user = sign_in(env.client)
    body = env.client.get("/v1/me", headers=user.headers).json()
    assert body == {
        "user": {"id": user.user_id, "is_anonymous": True},
        "plan": {"id": "free", "product_id": None, "renews_at": None, "expires_at": None, "status": "none"},
        "usage": {
            "remaining_seconds": 1800,
            "allowance_seconds": 1800,
            "period": "day",
            "resets_at": "2026-12-07T00:00:00Z",
            "daily_remaining_seconds": 0,
            "welcome_remaining_seconds": 1800,
            "bonus_remaining_seconds": 0,
            "used_today_seconds": 0,
            "phase": "welcome",
            "limit_code": None,
        },
        "needs_device_check": False,
        "referral": {"code": body["referral"]["code"], "claimed": 0, "bonus_seconds_each": 1800, "can_claim": True},
        "clarify_free_remaining": 3,  # v1.1
    }


def test_delete_me_removes_everything_but_the_anonymised_ledger(env):
    user = sign_in(env.client)
    sid = str(uuid.uuid4())
    env.client.put(f"/v1/sessions/{sid}", headers=user.headers, json={
        "id": sid, "source": "en", "target": "es", "started_at": "2026-12-06T10:00:00Z",
        "seconds": 1, "title": "t", "turns": []})
    env.client.post("/v1/feedback", headers=user.headers, json={"message": "hi", "email": "a@b.co"})
    asyncio.run(env.store.debit(user.user_id, hash_install(user.install_id), 450, "s:0"))

    resp = env.client.delete("/v1/me", headers=user.headers)
    assert resp.status_code == 204 and resp.content == b""

    assert env.store.users == {} and env.store.sessions == {} and env.store.feedback == []
    assert env.store.refresh_tokens == {}
    # the access token is dead immediately, the refresh token too
    assert env.client.get("/v1/me", headers=user.headers).status_code == 401
    assert env.client.post("/v1/auth/refresh", json={"refresh_token": user.refresh_token}).status_code == 401
    # ledger: rows kept, user id nulled, install only as a hash
    assert [(r.user_id, r.install_hash, r.seconds) for r in env.store.ledger] == [
        (None, hash_install(user.install_id), 450),
    ]
    assert user.install_id not in repr(env.store.ledger)
    # so the abuse limits survive: the same install starts with what was left
    again = sign_in(env.client, user.install_id)
    usage = env.client.get("/v1/me", headers=again.headers).json()["usage"]
    assert again.user_id != user.user_id
    assert (usage["daily_remaining_seconds"], usage["welcome_remaining_seconds"]) == (0, 1350)
    assert usage["used_today_seconds"] == 450
    assert env.client.delete("/v1/me").status_code == 401


def test_config_is_public_and_complete(env):
    resp = env.client.get("/v1/config")
    assert resp.status_code == 200
    body = resp.json()
    assert [lang["id"] for lang in body["languages"]][:19] == [
        "en", "ar", "ur", "es", "fr", "zh", "yue", "hi", "tr", "de", "pt", "ja", "ko", "id", "bn", "fa", "ru",
        "az", "af"]  # the original 19; more follow
    assert all(set(lang) == {"id", "name", "native_name", "cloud"} and lang["cloud"] is True
               for lang in body["languages"])
    assert body["languages"][1] == {"id": "ar", "name": "Arabic", "native_name": "العربية", "cloud": True}
    assert body["limits"] == {"welcome_seconds": 1800, "daily_seconds": 300, "plan_seconds": 36000, "trip_seconds": 10800}
    assert body["min_app_version"] == "1.0.0"
    # v1.1 added engines.available and features (both additive for a v1 client)
    assert body["engines"]["default"] == "mock"
    assert body["engines"] == {
        "default": "mock",
        "available": [{"id": "mock", "label": "Mock (dev)", "requires_paid": False}],
    }
    assert body["features"] == {"refine": False, "clarify": False, "auto_target": True}
    assert body["songs"] is True
    assert set(body) == {"languages", "limits", "min_app_version", "engines", "features", "songs"}


def test_healthz(env):
    resp = env.client.get("/healthz")
    assert resp.json() == {"ok": True, "version": __version__, "engine": "mock"}
    assert len(resp.headers["x-request-id"]) >= 8
    echoed = env.client.get("/healthz", headers={"X-Request-ID": "abc12345-from-client"})
    assert echoed.headers["x-request-id"] == "abc12345-from-client"
    weird = env.client.get("/healthz", headers={"X-Request-ID": "has spaces\tand junk"})
    assert weird.headers["x-request-id"] != "has spaces\tand junk"


def test_errors_always_have_the_same_shape(env):
    user = sign_in(env.client)
    cases = [
        (env.client.get("/v1/does-not-exist"), 404, "not_found"),
        (env.client.patch("/v1/me", headers=user.headers), 405, "method_not_allowed"),
        (env.client.get("/v1/me"), 401, "unauthorized"),
        (env.client.post("/v1/auth/device", content=b"{", headers={"Content-Type": "application/json"}), 400, "bad_request"),
        (env.client.post("/v1/auth/refresh", json={"refresh_token": 5}), 400, "bad_request"),
    ]
    for resp, status, code in cases:
        assert resp.status_code == status
        body = resp.json()
        assert set(body) == {"error"} and set(body["error"]) == {"code", "message"}
        assert body["error"]["code"] == code and isinstance(body["error"]["message"], str)


def test_validation_errors_do_not_echo_what_was_sent(env):
    secret_looking = "eyJhbGciOiJIUzI1NiJ9.super-secret-token-value"
    resp = env.client.post("/v1/auth/apple", json={"identity_token": secret_looking, "nonce": "n", "install_id": 7})
    assert resp.status_code == 400
    assert secret_looking not in resp.text


# ------------------------------------------------------------------ feedback


def test_feedback_is_stored_and_limited_to_five_a_day(env, clock):
    user = sign_in(env.client)
    first = env.client.post("/v1/feedback", headers=user.headers, json={
        "message": "The Urdu voice is too fast.", "email": "ada@example.com",
        "context": {"screen": "live", "pair": "en-ur"}})
    assert first.status_code == 204 and first.content == b""
    stored = env.store.feedback[0]
    assert (stored["user_id"], stored["message"], stored["email"], stored["context"]) == (
        user.user_id, "The Urdu voice is too fast.", "ada@example.com", {"screen": "live", "pair": "en-ur"})
    for _ in range(4):
        assert env.client.post("/v1/feedback", headers=user.headers, json={"message": "more"}).status_code == 204
    sixth = env.client.post("/v1/feedback", headers=user.headers, json={"message": "too much"})
    assert sixth.status_code == 429 and sixth.json()["error"]["code"] == "rate_limited"
    someone_else = sign_in(env.client)
    assert env.client.post("/v1/feedback", headers=someone_else.headers, json={"message": "hi"}).status_code == 204
    clock.set(clock().replace(hour=23, minute=59))
    assert env.client.post("/v1/feedback", headers=sign_in(env.client, user.install_id).headers,
                           json={"message": "still today"}).status_code == 429
    clock.advance(minutes=1)  # 00:00 UTC
    assert env.client.post("/v1/feedback", headers=sign_in(env.client, user.install_id).headers,
                           json={"message": "new day"}).status_code == 204


def test_feedback_validation(env):
    user = sign_in(env.client)
    post = lambda body: env.client.post("/v1/feedback", headers=user.headers, json=body)  # noqa: E731
    assert post({"message": "x" * 4000}).status_code == 204
    assert post({"message": "x" * 4001}).status_code == 400
    assert post({"message": "   "}).status_code == 400
    assert post({}).status_code == 400
    assert post({"message": "hi", "email": "not an email"}).status_code == 400
    assert post({"message": "hi", "context": {"blob": "y" * 9000}}).status_code == 400
    assert post({"message": "hi", "context": "free text is fine", "email": ""}).status_code == 204
    assert env.client.post("/v1/feedback", json={"message": "hi"}).status_code == 401
    assert len(env.store.feedback) == 2


def test_feedback_burst_guard(make_app):
    env = make_app(rate_feedback_per_minute=2, feedback_per_day=100)
    user = sign_in(env.client)
    codes = [env.client.post("/v1/feedback", headers=user.headers, json={"message": "m"}).status_code for _ in range(3)]
    assert codes == [204, 204, 429]


# ----------------------------------------------------- configuration safety


def test_production_refuses_unsafe_configuration():
    base = dict(env="prod", auth_secret=SECRET, store="supabase", supabase_url="https://x.supabase.co",
                supabase_service_role_key="k", engine="soniox", soniox_api_key="k",
                appstore_env="production", appstore_apple_id=1)
    assert Settings(_env_file=None, **base).problems() == []
    for override, needle in [
        (dict(auth_secret=""), "AUTH_SECRET"),
        (dict(auth_secret="short"), "at least 32"),
        (dict(store="memory"), "STORE=supabase"),
        (dict(engine="mock"), "ENGINE=mock"),
        (dict(appstore_env="xcode"), "APPSTORE_ENV=xcode"),
        (dict(appstore_apple_id=None), "APPSTORE_APPLE_ID"),
        (dict(supabase_service_role_key=""), "SUPABASE_SERVICE_ROLE_KEY"),
        (dict(soniox_api_key=""), "SONIOX_API_KEY"),
    ]:
        problems = Settings(_env_file=None, **{**base, **override}).problems()
        assert any(needle in p for p in problems), (override, problems)
        with pytest.raises(ConfigError):
            create_app(Settings(_env_file=None, **{**base, **override}))


def test_defaults_match_the_contract():
    s = Settings(_env_file=None)
    assert (s.welcome_seconds, s.daily_seconds, s.plan_seconds, s.trip_seconds) == (1800, 300, 36000, 10800)
    assert (s.referral_bonus_seconds, s.grace_seconds, s.debit_tick_seconds) == (1800, 20, 10)
    assert (s.idle_timeout_seconds, s.max_stream_seconds, s.low_balance_warning_seconds) == (90, 7200, 60)
    assert (s.access_token_ttl_seconds, s.apple_bundle_id) == (3600, "com.xectalabs.oris")
    assert s.product_plans == {
        "com.xectalabs.oris.premium.annual": "annual",
        "com.xectalabs.oris.premium.monthly": "monthly",
        "com.xectalabs.oris.premium.trip": "trip",
    }


def test_dev_without_auth_secret_still_works(make_app):
    env = make_app(auth_secret="")
    user = sign_in(env.client)
    assert env.client.get("/v1/me", headers=user.headers).status_code == 200


def test_engine_routing_table():
    routes = {("en", "ja", "*"): "vendor-b", ("*", "*", "annual"): "premium", ("en", "es", "trip"): "vendor-c"}
    assert resolve_engine_name("en", "es", "free", "soniox", routes) == "soniox"
    assert resolve_engine_name("en", "ja", "free", "soniox", routes) == "vendor-b"
    assert resolve_engine_name("ja", "en", "monthly", "soniox", routes) == "vendor-b"  # either direction
    assert resolve_engine_name("fr", "de", "annual", "soniox", routes) == "premium"
    assert resolve_engine_name("en", "ja", "annual", "soniox", routes) == "vendor-b"  # pair beats plan
    assert resolve_engine_name("es", "en", "trip", "soniox", routes) == "vendor-c"
    assert resolve_engine_name("en", "es", "free", "mock") == "mock"  # the shipped table is empty


# ------------------------------------------------------------------- logging


def test_logs_are_json_with_a_request_id_and_carry_no_secrets_or_transcripts(env, caplog):
    caplog.set_level(logging.DEBUG)
    user = sign_in(env.client)
    env.client.get("/v1/sessions", headers=user.headers, params={"since": "2026-01-01T00:00:00Z"})
    env.client.post("/v1/feedback", headers=user.headers, json={"message": "PRIVATE FEEDBACK TEXT"})
    with env.client.websocket_connect("/v1/interpret", headers=user.headers) as ws:
        ws.send_text(start_message())
        recv(ws)
        send_audio(ws, 4)
        ws.send_text('{"type":"stop"}')
        messages, _ = drain(ws)
    spoken = [m["source"] for m in messages if m["type"] == "turn"][-1]
    assert spoken

    formatter = JsonFormatter()
    token = request_id_var.set("req-123")
    try:
        lines = [formatter.format(record) for record in caplog.records]
    finally:
        request_id_var.reset(token)
    everything = "\n".join(lines)
    parsed = [json.loads(line) for line in lines]
    assert all({"ts", "level", "logger", "msg", "request_id"} <= set(p) for p in parsed)

    for secret in (user.access_token, user.refresh_token, user.install_id, SECRET,
                   "PRIVATE FEEDBACK TEXT", spoken, "Hello,", "Hola"):
        assert secret not in everything
    requests = [p for p in parsed if p["msg"] == "request"]
    assert {"method", "path", "status", "ms"} <= set(requests[0])
    assert all("?" not in p["path"] and "since" not in json.dumps(p) for p in requests)
    ended = [p for p in parsed if p["msg"] == "interpret: ended"][0]
    assert (ended["reason"], ended["billed_seconds"], ended["engine"]) == ("stop", 4, "mock")
    assert ended["user_id"] == user.user_id


def test_settings_helper_is_isolated_from_the_environment(monkeypatch):
    monkeypatch.setenv("ENGINE", "soniox")
    monkeypatch.setenv("DAILY_SECONDS", "1")
    assert make_settings().engine == "mock"  # explicit arguments win
    assert Settings(_env_file=None).daily_seconds == 1  # and the environment is what configures the server
