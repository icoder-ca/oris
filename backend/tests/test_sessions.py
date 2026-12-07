"""Saved transcripts: CRUD, ownership, limits."""

from __future__ import annotations

import json
import uuid
from typing import Any, Optional

from .conftest import sign_in


def make_session(sid: Optional[str] = None, **overrides: Any) -> dict:
    body = {
        "id": sid or str(uuid.uuid4()),
        "source": "en",
        "target": "es",
        "started_at": "2026-12-06T10:00:00Z",
        "seconds": 93,
        "title": "At the station",
        "turns": [
            {"id": str(uuid.uuid4()), "speaker": "you", "from": "en", "to": "es",
             "source": "Hello", "translation": "Hola"},
            {"id": str(uuid.uuid4()), "speaker": "them", "from": "es", "to": "en",
             "source": "Buenos días", "translation": "Good morning"},
        ],
    }
    body.update(overrides)
    return body


def put(env, user, body: dict, sid: Optional[str] = None):
    return env.client.put(f"/v1/sessions/{sid or body['id']}", headers=user.headers, json=body)


def listed(env, user, **params: str) -> list[dict]:
    resp = env.client.get("/v1/sessions", headers=user.headers, params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()["sessions"]


def test_put_then_get_round_trips_the_session_exactly(env):
    user = sign_in(env.client)
    body = make_session()
    resp = put(env, user, body)
    assert resp.status_code == 204 and resp.content == b""
    assert listed(env, user) == [body]


def test_list_is_newest_first_and_since_filters_on_change_time(env, clock):
    user = sign_in(env.client)
    old = make_session(started_at="2026-12-01T08:00:00Z", title="old")
    new = make_session(started_at="2026-12-05T08:00:00Z", title="new")
    put(env, user, old)
    clock.advance(minutes=10)
    put(env, user, new)
    assert [s["title"] for s in listed(env, user)] == ["new", "old"]
    assert [s["title"] for s in listed(env, user, since="2026-12-06T12:05:00Z")] == ["new"]
    assert listed(env, user, since="2026-12-06T12:30:00Z") == []
    # an edit to the old one brings it back for a syncing client
    clock.advance(minutes=30)
    put(env, user, {**old, "title": "old, renamed"})
    assert [s["title"] for s in listed(env, user, since="2026-12-06T12:30:00Z")] == ["old, renamed"]
    assert env.client.get("/v1/sessions", headers=user.headers, params={"since": "yesterday"}).status_code == 400
    assert env.client.get("/v1/sessions", headers=user.headers,
                          params={"since": "2026-12-06T12:00:00"}).status_code == 400  # no offset


def test_put_is_an_upsert(env):
    user = sign_in(env.client)
    body = make_session()
    put(env, user, body)
    put(env, user, {**body, "title": "Renamed", "turns": [], "seconds": 120})
    sessions = listed(env, user)
    assert len(sessions) == 1
    assert (sessions[0]["title"], sessions[0]["turns"], sessions[0]["seconds"]) == ("Renamed", [], 120)


def test_sessions_belong_to_their_owner(env):
    alice, bob = sign_in(env.client), sign_in(env.client)
    body = make_session()
    put(env, alice, body)
    assert listed(env, bob) == []
    stolen = put(env, bob, {**body, "title": "mine now"})
    assert stolen.status_code == 403 and stolen.json()["error"]["code"] == "forbidden"
    assert env.client.delete(f"/v1/sessions/{body['id']}", headers=bob.headers).status_code == 204
    assert env.client.delete("/v1/sessions", headers=bob.headers).status_code == 204
    assert listed(env, alice) == [body]  # untouched by any of that


def test_delete_one_and_delete_all(env):
    user = sign_in(env.client)
    a, b, c = make_session(title="a"), make_session(title="b"), make_session(title="c")
    for body in (a, b, c):
        put(env, user, body)
    assert env.client.delete(f"/v1/sessions/{a['id']}", headers=user.headers).status_code == 204
    assert env.client.delete(f"/v1/sessions/{a['id']}", headers=user.headers).status_code == 204  # idempotent
    assert sorted(s["title"] for s in listed(env, user)) == ["b", "c"]
    assert env.client.delete("/v1/sessions", headers=user.headers).status_code == 204
    assert listed(env, user) == []


def test_sessions_require_auth(env):
    sid = str(uuid.uuid4())
    assert env.client.get("/v1/sessions").status_code == 401
    assert env.client.put(f"/v1/sessions/{sid}", json=make_session(sid)).status_code == 401
    assert env.client.delete(f"/v1/sessions/{sid}").status_code == 401
    assert env.client.delete("/v1/sessions").status_code == 401


def test_validation(env):
    user = sign_in(env.client)
    body = make_session()
    assert put(env, user, body, sid=str(uuid.uuid4())).status_code == 400  # id mismatch
    assert env.client.put("/v1/sessions/not-a-uuid", headers=user.headers, json=body).status_code == 400
    bad_bodies = [
        {**body, "started_at": "2026-12-06T10:00:00"},  # no offset
        {**body, "seconds": -1},
        {**body, "title": "x" * 201},
        {**body, "turns": [{"id": "1", "speaker": "narrator", "from": "en", "to": "es"}]},
        {**body, "turns": [{"id": "1", "speaker": "you", "to": "es"}]},
        {k: v for k, v in body.items() if k != "source"},
    ]
    for bad in bad_bodies:
        resp = put(env, user, bad)
        assert resp.status_code == 400, bad
        assert resp.json()["error"]["code"] == "bad_request"
    raw = env.client.put(f"/v1/sessions/{body['id']}", headers=user.headers, content=b"{not json")
    assert raw.status_code == 400
    assert listed(env, user) == []


def test_at_most_2000_turns(env):
    user = sign_in(env.client)
    turn = {"id": "t", "speaker": "you", "from": "en", "to": "es", "source": "a", "translation": "b"}
    ok = make_session(turns=[{**turn, "id": str(i)} for i in range(2000)])
    assert put(env, user, ok).status_code == 204
    too_many = make_session(turns=[{**turn, "id": str(i)} for i in range(2001)])
    assert put(env, user, too_many).status_code == 400
    assert len(listed(env, user)[0]["turns"]) == 2000


def test_at_most_256_kb(env):
    user = sign_in(env.client)
    turn = {"id": "t", "speaker": "you", "from": "en", "to": "es", "source": "", "translation": ""}
    base = make_session(turns=[turn])
    overhead = len(json.dumps(base).encode())
    fits = make_session(base["id"], turns=[{**turn, "source": "x" * (256 * 1024 - overhead - 200)}])
    assert len(json.dumps(fits).encode()) <= 256 * 1024
    assert put(env, user, fits).status_code == 204
    too_big = make_session(turns=[{**turn, "source": "x" * (256 * 1024)}])
    resp = put(env, user, too_big)
    assert resp.status_code == 413 and resp.json()["error"]["code"] == "too_large"
    huge = env.client.put(f"/v1/sessions/{base['id']}", headers=user.headers, content=b"x" * (1024 * 1024 + 1))
    assert huge.status_code == 413
    assert len(listed(env, user)) == 1


def test_unicode_and_rtl_text_survive(env):
    user = sign_in(env.client)
    body = make_session(source="ar", target="ja", title="محادثة 🚆", turns=[
        {"id": "1", "speaker": "you", "from": "ar", "to": "ja",
         "source": "مرحبا، أين محطة القطار؟", "translation": "こんにちは、駅はどこですか？"}])
    put(env, user, body)
    assert listed(env, user) == [body]
