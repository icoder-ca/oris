"""POST /v1/referrals/claim and the referral block of /v1/me."""

from __future__ import annotations

from .conftest import sign_in


def me(env, user) -> dict:
    return env.client.get("/v1/me", headers=user.headers).json()


def claim(env, user, code: str):
    return env.client.post("/v1/referrals/claim", headers=user.headers, json={"code": code})


def test_claim_gives_both_people_the_bonus(env):
    referrer, friend = sign_in(env.client), sign_in(env.client)
    code = me(env, referrer)["referral"]["code"]
    assert code.startswith("ORIS-") and len(code) == 11
    assert me(env, friend)["referral"] == {
        "code": me(env, friend)["referral"]["code"], "claimed": 0, "bonus_seconds_each": 1800, "can_claim": True}

    resp = claim(env, friend, code.lower())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["bonus_seconds"] == 1800
    assert body["usage"]["bonus_remaining_seconds"] == 1800
    assert body["usage"]["remaining_seconds"] == 300 + 1800 + 1800

    assert me(env, referrer)["usage"]["bonus_remaining_seconds"] == 1800
    assert me(env, referrer)["referral"]["claimed"] == 1
    assert me(env, friend)["referral"]["can_claim"] is False


def test_never_your_own_code_and_unknown_codes(env):
    user = sign_in(env.client)
    own = claim(env, user, me(env, user)["referral"]["code"])
    assert (own.status_code, own.json()["error"]["code"]) == (400, "own_code")
    unknown = claim(env, user, "ORIS-ZZZZZZ")
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "invalid_code")
    assert claim(env, user, "").status_code == 400
    assert env.client.post("/v1/referrals/claim", json={"code": "ORIS-ZZZZZZ"}).status_code == 401
    assert me(env, user)["usage"]["bonus_remaining_seconds"] == 0
    assert me(env, user)["referral"]["can_claim"] is True


def test_one_claim_per_user_and_per_install(env):
    a, b, c = sign_in(env.client), sign_in(env.client), sign_in(env.client)
    code_a, code_c = me(env, a)["referral"]["code"], me(env, c)["referral"]["code"]
    assert claim(env, b, code_a).status_code == 200
    again = claim(env, b, code_c)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_claimed")
    # delete the account, come back on the same install as a new user: still claimed
    assert env.client.delete("/v1/me", headers=b.headers).status_code == 204
    reborn = sign_in(env.client, b.install_id)
    assert reborn.user_id != b.user_id
    assert me(env, reborn)["referral"]["can_claim"] is False
    assert claim(env, reborn, code_c).status_code == 409
    assert me(env, reborn)["usage"]["bonus_remaining_seconds"] == 0
    assert me(env, c)["usage"]["bonus_remaining_seconds"] == 0
    assert me(env, a)["usage"]["bonus_remaining_seconds"] == 1800  # the referrer keeps theirs


def test_only_within_14_days_of_first_use(env, clock):
    referrer, late = sign_in(env.client), sign_in(env.client)
    code = me(env, referrer)["referral"]["code"]
    clock.advance(days=14, seconds=1)
    late = sign_in(env.client, late.install_id)  # fresh token, same user
    assert me(env, late)["referral"]["can_claim"] is False
    resp = claim(env, late, code)
    assert (resp.status_code, resp.json()["error"]["code"]) == (403, "claim_window_closed")
    newcomer = sign_in(env.client)
    assert claim(env, newcomer, code).status_code == 200


def test_bonus_seconds_are_spent_last(env):
    import asyncio

    referrer, friend = sign_in(env.client), sign_in(env.client)
    claim(env, friend, me(env, referrer)["referral"]["code"])
    result = asyncio.run(env.store.debit(friend.user_id, "h", 2150, "s:0"))
    assert result.by_bucket == {"daily": 300, "welcome": 1800, "bonus": 50}
    assert me(env, friend)["usage"]["bonus_remaining_seconds"] == 1750


def test_optional_sign_in_requirement(make_app):
    env = make_app(referral_require_signed_in=True)
    referrer, anonymous = sign_in(env.client), sign_in(env.client)
    assert me(env, anonymous)["referral"]["can_claim"] is False
    resp = claim(env, anonymous, me(env, referrer)["referral"]["code"])
    assert (resp.status_code, resp.json()["error"]["code"]) == (403, "sign_in_required")


def test_claims_are_rate_limited(make_app):
    env = make_app(rate_referral_per_minute=2)
    user = sign_in(env.client)
    codes = [claim(env, user, "ORIS-ZZZZZZ").status_code for _ in range(3)]
    assert codes == [404, 404, 429]
