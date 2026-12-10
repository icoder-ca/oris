"""POST /v1/songs/lyrics: lyrics with a line-for-line translation."""

from __future__ import annotations

import json
from dataclasses import replace

from app.llm import MockLLM
from app.lyrics import FakeLyrics, parse_lrc

from .conftest import sign_in
from .test_clarify import make_paid

LRC = "[ar:Someone]\n[00:12.50]Hola amigo\n[00:15.00]\n[01:02.3]Adiós\n"


def book() -> FakeLyrics:
    songs = FakeLyrics()
    songs.add("Hola", "Someone", lrc=LRC)
    songs.add("Plain", "Someone", plain="one\n\ntwo")
    return songs


def signed_in(env):
    user = sign_in(env.client)
    row = env.store.users[user.user_id]
    env.store.users[user.user_id] = replace(row, is_anonymous=False, apple_sub="apple-" + user.user_id)
    return user


def ask(env, user, title="Hola", **extra):
    body = {"title": title, "artist": "Someone", "target": "en", **extra}
    return env.client.post("/v1/songs/lyrics", headers=user.headers, json=body)


def test_parse_lrc():
    lines = parse_lrc(LRC)
    assert [(l.at, l.text) for l in lines] == [(12.5, "Hola amigo"), (62.3, "Adiós")]


def subscriber(env, clock, otid="otid-1"):
    user = signed_in(env)
    make_paid(env, user, clock, otid=otid)
    return user


def remaining(env, user):
    return env.client.get("/v1/me", headers=user.headers).json()["usage"]["remaining_seconds"]


def test_premium_is_translated_and_costs_no_minutes(make_app, clock):
    reply = json.dumps({"language": "es", "translations": ["Hello friend", "Goodbye"]})
    env = make_app(lyrics=book(), llm=MockLLM(reply=reply))
    user = subscriber(env, clock)
    before = remaining(env, user)
    r = ask(env, user, duration_seconds=200)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["found"] and body["synced"] and body["source_language"] == "es"
    assert body["lines"] == [
        {"at": 12.5, "text": "Hola amigo", "translation": "Hello friend"},
        {"at": 62.3, "text": "Adiós", "translation": "Goodbye"},
    ]
    assert body["charged_seconds"] == 0
    assert body["usage"]["remaining_seconds"] == before == remaining(env, user)
    assert env.client.get("/v1/config").json()["songs"] is True


def test_free_user_gets_the_lyrics_without_the_model(make_app, clock):
    llm = MockLLM()
    env = make_app(lyrics=book(), llm=llm)
    ask(env, subscriber(env, clock))  # a translated copy is now cached
    body = ask(env, signed_in(env)).json()
    assert body["found"] and body["charged_seconds"] == 0 and len(llm.calls) == 1
    assert [l["translation"] for l in body["lines"]] == [None, None]


def test_free_user_out_of_minutes_still_gets_lyrics(make_app):
    env = make_app(lyrics=book(), llm=MockLLM(), welcome_seconds=0, daily_seconds=0)
    r = ask(env, signed_in(env))
    assert r.status_code == 200 and r.json()["found"]
    assert r.json()["usage"]["remaining_seconds"] == 0


def test_unsynced(make_app, clock):
    env = make_app(lyrics=book(), llm=MockLLM())
    body = ask(env, subscriber(env, clock), title="Plain").json()
    assert body["found"] and not body["synced"]
    assert body["lines"][0] == {"at": None, "text": "one", "translation": "one [English]"}


def test_not_found(make_app):
    env = make_app(lyrics=book(), llm=MockLLM())
    body = ask(env, signed_in(env), title="Nope").json()
    assert body["found"] is False and body["lines"] == [] and body["charged_seconds"] == 0


def test_repeat_is_cached_and_past_the_daily_cap_lyrics_come_alone(make_app, clock):
    songs, llm = book(), MockLLM()
    env = make_app(lyrics=songs, llm=llm, songs_per_day=1)
    user = subscriber(env, clock)
    first = ask(env, user).json()
    again = ask(env, user, title="  HOLA ").json()
    assert again["lines"] == first["lines"] and songs.calls == 1 and len(llm.calls) == 1
    over = ask(env, user, title="Plain").json()  # a second new song
    assert over["found"] and over["lines"][0]["translation"] is None and len(llm.calls) == 1
    # the cap is per person
    other = ask(env, subscriber(env, clock, otid="otid-2"), title="Plain").json()
    assert other["lines"][0]["translation"] == "one [English]"


def test_already_in_target_language(make_app, clock):
    env = make_app(lyrics=book(), llm=MockLLM(reply='{"language": "en", "translations": []}'))
    body = ask(env, subscriber(env, clock)).json()
    assert body["found"] and body["source_language"] == "en"
    assert all(line["translation"] is None for line in body["lines"])


def test_model_failure_gives_lyrics_alone(make_app, clock):
    for llm in (MockLLM(fail=True), MockLLM(reply='{"language":"es","translations":["only one"]}')):
        env = make_app(lyrics=book(), llm=llm)
        body = ask(env, subscriber(env, clock)).json()
        assert body["found"] and [l["translation"] for l in body["lines"]] == [None, None]


def test_disabled(make_app):
    env = make_app(lyrics=book(), songs_enabled=False)
    r = ask(env, signed_in(env))
    assert r.status_code == 404 and r.json()["error"]["code"] == "songs_disabled"
    assert env.client.get("/v1/config").json()["songs"] is False


def test_anonymous(make_app):
    env = make_app(lyrics=book(), llm=MockLLM())
    r = ask(env, sign_in(env.client))
    assert r.status_code == 403 and r.json()["error"]["code"] == "sign_in_required"


def test_bad_target(make_app):
    env = make_app(lyrics=book())
    assert ask(env, signed_in(env), target="zz").status_code in (400, 422)
