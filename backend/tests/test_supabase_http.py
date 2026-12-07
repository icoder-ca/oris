"""SupabaseStore's HTTP layer (PostgREST RPC) against a mock transport.

The SQL itself is covered by the store contract tests when a Postgres is
available (ORIS_TEST_PG_DSN); this file only checks how we call PostgREST and
how its answers and errors are mapped.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any, Callable

import httpx
import pytest

from app.models import StoreConfig, TransactionUpdate
from app.store import StoreError, SupabaseStore
from app.store.supabase import PostgrestRpc

from .conftest import T0

URL = "https://project-ref.supabase.co"
KEY = "service-role-key"
USER = "5b0c0e0e-3f43-4d58-9c62-0d8f8a3d7a11"

BALANCE = {
    "plan": "free", "entitlement_id": None, "period": "day",
    "period_start": "2026-12-06T00:00:00+00:00", "resets_at": "2026-12-06T17:00:00-07:00",
    "allowance_seconds": 300, "plan_remaining": 0, "daily_remaining": 290,
    "welcome_remaining": 1800, "bonus_remaining": 0, "used_today": 10, "remaining": 2090,
}


def store_with(handler: Callable[[httpx.Request], httpx.Response], clock=None) -> tuple[SupabaseStore, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    rpc = PostgrestRpc(URL, KEY, transport=httpx.MockTransport(record))
    return SupabaseStore(config=StoreConfig(), rpc=rpc, clock=clock), seen


def body(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content)


async def test_rpc_request_shape_and_result_mapping():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"debited": 10, "replayed": False, "by_bucket": {"daily": 10}, "balance": BALANCE})

    store, seen = store_with(handler)
    result = await store.debit(USER, "install-hash", 10, "stream:0")
    request = seen[0]
    assert (request.method, str(request.url)) == ("POST", f"{URL}/rest/v1/rpc/oris_debit")
    assert request.headers["apikey"] == KEY and request.headers["authorization"] == f"Bearer {KEY}"
    assert body(request) == {
        "p_user_id": USER, "p_install_hash": "install-hash", "p_seconds": 10, "p_idempotency_key": "stream:0",
        "p_welcome": 1800, "p_daily": 300, "p_plan": 36000, "p_trip": 10800,
        "p_now": None,  # production lets the database clock decide
    }
    assert (result.debited, result.replayed, result.by_bucket) == (10, False, {"daily": 10})
    assert result.balance.remaining == 2090
    # timestamps come back in whatever zone the database session uses: always normalised to UTC
    assert result.balance.resets_at == T0.replace(hour=0) + timedelta(days=1)
    await store.aclose()


async def test_injected_clock_is_passed_as_p_now():
    store, seen = store_with(lambda r: httpx.Response(200, json=BALANCE), clock=lambda: T0)
    await store.get_balance(USER, "install-hash")
    assert body(seen[0])["p_now"] == "2026-12-06T12:00:00+00:00"


async def test_null_results_and_json_arguments():
    store, seen = store_with(lambda r: httpx.Response(200, json=None))
    assert await store.get_user(USER) is None
    store, seen = store_with(lambda r: httpx.Response(200, json={"status": "applied"}))
    tx = TransactionUpdate("otid", "tx", "com.xectalabs.oris.premium.trip", "trip", T0, T0 + timedelta(days=7))
    assert await store.apply_transaction(tx, user_id=USER) == "applied"
    sent = body(seen[0])
    assert sent["p_tx"]["purchase_date"] == "2026-12-06T12:00:00+00:00" and sent["p_notification"] is None
    assert str(seen[0].url).endswith("/rest/v1/rpc/oris_apply_transaction")


async def test_database_errors_become_store_errors_and_are_not_retried():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"code": "P0001", "message": "user_not_found", "details": None, "hint": None})

    store, seen = store_with(handler)
    with pytest.raises(StoreError, match="user_not_found") as failure:
        await store.get_balance(USER, "install-hash")
    assert failure.value.transient is False and len(seen) == 1


async def test_transient_failures_are_retried_once_only_for_repeatable_calls():
    answers = [httpx.Response(503, text="upstream unavailable"), httpx.Response(200, json=BALANCE)]
    store, seen = store_with(lambda r: answers.pop(0))
    assert (await store.get_balance(USER, "install-hash")).remaining == 2090
    assert len(seen) == 2

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to host")

    store, seen = store_with(down)
    with pytest.raises(StoreError) as failure:
        await store.debit(USER, "install-hash", 10, "stream:0")  # keyed: safe to repeat
    assert failure.value.transient is True and len(seen) == 2

    store, seen = store_with(down)
    with pytest.raises(StoreError):
        await store.rotate_refresh_token(old_hash="a", new_hash="b", new_expires_at=T0)  # NOT repeatable
    assert len(seen) == 1


async def test_clarify_allowance_rpcs():
    store, seen = store_with(lambda r: httpx.Response(200, json=2))
    assert await store.clarify_free_remaining(USER, "install-hash") == 2
    assert str(seen[0].url) == f"{URL}/rest/v1/rpc/oris_clarify_free_remaining"
    assert body(seen[0]) == {"p_user_id": USER, "p_install_hash": "install-hash", "p_limit": 3}

    store, seen = store_with(lambda r: httpx.Response(200, json={"used": True, "remaining": 1}), clock=lambda: T0)
    assert await store.use_free_clarify(USER, "install-hash") == 1
    assert str(seen[0].url) == f"{URL}/rest/v1/rpc/oris_use_free_clarify"
    assert body(seen[0]) == {"p_user_id": USER, "p_install_hash": "install-hash", "p_limit": 3,
                             "p_now": "2026-12-06T12:00:00+00:00"}
    store, _ = store_with(lambda r: httpx.Response(200, json={"used": False, "remaining": 0}))
    assert await store.use_free_clarify(USER, "install-hash") is None

    # spending is not repeatable: a network failure is not retried (it could spend two)
    calls = []

    def down(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ConnectError("no route to host")

    store, _ = store_with(down)
    with pytest.raises(StoreError):
        await store.use_free_clarify(USER, "install-hash")
    assert len(calls) == 1


def test_store_needs_credentials():
    with pytest.raises(ValueError):
        SupabaseStore("", "")
