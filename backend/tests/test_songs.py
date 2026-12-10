"""POST /v1/songs/lyrics: lyrics with a line-for-line translation."""

from __future__ import annotations

import json
from dataclasses import replace

from app.llm import MockLLM
from app.lyrics import FakeLyrics, parse_lrc

from .conftest import sign_in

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


def test_found_synced_translated_and_charged(make_app):
    reply = json.dumps({"language": "es", "translations": ["Hello friend", "Goodbye"]})
    env = make_app(lyrics=book(), llm=MockLLM(reply=reply))
    user = signed_in(env)
    r = ask(env, user, duration_seconds=200)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["found"] and body["synced"] and body["source_language"] == "es"
    assert body["lines"] == [
        {"at": 12.5, "text": "Hola amigo", "translation": "Hello friend"},
        {"at": 62.3, "text": "Adiós", "translation": "Goodbye"},
    ]
    assert body["charged_seconds"] == 200
    assert body["usage"]["remaining_seconds"] == env.settings.welcome_seconds - 200
    assert env.client.get("/v1/config").json()["songs"] is True


def test_unsynced_and_default_length(make_app):
    env = make_app(lyrics=book(), llm=MockLLM())
    r = ask(env, signed_in(env), title="Plain")
    body = r.json()
    assert body["found"] and not body["synced"]
    assert body["lines"][0] == {"at": None, "text": "one", "translation": "one [English]"}
    assert body["charged_seconds"] == 240


def test_long_song_is_capped(make_app):
    env = make_app(lyrics=book(), llm=MockLLM())
    assert ask(env, signed_in(env), duration_seconds=5000).json()["charged_seconds"] == 600


def test_not_found_costs_nothing(make_app):
    env = make_app(lyrics=book(), llm=MockLLM())
    body = ask(env, signed_in(env), title="Nope").json()
    assert body["found"] is False and body["lines"] == [] and body["charged_seconds"] == 0
    assert body["usage"]["remaining_seconds"] == env.settings.welcome_seconds


def test_repeat_is_charged_once_and_cached(make_app):
    songs, llm = book(), MockLLM()
    env = make_app(lyrics=songs, llm=llm)
    user = signed_in(env)
    first = ask(env, user, duration_seconds=100).json()
    again = ask(env, user, title="  HOLA ", duration_seconds=100).json()
    assert first["charged_seconds"] == 100 and again["charged_seconds"] == 0
    assert again["lines"] == first["lines"]
    assert again["usage"]["remaining_seconds"] == first["usage"]["remaining_seconds"]
    assert songs.calls == 1 and len(llm.calls) == 1
    # another person pays for their own listen, from the cache
    other = ask(env, signed_in(env), duration_seconds=100).json()
    assert other["charged_seconds"] == 100 and songs.calls == 1


def test_already_in_target_language(make_app):
    env = make_app(lyrics=book(), llm=MockLLM(reply='{"language": "en", "translations": []}'))
    body = ask(env, signed_in(env)).json()
    assert body["found"] and body["source_language"] == "en" and body["charged_seconds"] == 0
    assert all(line["translation"] is None for line in body["lines"])


def test_model_failure_gives_lyrics_free(make_app):
    for llm in (MockLLM(fail=True), MockLLM(reply='{"language":"es","translations":["only one"]}')):
        env = make_app(lyrics=book(), llm=llm)
        body = ask(env, signed_in(env)).json()
        assert body["found"] and body["charged_seconds"] == 0
        assert [l["translation"] for l in body["lines"]] == [None, None]
        assert body["usage"]["remaining_seconds"] == env.settings.welcome_seconds


def test_disabled(make_app):
    env = make_app(lyrics=book(), songs_enabled=False)
    r = ask(env, signed_in(env))
    assert r.status_code == 404 and r.json()["error"]["code"] == "songs_disabled"
    assert env.client.get("/v1/config").json()["songs"] is False


def test_anonymous(make_app):
    env = make_app(lyrics=book(), llm=MockLLM())
    r = ask(env, sign_in(env.client))
    assert r.status_code == 403 and r.json()["error"]["code"] == "sign_in_required"


def test_out_of_minutes(make_app):
    env = make_app(lyrics=book(), llm=MockLLM(), welcome_seconds=60, daily_seconds=0)
    user = signed_in(env)
    assert ask(env, user, duration_seconds=300).json()["charged_seconds"] == 60
    r = ask(env, user, title="Plain")
    assert r.status_code == 402 and r.json()["error"]["code"] == "welcome_used"


def test_bad_target(make_app):
    env = make_app(lyrics=book())
    assert ask(env, signed_in(env), target="zz").status_code in (400, 422)
