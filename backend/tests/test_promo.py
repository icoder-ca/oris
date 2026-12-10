"""POST /v1/promo/redeem."""

from __future__ import annotations

from dataclasses import replace

from .conftest import sign_in


def signed_in(env):
    """A person signed in with Apple (codes are not for anonymous installs)."""
    user = sign_in(env.client)
    row = env.store.users[user.user_id]
    env.store.users[user.user_id] = replace(row, is_anonymous=False, apple_sub="apple-" + user.user_id)
    return user


def redeem(env, user, code: str):
    return env.client.post("/v1/promo/redeem", headers=user.headers, json={"code": code})


def test_bonus_code_adds_time(env):
    env.store.add_promo_code("HOUR", bonus_seconds=3600)
    user = signed_in(env)
    resp = redeem(env, user, "hour")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["bonus_seconds"], body["plan"]) == (3600, None)
    assert body["usage"]["bonus_remaining_seconds"] == 3600
    assert body["current_plan"]["id"] == "free"
    again = redeem(env, user, "HOUR")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_redeemed")


def test_plan_code_unlocks_the_plan_without_a_purchase(env):
    env.store.add_promo_code("PRESS", plan="annual", plan_days=365)
    user = signed_in(env)
    body = redeem(env, user, "PRESS").json()
    assert (body["plan"], body["plan_days"]) == ("annual", 365)
    assert body["current_plan"]["id"] == "annual"
    assert body["current_plan"]["renews_at"] is None
    me = env.client.get("/v1/me", headers=user.headers).json()
    assert me["plan"]["id"] == "annual"


def test_refusals(env):
    env.store.add_promo_code("ONE", bonus_seconds=60, max_redemptions=1)
    first, second, guest = signed_in(env), signed_in(env), sign_in(env.client)
    assert env.client.post("/v1/promo/redeem", json={"code": "ONE"}).status_code == 401
    anonymous = redeem(env, guest, "ONE")
    assert (anonymous.status_code, anonymous.json()["error"]["code"]) == (403, "sign_in_required")
    unknown = redeem(env, first, "NOPE")
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "invalid_code")
    assert redeem(env, first, "ONE").status_code == 200
    gone = redeem(env, second, "ONE")
    assert (gone.status_code, gone.json()["error"]["code"]) == (403, "code_used_up")
