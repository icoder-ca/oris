"""The money rules, tested once on the pure functions and once through MemoryStore."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.metering import (
    Entitlement,
    LedgerRow,
    Limits,
    add_months,
    compute_balance,
    day_start,
    entitlement_status,
    limit_code,
    next_day_start,
    pick_active_entitlement,
    plan_debit,
    plan_period,
)
from app.models import StoreConfig
from app.store import MemoryStore, StoreError

from .conftest import T0, FakeClock

UTC = timezone.utc
LIMITS = Limits()
USER, OTHER = "user-a", "user-b"
INSTALL, INSTALL2 = "install-1", "install-2"


def dt(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


def debit(bucket: str, seconds: int, at: datetime, user=USER, install=INSTALL, ent=None) -> LedgerRow:
    return LedgerRow("debit", bucket, seconds, at, user, install, entitlement_id=ent)


def grant(seconds: int, at: datetime, user=USER) -> LedgerRow:
    return LedgerRow("grant", "bonus", seconds, at, user, None)


def sub(plan: str, purchase: datetime, expires: datetime, otid="otid-1", **kw) -> Entitlement:
    return Entitlement(otid, USER, f"com.xectalabs.oris.premium.{plan}", plan, "tx-1", purchase, expires, **kw)


def balance(rows=(), ents=(), now=T0, user=USER, install=INSTALL):
    return compute_balance(LIMITS, list(ents), list(rows), user, install, now)


# ------------------------------------------------------------------ free plan


def test_a_new_account_has_the_welcome_minutes_and_no_daily_ones_yet():
    b = balance()
    assert (b.plan, b.period, b.phase, b.allowance_seconds) == ("free", "day", "welcome", 1800)
    assert (b.daily_remaining, b.welcome_remaining, b.bonus_remaining) == (0, 1800, 0)
    assert b.remaining == 1800


def test_the_day_the_welcome_runs_out_ends_at_the_paywall():
    rows = [debit("welcome", 1800, T0)]
    spent = balance(rows=rows)
    assert (spent.remaining, spent.phase, spent.allowance_seconds) == (0, "daily", 300)
    assert limit_code(spent) == "welcome_used" and spent.resets_at == dt(2026, 12, 7)
    # from the next day on: five minutes, then the paywall, every day
    tomorrow = balance(rows=rows, now=dt(2026, 12, 7))
    assert (tomorrow.remaining, tomorrow.daily_remaining) == (300, 300)
    rows.append(debit("daily", 300, dt(2026, 12, 7, 9)))
    over = balance(rows=rows, now=dt(2026, 12, 7, 10))
    assert over.remaining == 0 and limit_code(over) == "daily_limit"
    assert balance(rows=rows, now=dt(2026, 12, 8)).remaining == 300


def test_daily_seconds_do_not_pile_up_behind_an_unfinished_welcome():
    rows = [debit("welcome", 1799, T0)]
    b = balance(rows=rows, now=T0 + timedelta(days=40))
    assert (b.remaining, b.daily_remaining, b.phase) == (1, 0, "welcome")


def test_free_spend_order_is_welcome_then_bonus_then_daily_then_bonus():
    b = balance(rows=[grant(500, T0)])
    assert plan_debit(b, 100) == [("welcome", 100)]
    assert plan_debit(b, 1801) == [("welcome", 1800), ("bonus", 1)]
    assert plan_debit(b, 99999) == [("welcome", 1800), ("bonus", 500)]  # never more than is there
    assert plan_debit(b, 0) == []
    later = balance(rows=[grant(500, T0), debit("welcome", 1800, T0)], now=T0 + timedelta(days=1))
    assert plan_debit(later, 301) == [("daily", 300), ("bonus", 1)]


def test_the_apple_account_counts_even_with_no_user_and_no_install_in_common():
    gone = LedgerRow("debit", "welcome", 1800, T0, None, "old-phone", subject_hash="sub")
    fresh = compute_balance(LIMITS, [], [gone], USER, INSTALL, T0 + timedelta(days=1), subject_hash="sub")
    assert (fresh.welcome_remaining, fresh.remaining) == (0, 300)
    assert compute_balance(LIMITS, [], [gone], USER, INSTALL, T0, subject_hash="else").remaining == 1800


def test_access_limits_free_seconds_only():
    def with_access(access, **kw):
        return compute_balance(LIMITS, kw.get("ents", []), [grant(60, T0)], USER, INSTALL, T0, access=access)

    assert with_access("ok").remaining == 1860
    assert with_access("no_trial").remaining == 360  # five minutes a day, straight away
    assert with_access("blocked").remaining == 0
    paid = with_access("blocked", ents=[sub("monthly", T0, T0 + timedelta(days=30))])
    assert paid.remaining == 36000


def test_bonus_is_spent_last_and_never_expires():
    long_ago = T0 - timedelta(days=900)
    rows = [grant(1800, long_ago), debit("daily", 300, T0), debit("welcome", 1800, long_ago)]
    b = balance(rows=rows)
    assert (b.daily_remaining, b.welcome_remaining, b.bonus_remaining) == (0, 0, 1800)
    assert plan_debit(b, 50) == [("bonus", 50)]
    rows.append(debit("bonus", 50, T0))
    assert balance(rows=rows).bonus_remaining == 1750


WELCOME_GONE = debit("welcome", 1800, datetime(2026, 11, 1, tzinfo=UTC))


def test_daily_resets_at_midnight_utc_and_welcome_never_does():
    rows = [WELCOME_GONE, debit("daily", 300, dt(2026, 12, 6, 23, 59, 59))]
    before = balance(rows=rows, now=dt(2026, 12, 6, 23, 59, 59))
    assert (before.daily_remaining, before.welcome_remaining) == (0, 0)
    assert before.resets_at == dt(2026, 12, 7)
    after = balance(rows=rows, now=dt(2026, 12, 7, 0, 0, 0))
    assert (after.daily_remaining, after.welcome_remaining) == (300, 0)
    assert after.resets_at == dt(2026, 12, 8)
    assert after.used_today == 0


def test_a_debit_exactly_at_midnight_belongs_to_the_new_day():
    last_instant = [WELCOME_GONE, debit("daily", 40, dt(2026, 12, 6, 23, 59, 59, 999000))]
    assert balance(rows=last_instant, now=dt(2026, 12, 6, 23, 59, 59, 999500)).daily_remaining == 260
    assert balance(rows=last_instant, now=dt(2026, 12, 7, 0, 0, 0)).daily_remaining == 300
    first_instant = [WELCOME_GONE, debit("daily", 40, dt(2026, 12, 7, 0, 0, 0))]
    assert balance(rows=first_instant, now=dt(2026, 12, 7, 0, 0, 0)).daily_remaining == 260
    assert balance(rows=first_instant, now=dt(2026, 12, 7, 23, 59, 59)).daily_remaining == 260
    assert balance(rows=first_instant, now=dt(2026, 12, 8, 0, 0, 0)).daily_remaining == 300


def test_day_boundary_ignores_the_callers_timezone():
    tokyo = timezone(timedelta(hours=9))
    # 08:30 in Tokyo on the 7th is still 23:30 UTC on the 6th
    now = datetime(2026, 12, 7, 8, 30, tzinfo=tokyo)
    assert day_start(now) == dt(2026, 12, 6)
    assert next_day_start(now) == dt(2026, 12, 7)


def test_per_install_and_per_user_the_larger_used_figure_wins():
    rows = [
        debit("welcome", 1000, T0, user=USER, install=INSTALL),
    ]
    # a brand-new user on the SAME install (signed out / reinstalled): no refill
    fresh_user = balance(rows=rows, user=OTHER, install=INSTALL)
    assert fresh_user.welcome_remaining == 800
    # the same user on ANOTHER install: no refill either
    new_device = balance(rows=rows, user=USER, install=INSTALL2)
    assert new_device.welcome_remaining == 800
    # somebody unrelated is untouched
    assert balance(rows=rows, user=OTHER, install=INSTALL2).remaining == 1800


def test_max_rule_takes_the_larger_side_not_the_sum():
    rows = [
        WELCOME_GONE,
        debit("daily", 120, T0, user=USER, install=INSTALL2),  # me, elsewhere
        debit("daily", 50, T0, user=OTHER, install=INSTALL),  # someone else, here
        debit("daily", 30, T0, user=USER, install=INSTALL),  # me, here
    ]
    b = balance(rows=rows)  # by user: 150, by install: 80
    assert b.daily_remaining == 150
    assert b.used_today == 150


def test_anonymised_rows_still_count_for_the_install():
    rows = [debit("welcome", 1800, T0, user=None, install=INSTALL)]
    assert balance(rows=rows, user=OTHER, install=INSTALL).welcome_remaining == 0


def test_limit_code():
    assert limit_code(balance()) == "daily_limit"
    assert limit_code(balance(rows=[debit("welcome", 1800, T0)])) == "welcome_used"
    paid = balance(ents=[sub("monthly", T0, T0 + timedelta(days=30))])
    assert limit_code(paid) == "plan_limit"


# ------------------------------------------------------------------ paid plans


def test_paid_spend_order_is_plan_then_bonus_and_free_buckets_are_untouched():
    ent = sub("monthly", T0, T0 + timedelta(days=31))
    b = balance(rows=[grant(100, T0)], ents=[ent], now=T0 + timedelta(hours=1))
    assert (b.plan, b.period, b.allowance_seconds, b.plan_remaining) == ("monthly", "month", 36000, 36000)
    assert b.remaining == 36100  # daily and welcome are not part of a paid balance
    assert plan_debit(b, 36050) == [("plan", 36000), ("bonus", 50)]
    assert plan_debit(b, 99999) == [("plan", 36000), ("bonus", 100)]


def test_add_months_clamps_to_the_end_of_the_month():
    assert add_months(dt(2027, 1, 31, 10), 1) == dt(2027, 2, 28, 10)
    assert add_months(dt(2027, 1, 31, 10), 2) == dt(2027, 3, 31, 10)
    assert add_months(dt(2027, 1, 31, 10), 3) == dt(2027, 4, 30, 10)
    assert add_months(dt(2028, 1, 31, 10), 1) == dt(2028, 2, 29, 10)  # leap year
    assert add_months(dt(2026, 12, 15), 1) == dt(2027, 1, 15)
    assert add_months(dt(2026, 12, 15), 14) == dt(2028, 2, 15)


def test_monthly_period_is_anchored_on_the_purchase_instant():
    anchor = dt(2027, 1, 31, 10, 30)
    assert plan_period(anchor, dt(2027, 1, 31, 10, 30)) == (anchor, dt(2027, 2, 28, 10, 30))
    assert plan_period(anchor, dt(2027, 2, 28, 10, 29, 59)) == (anchor, dt(2027, 2, 28, 10, 30))
    # computed from the anchor, not from the clamped February date
    assert plan_period(anchor, dt(2027, 2, 28, 10, 30)) == (
        dt(2027, 2, 28, 10, 30),
        dt(2027, 3, 31, 10, 30),
    )
    assert plan_period(anchor, dt(2027, 4, 1)) == (dt(2027, 3, 31, 10, 30), dt(2027, 4, 30, 10, 30))
    # clock skew: before the anchor still lands in the first period
    assert plan_period(anchor, anchor - timedelta(minutes=5))[0] == anchor


def test_annual_plan_refills_every_billing_month():
    purchase = dt(2026, 3, 15, 9)
    ent = sub("annual", purchase, dt(2027, 3, 15, 9))
    rows = [
        debit("plan", 36000, dt(2026, 11, 20), ent="otid-1"),  # all of the Nov 15 - Dec 15 month
        debit("plan", 500, dt(2026, 12, 15, 9), ent="otid-1"),  # first second of the next month
    ]
    exhausted = balance(rows=rows[:1], ents=[ent], now=dt(2026, 12, 15, 8, 59, 59))
    assert (exhausted.plan_remaining, exhausted.resets_at) == (0, dt(2026, 12, 15, 9))
    assert exhausted.period == "month"
    refilled = balance(rows=rows, ents=[ent], now=dt(2026, 12, 15, 9, 0, 1))
    assert refilled.plan_remaining == 35500
    assert (refilled.period_start, refilled.resets_at) == (dt(2026, 12, 15, 9), dt(2027, 1, 15, 9))


def test_trip_is_three_hours_per_billing_month():
    purchase = dt(2026, 12, 1, 18)
    ent = sub("trip", purchase, dt(2027, 1, 1, 18))
    rows = [debit("plan", 800, purchase + timedelta(days=2), ent="otid-1")]
    b = balance(rows=rows, ents=[ent], now=purchase + timedelta(days=20))
    assert (b.plan, b.period, b.allowance_seconds, b.plan_remaining) == ("trip", "month", 10800, 10000)
    assert (b.period_start, b.resets_at) == (purchase, dt(2027, 1, 1, 18))
    # the pass is over: back to the free rules, plan seconds do not carry
    after = balance(rows=rows, ents=[ent], now=dt(2027, 1, 1, 18))
    assert (after.plan, after.plan_remaining, after.remaining) == ("free", 0, 1800)


def test_plan_usage_follows_the_entitlement_not_the_user():
    ent = sub("monthly", T0, T0 + timedelta(days=31))
    spent_by_previous_owner = [debit("plan", 30000, T0 + timedelta(hours=1), user=OTHER, ent="otid-1")]
    b = balance(rows=spent_by_previous_owner, ents=[ent], now=T0 + timedelta(hours=2))
    assert b.plan_remaining == 6000  # a restore on another account cannot refill it


def test_entitlement_status_from_dates():
    ent = sub("monthly", T0, T0 + timedelta(days=30))
    assert entitlement_status(ent, T0 + timedelta(days=29)) == "active"
    assert entitlement_status(ent, T0 + timedelta(days=30)) == "expired"
    in_grace = sub("monthly", T0, T0 + timedelta(days=30), grace_expires_at=T0 + timedelta(days=36))
    assert entitlement_status(in_grace, T0 + timedelta(days=33)) == "grace"
    assert entitlement_status(in_grace, T0 + timedelta(days=36)) == "expired"
    revoked = sub("monthly", T0, T0 + timedelta(days=30), revoked_at=T0 + timedelta(days=1))
    assert entitlement_status(revoked, T0 + timedelta(days=2)) == "revoked"
    assert balance(ents=[revoked], now=T0 + timedelta(days=2)).plan == "free"
    assert balance(ents=[in_grace], now=T0 + timedelta(days=33)).plan == "monthly"


def test_the_bigger_live_plan_wins():
    trip = sub("trip", T0, T0 + timedelta(days=7), otid="otid-trip")
    annual = sub("annual", T0, T0 + timedelta(days=365), otid="otid-annual")
    assert pick_active_entitlement([trip, annual], T0 + timedelta(days=1)).plan == "annual"
    assert pick_active_entitlement([trip, annual], T0 + timedelta(days=400)) is None


def test_naive_datetimes_are_rejected():
    with pytest.raises(ValueError):
        day_start(datetime(2026, 12, 6, 12, 0))


# ------------------------------------------------------- through the MemoryStore


def run(coro):
    return asyncio.run(coro)


def new_store(clock=None, **limits):
    clock = clock or FakeClock()
    store = MemoryStore(StoreConfig(limits=Limits(**limits)), clock=clock)
    user = run(store.device_sign_in("install-1", "ios", "1.0"))
    return store, clock, user


def test_store_debit_splits_across_buckets_in_order():
    store, clock, user = new_store()
    run(store.grant_bonus(user.id, 60, "pack:1", "pack"))
    result = run(store.debit(user.id, "install-1", 1830, "s1:0"))
    assert result.debited == 1830
    assert result.by_bucket == {"welcome": 1800, "bonus": 30}
    assert result.balance.remaining == 30
    assert [(r.bucket, r.seconds) for r in store.ledger if r.kind == "debit"] == [
        ("welcome", 1800),
        ("bonus", 30),
    ]


def test_store_debit_never_takes_more_than_the_balance():
    store, clock, user = new_store(daily_seconds=25, welcome_seconds=0)
    result = run(store.debit(user.id, "install-1", 100, "s1:0"))
    assert (result.debited, result.balance.remaining) == (25, 0)
    # an empty balance still spends the key, with a 0-second row
    empty = run(store.debit(user.id, "install-1", 10, "s1:1"))
    assert (empty.debited, empty.replayed, empty.by_bucket) == (0, False, {})
    assert [r.seconds for r in store.ledger if r.idempotency_key == "s1:1"] == [0]


def test_store_debit_is_idempotent_per_key():
    store, clock, user = new_store()
    first = run(store.debit(user.id, "install-1", 310, "s1:0"))
    again = run(store.debit(user.id, "install-1", 310, "s1:0"))
    assert (first.debited, first.replayed) == (310, False)
    assert (again.debited, again.replayed, again.by_bucket) == (310, True, {"welcome": 310})
    assert again.balance.remaining == first.balance.remaining == 1490
    assert sum(r.seconds for r in store.ledger) == 310
    # a retry never charges, even with a different amount or after a grant
    run(store.grant_bonus(user.id, 500, "pack:1", "pack"))
    retry = run(store.debit(user.id, "install-1", 999, "s1:0"))
    assert (retry.debited, retry.replayed) == (310, True)
    assert sum(r.seconds for r in store.ledger if r.kind == "debit") == 310
    # a zero-second key is spent too
    store2, _, user2 = new_store(daily_seconds=0, welcome_seconds=0)
    run(store2.debit(user2.id, "install-1", 10, "s2:0"))
    run(store2.grant_bonus(user2.id, 500, "pack:1", "pack"))
    assert run(store2.debit(user2.id, "install-1", 10, "s2:0")).debited == 0
    assert run(store2.get_balance(user2.id, "install-1")).bonus_remaining == 500


def test_store_grant_is_idempotent_per_key():
    store, clock, user = new_store()
    assert run(store.grant_bonus(user.id, 1800, "pack:abc", "pack")) is True
    assert run(store.grant_bonus(user.id, 1800, "pack:abc", "pack")) is False
    assert run(store.get_balance(user.id, "install-1")).bonus_remaining == 1800


def test_store_daily_rollover_mid_usage():
    clock = FakeClock(dt(2026, 12, 6, 23, 59, 50))
    store, clock, user = new_store(clock, welcome_seconds=0)
    assert run(store.debit(user.id, "install-1", 300, "s1:0")).balance.remaining == 0
    clock.set(dt(2026, 12, 7, 0, 0, 0))
    b = run(store.get_balance(user.id, "install-1"))
    assert (b.daily_remaining, b.resets_at) == (300, dt(2026, 12, 8))
    assert run(store.debit(user.id, "install-1", 10, "s1:1")).by_bucket == {"daily": 10}


def test_store_signing_out_or_reinstalling_never_refills():
    store, clock, user = new_store()
    run(store.debit(user.id, "install-1", 1000, "s1:0"))
    # account deleted, then the same install signs in again as a new anonymous user
    run(store.delete_user(user.id))
    again = run(store.device_sign_in("install-1", "ios", "1.0"))
    assert again.id != user.id
    b = run(store.get_balance(again.id, "install-1"))
    assert (b.daily_remaining, b.welcome_remaining) == (0, 800)
    assert all(r.user_id is None and r.install_hash == "install-1" for r in store.ledger)


def test_store_debit_for_missing_user_fails():
    store, clock, user = new_store()
    with pytest.raises(StoreError):
        run(store.debit("nobody", "install-1", 5, "s1:0"))
