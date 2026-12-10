"""One behaviour suite for every Store implementation.

Always runs against MemoryStore. When ORIS_TEST_PG_DSN points at a Postgres
with every file in migrations/ applied, the same tests also run against
SupabaseStore talking to the real SQL functions (see README, "SQL parity
tests"), plus a randomized Memory-vs-SQL comparison at the bottom.
"""

from __future__ import annotations

import os
import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import pytest

from app.metering import Limits
from app.models import NotificationMeta, StoreConfig, TransactionUpdate, hash_subject
from app.store import MemoryStore, StoreError, SupabaseStore
from app.store import base

from .conftest import T0, FakeClock

UTC = timezone.utc
PG_DSN = os.environ.get("ORIS_TEST_PG_DSN", "")
KINDS = ["memory"] + (["postgres"] if PG_DSN else [])
CONFIG = StoreConfig()
I1, I2, I3 = "hash-install-1", "hash-install-2", "hash-install-3"


class Harness:
    def __init__(self, kind: str, clock: FakeClock, config: StoreConfig = CONFIG) -> None:
        self.kind = kind
        self.clock = clock
        self.pg = None
        if kind == "memory":
            self.store: Any = MemoryStore(config, clock=clock)
        else:
            from .pg_rpc import PgRpc

            self.pg = PgRpc(PG_DSN)
            self.pg.reset()
            self.store = SupabaseStore(config=config, clock=clock, rpc=self.pg)

    def ledger(self) -> list[dict]:
        """Ledger rows in insertion order."""
        if self.pg is None:
            return [
                dict(kind=r.kind, bucket=r.bucket, seconds=r.seconds, user_id=r.user_id,
                     install_hash=r.install_hash, entitlement_id=r.entitlement_id,
                     idempotency_key=r.idempotency_key)
                for r in self.store.ledger
            ]
        rows = self.pg.query(
            "select kind, bucket, seconds, user_id::text, install_hash, entitlement_id, idempotency_key "
            "from usage_ledger order by id"
        )
        keys = ("kind", "bucket", "seconds", "user_id", "install_hash", "entitlement_id", "idempotency_key")
        return [dict(zip(keys, row)) for row in rows]

    def count(self, table: str, user_id: Optional[str] = None) -> int:
        if self.pg is None:
            data = getattr(self.store, table)
            items = data.values() if isinstance(data, dict) else data
            if user_id is None:
                return len(items)
            return sum(1 for item in items if item.get("user_id") == user_id)
        if user_id is None:
            return self.pg.query(f"select count(*) from {table}")[0][0]
        return self.pg.query(f"select count(*) from {table} where user_id = %s", (user_id,))[0][0]

    def add_promo(self, code: str, **row: Any) -> None:
        """Add a promo code the way it is added for real: a row, by hand."""
        if self.pg is None:
            self.store.add_promo_code(code, **row)
            return
        cols = ["code", *row]
        self.pg.query(
            f"insert into promo_codes ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))}) returning code",
            (code, *row.values()),
        )

    async def close(self) -> None:
        await self.store.aclose()


@pytest.fixture(params=KINDS)
async def h(request, clock):
    harness = Harness(request.param, clock)
    yield harness
    await harness.close()


def tx(
    otid: str = "1000",
    *,
    plan: str = "monthly",
    purchase: datetime = T0,
    days: float = 30,
    txid: Optional[str] = None,
    **kw: Any,
) -> TransactionUpdate:
    return TransactionUpdate(
        original_transaction_id=otid,
        transaction_id=txid or f"{otid}-{int(purchase.timestamp())}",
        product_id=f"com.xectalabs.oris.premium.{plan}",
        plan=plan,
        purchase_date=purchase,
        expires_at=purchase + timedelta(days=days),
        environment="Xcode",
        **kw,
    )


def session(sid: Optional[str] = None, started: datetime = T0, title: str = "Cafe") -> dict:
    return {
        "id": sid or str(uuid.uuid4()),
        "source": "en",
        "target": "es",
        "started_at": started,
        "seconds": 42,
        "title": title,
        "turns": [
            {"id": "t1", "speaker": "you", "from": "en", "to": "es", "source": "Hi", "translation": "Hola"}
        ],
    }


# ------------------------------------------------------------------ identity


async def test_device_sign_in_is_stable_per_install(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    again = await h.store.device_sign_in(I1, "ios", "1.1")
    other = await h.store.device_sign_in(I2, "ios", "1.0")
    assert a.id == again.id and a.is_anonymous
    assert other.id != a.id
    assert a.referral_code.startswith("ORIS-") and len(a.referral_code) == 11
    assert a.referral_code != other.referral_code
    assert a.created_at == T0
    assert (await h.store.get_user(a.id)) == a
    assert await h.store.get_user(str(uuid.uuid4())) is None


async def test_apple_sign_in_upgrades_the_anonymous_user_in_place(h):
    anon = await h.store.device_sign_in(I1, "ios", "1.0")
    await h.store.debit(anon.id, I1, 120, "s:0")
    await h.store.upsert_session(anon.id, session())
    user = await h.store.apple_sign_in(I1, "apple-sub-1", "a@example.com", "Ada")
    assert user.id == anon.id  # same row: sessions and usage simply stay
    assert (user.is_anonymous, user.email, user.name) == (False, "a@example.com", "Ada")
    assert (await h.store.get_balance(user.id, I1)).welcome_remaining == 1680
    assert len(await h.store.list_sessions(user.id, None)) == 1
    # the install no longer has an anonymous user: device auth makes a new one,
    # and it does not get a refill
    fresh = await h.store.device_sign_in(I1, "ios", "1.0")
    assert fresh.id != user.id and fresh.is_anonymous
    assert (await h.store.get_balance(fresh.id, I1)).welcome_remaining == 1680


async def test_apple_sign_in_without_prior_device_user_creates_one(h):
    user = await h.store.apple_sign_in(I1, "apple-sub-1", None, None)
    assert not user.is_anonymous and user.email is None
    again = await h.store.apple_sign_in(I2, "apple-sub-1", "new@example.com", "Late Name")
    assert again.id == user.id
    assert (again.email, again.name) == ("new@example.com", "Late Name")


async def test_apple_sign_in_merges_anonymous_user_into_existing_account(h):
    # the Apple account, created on phone 1
    await h.store.device_sign_in(I1, "ios", "1.0")
    apple = await h.store.apple_sign_in(I1, "apple-sub-1", "a@example.com", "Ada")
    await h.store.upsert_session(apple.id, session(title="old"))
    # phone 2: an anonymous user with a session, usage, bonus and a subscription
    anon = await h.store.device_sign_in(I2, "ios", "1.0")
    await h.store.upsert_session(anon.id, session(title="new"))
    await h.store.grant_bonus(anon.id, 900, "pack:1", "pack")
    await h.store.debit(anon.id, I2, 1900, "s:0")  # 1800 welcome, 100 bonus
    await h.store.apply_transaction(tx("2000", plan="trip", days=7), user_id=anon.id)

    merged = await h.store.apple_sign_in(I2, "apple-sub-1", None, "Ignored")
    assert merged.id == apple.id
    assert (merged.email, merged.name) == ("a@example.com", "Ada")
    assert await h.store.get_user(anon.id) is None
    titles = sorted(s["title"] for s in await h.store.list_sessions(apple.id, None))
    assert titles == ["new", "old"]
    # bonus seconds moved (900 granted - 100 spent); the trip pass moved too
    b = await h.store.get_balance(apple.id, I1)
    assert (b.plan, b.bonus_remaining) == ("trip", 800)
    assert [e.original_transaction_id for e in await h.store.list_entitlements(apple.id)] == ["2000"]
    # the anonymous user's daily/welcome rows are anonymised, still tied to install 2
    rows = [r for r in h.ledger() if r["bucket"] in ("daily", "welcome")]
    assert rows and all(r["user_id"] is None and r["install_hash"] == I2 for r in rows)


async def test_delete_user_keeps_an_anonymised_ledger(h):
    user = await h.store.device_sign_in(I1, "ios", "1.0")
    await h.store.debit(user.id, I1, 400, "s:0")
    await h.store.upsert_session(user.id, session())
    await h.store.add_feedback(user.id, "hello", None, None)
    await h.store.insert_refresh_token(
        token_hash="hash-a", user_id=user.id, install_hash=I1,
        family_id=str(uuid.uuid4()), expires_at=T0 + timedelta(days=60),
    )
    await h.store.apply_transaction(tx("3000"), user_id=user.id)

    await h.store.delete_user(user.id)

    assert await h.store.get_user(user.id) is None
    assert h.count("sessions") == 0 and h.count("feedback") == 0 and h.count("refresh_tokens") == 0
    rows = h.ledger()
    assert sum(r["seconds"] for r in rows) == 400
    assert all(r["user_id"] is None and r["install_hash"] == I1 for r in rows)
    rotated = await h.store.rotate_refresh_token(
        old_hash="hash-a", new_hash="hash-b", new_expires_at=T0 + timedelta(days=60)
    )
    assert rotated.status == "invalid"
    # same install signs in again: new user, old usage still counts, and the
    # paid subscription can be restored onto the new account
    again = await h.store.device_sign_in(I1, "ios", "1.0")
    b = await h.store.get_balance(again.id, I1)
    assert again.id != user.id and (b.daily_remaining, b.welcome_remaining) == (0, 1400)
    await h.store.apply_transaction(tx("3000"), user_id=again.id)
    assert (await h.store.get_balance(again.id, I1)).plan == "monthly"


# ------------------------------------------------------------ refresh tokens


async def test_refresh_rotation_and_reuse_revokes_family(h):
    user = await h.store.device_sign_in(I1, "ios", "1.0")
    family = str(uuid.uuid4())
    exp = T0 + timedelta(days=60)
    await h.store.insert_refresh_token(
        token_hash="r1", user_id=user.id, install_hash=I1, family_id=family, expires_at=exp
    )
    ok = await h.store.rotate_refresh_token(old_hash="r1", new_hash="r2", new_expires_at=exp)
    assert (ok.status, ok.user_id, ok.install_hash, ok.family_id) == ("ok", user.id, I1, family)
    ok2 = await h.store.rotate_refresh_token(old_hash="r2", new_hash="r3", new_expires_at=exp)
    assert ok2.status == "ok"
    # replaying r1 (already used) kills the whole family, including the live r3
    reuse = await h.store.rotate_refresh_token(old_hash="r1", new_hash="rX", new_expires_at=exp)
    assert reuse.status == "reused"
    dead = await h.store.rotate_refresh_token(old_hash="r3", new_hash="r4", new_expires_at=exp)
    assert dead.status == "revoked"
    unknown = await h.store.rotate_refresh_token(old_hash="nope", new_hash="r5", new_expires_at=exp)
    assert unknown.status == "invalid"


async def test_refresh_token_expiry_and_family_revocation(h):
    user = await h.store.device_sign_in(I1, "ios", "1.0")
    fam_a, fam_b = str(uuid.uuid4()), str(uuid.uuid4())
    await h.store.insert_refresh_token(
        token_hash="a1", user_id=user.id, install_hash=I1, family_id=fam_a,
        expires_at=T0 + timedelta(days=1),
    )
    await h.store.insert_refresh_token(
        token_hash="b1", user_id=user.id, install_hash=I1, family_id=fam_b,
        expires_at=T0 + timedelta(days=60),
    )
    await h.store.revoke_refresh_family(fam_b)
    far = T0 + timedelta(days=90)
    assert (await h.store.rotate_refresh_token(old_hash="b1", new_hash="b2", new_expires_at=far)).status == "revoked"
    h.clock.advance(days=1)
    assert (await h.store.rotate_refresh_token(old_hash="a1", new_hash="a2", new_expires_at=far)).status == "expired"


# --------------------------------------------------------------------- usage


async def test_debit_spend_order_idempotency_and_zero_rows(h):
    user = await h.store.device_sign_in(I1, "ios", "1.0")
    await h.store.grant_bonus(user.id, 60, "pack:1", "pack")
    first = await h.store.debit(user.id, I1, 1830, "s1:0")
    assert (first.debited, first.replayed) == (1830, False)
    assert first.by_bucket == {"welcome": 1800, "bonus": 30}
    assert first.balance.remaining == 30 and first.balance.used_today == 1830
    replay = await h.store.debit(user.id, I1, 1830, "s1:0")
    assert (replay.debited, replay.replayed, replay.by_bucket) == (1830, True, first.by_bucket)
    over = await h.store.debit(user.id, I1, 100, "s1:1")
    assert (over.debited, over.by_bucket, over.balance.remaining) == (30, {"bonus": 30}, 0)
    empty = await h.store.debit(user.id, I1, 100, "s1:2")
    assert (empty.debited, empty.replayed, empty.by_bucket) == (0, False, {})
    debits = [(r["idempotency_key"], r["bucket"], r["seconds"]) for r in h.ledger() if r["kind"] == "debit"]
    assert debits == [
        ("s1:0", "welcome", 1800), ("s1:0", "bonus", 30),
        ("s1:1", "bonus", 30), ("s1:2", "bonus", 0),
    ]
    # the spent zero-second key can never charge later
    await h.store.grant_bonus(user.id, 500, "pack:2", "pack")
    late = await h.store.debit(user.id, I1, 100, "s1:2")
    assert (late.debited, late.replayed, late.balance.bonus_remaining) == (0, True, 500)
    assert await h.store.grant_bonus(user.id, 500, "pack:2", "pack") is False


async def test_debit_rejects_bad_input(h):
    user = await h.store.device_sign_in(I1, "ios", "1.0")
    with pytest.raises(StoreError):
        await h.store.debit(user.id, I1, -1, "s:0")
    with pytest.raises(StoreError):
        await h.store.debit(user.id, I1, 5, "")
    with pytest.raises(StoreError):
        await h.store.debit(str(uuid.uuid4()), I1, 5, "s:0")
    with pytest.raises(StoreError):
        await h.store.get_balance(str(uuid.uuid4()), I1)
    assert h.ledger() == []


async def test_daily_resets_at_utc_midnight_and_max_rule(h):
    h.clock.set(datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC))
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    used_up = await h.store.debit(a.id, I1, 1800, "w:0")
    assert (used_up.balance.remaining, used_up.balance.phase, used_up.balance.welcome_today) == (0, "daily", 1800)
    h.clock.set(datetime(2026, 12, 6, 23, 59, 30, tzinfo=UTC))
    await h.store.debit(a.id, I1, 200, "s:0")
    b = await h.store.get_balance(a.id, I1)
    assert (b.daily_remaining, b.resets_at) == (100, datetime(2026, 12, 7, tzinfo=UTC))
    # the same person on another install, and another person on this install
    assert (await h.store.get_balance(a.id, I2)).daily_remaining == 100
    other = await h.store.device_sign_in(I2, "ios", "1.0")
    assert (await h.store.get_balance(other.id, I1)).daily_remaining == 100
    assert (await h.store.get_balance(other.id, I2)).welcome_remaining == 1800
    h.clock.set(datetime(2026, 12, 7, 0, 0, 0, tzinfo=UTC))
    b = await h.store.get_balance(a.id, I1)
    assert (b.daily_remaining, b.used_today, b.resets_at) == (300, 0, datetime(2026, 12, 8, tzinfo=UTC))


async def test_paid_plan_spend_order_period_and_per_entitlement_usage(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    await h.store.grant_bonus(a.id, 100, "pack:1", "pack")
    purchase = datetime(2027, 1, 31, 10, 30, tzinfo=UTC)
    h.clock.set(purchase + timedelta(hours=1))
    await h.store.apply_transaction(tx("4000", plan="annual", purchase=purchase, days=365), user_id=a.id)
    b = await h.store.get_balance(a.id, I1)
    assert (b.plan, b.period, b.allowance_seconds, b.remaining) == ("annual", "month", 36000, 36100)
    assert (b.period_start, b.resets_at) == (purchase, datetime(2027, 2, 28, 10, 30, tzinfo=UTC))
    spent = await h.store.debit(a.id, I1, 36050, "s:0")
    assert spent.by_bucket == {"plan": 36000, "bonus": 50}
    assert [r["entitlement_id"] for r in h.ledger() if r["kind"] == "debit"] == ["4000", None]
    # the free buckets were not touched while paid
    assert (spent.balance.daily_remaining, spent.balance.welcome_remaining) == (0, 1800)
    # next billing month: plan refills, anchored on Jan 31 -> Feb 28 -> Mar 31
    h.clock.set(datetime(2027, 2, 28, 10, 30, tzinfo=UTC))
    b = await h.store.get_balance(a.id, I1)
    assert (b.plan_remaining, b.bonus_remaining) == (36000, 50)
    assert (b.period_start, b.resets_at) == (
        datetime(2027, 2, 28, 10, 30, tzinfo=UTC), datetime(2027, 3, 31, 10, 30, tzinfo=UTC))
    # "restore" on a second account moves the subscription but not a fresh allowance
    await h.store.debit(a.id, I1, 1000, "s:1")
    other = await h.store.device_sign_in(I2, "ios", "1.0")
    await h.store.apply_transaction(tx("4000", plan="annual", purchase=purchase, days=365), user_id=other.id)
    assert (await h.store.get_balance(other.id, I2)).plan_remaining == 35000
    assert (await h.store.get_balance(a.id, I1)).plan == "free"


async def test_trip_pass_is_a_month(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    await h.store.apply_transaction(tx("5000", plan="trip", days=31), user_id=a.id)
    h.clock.advance(days=10)
    b = await h.store.get_balance(a.id, I1)
    assert (b.plan, b.period, b.allowance_seconds, b.resets_at) == ("trip", "month", 10800, T0 + timedelta(days=31))
    assert (await h.store.debit(a.id, I1, 11000, "s:0")).debited == 10800
    h.clock.advance(days=8)  # it used to refill every 7 days
    assert (await h.store.get_balance(a.id, I1)).plan_remaining == 0
    h.clock.set(T0 + timedelta(days=31))
    assert (await h.store.get_balance(a.id, I1)).plan == "free"


# -------------------------------------------------------------- entitlements


async def test_apply_transaction_state_machine(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    assert await h.store.apply_transaction(tx("6000"), user_id=a.id) == base.TX_APPLIED
    assert await h.store.apply_transaction(tx("6000"), user_id=a.id) == base.TX_APPLIED  # idempotent
    ents = await h.store.list_entitlements(a.id)
    assert len(ents) == 1 and ents[0].expires_at == T0 + timedelta(days=30) and ents[0].auto_renew

    # renewal notification: a newer period replaces the stored one
    renew_at = T0 + timedelta(days=30)
    note = NotificationMeta("uuid-renew", "DID_RENEW")
    renewal = tx("6000", purchase=renew_at, auto_renew=True, grace_mode="clear")
    assert await h.store.apply_transaction(renewal, notification=note) == base.TX_APPLIED
    ent = (await h.store.list_entitlements(a.id))[0]
    assert (ent.purchase_date, ent.expires_at) == (renew_at, renew_at + timedelta(days=30))
    assert ent.user_id == a.id  # a notification never moves ownership

    # the same notification again changes nothing, even if the payload differs
    tampered = tx("6000", purchase=renew_at + timedelta(days=999), revoked_at=renew_at)
    assert await h.store.apply_transaction(tampered, notification=note) == base.TX_DUPLICATE
    assert (await h.store.list_entitlements(a.id))[0] == ent

    # an OLDER transaction (late or out of order) cannot roll the period back,
    # and a refund of that older period does not revoke the current one
    stale = tx("6000", revoked_at=T0 + timedelta(days=1))
    await h.store.apply_transaction(stale, notification=NotificationMeta("uuid-old-refund", "REFUND"))
    ent2 = (await h.store.list_entitlements(a.id))[0]
    assert (ent2.purchase_date, ent2.revoked_at) == (renew_at, None)

    # auto-renew switched off
    off = tx("6000", purchase=renew_at, auto_renew=False)
    await h.store.apply_transaction(off, notification=NotificationMeta("uuid-off", "DID_CHANGE_RENEWAL_STATUS"))
    assert (await h.store.list_entitlements(a.id))[0].auto_renew is False

    # billing retry with a grace period, then the grace period ends
    h.clock.set(renew_at + timedelta(days=30, hours=1))
    assert (await h.store.get_balance(a.id, I1)).plan == "free"
    grace_until = renew_at + timedelta(days=36)
    grace = tx("6000", purchase=renew_at, grace_mode="set", grace_expires_at=grace_until)
    await h.store.apply_transaction(grace, notification=NotificationMeta("uuid-grace", "DID_FAIL_TO_RENEW", "GRACE_PERIOD"))
    assert (await h.store.get_balance(a.id, I1)).plan == "monthly"
    over = tx("6000", purchase=renew_at, grace_mode="clear", cap_expiry=True)
    await h.store.apply_transaction(over, notification=NotificationMeta("uuid-grace-over", "GRACE_PERIOD_EXPIRED"))
    assert (await h.store.get_balance(a.id, I1)).plan == "free"

    # a refund of the current period revokes; a later purchase un-revokes
    h.clock.set(renew_at + timedelta(days=40))
    newest = renew_at + timedelta(days=40)
    await h.store.apply_transaction(tx("6000", purchase=newest), user_id=a.id)
    assert (await h.store.get_balance(a.id, I1)).plan == "monthly"
    refund = tx("6000", purchase=newest, revoked_at=newest + timedelta(hours=1))
    await h.store.apply_transaction(refund, notification=NotificationMeta("uuid-refund", "REFUND"))
    assert (await h.store.get_balance(a.id, I1)).plan == "free"
    assert (await h.store.list_entitlements(a.id))[0].revoked_at == newest + timedelta(hours=1)
    again = newest + timedelta(days=2)
    await h.store.apply_transaction(tx("6000", purchase=again), user_id=a.id)
    assert (await h.store.list_entitlements(a.id))[0].revoked_at is None


async def test_expired_notification_caps_expiry_at_now(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    await h.store.apply_transaction(tx("7000"), user_id=a.id)
    h.clock.advance(days=3)
    expired = tx("7000", cap_expiry=True, grace_mode="clear")  # payload still says "30 days"
    await h.store.apply_transaction(expired, notification=NotificationMeta("uuid-exp", "EXPIRED"))
    ent = (await h.store.list_entitlements(a.id))[0]
    assert ent.expires_at == h.clock()
    assert (await h.store.get_balance(a.id, I1)).plan == "free"


async def test_notification_attaches_by_app_account_token_only_when_unowned(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    b = await h.store.device_sign_in(I2, "ios", "1.0")
    # first sight of a purchase is a notification: appAccountToken names the buyer
    await h.store.apply_transaction(
        tx("8000", app_account_token=a.id), notification=NotificationMeta("uuid-1", "SUBSCRIBED"))
    assert (await h.store.get_balance(a.id, I1)).plan == "monthly"
    # a token for someone else never steals an owned entitlement
    await h.store.apply_transaction(
        tx("8000", app_account_token=b.id), notification=NotificationMeta("uuid-2", "DID_RENEW"))
    assert (await h.store.get_balance(b.id, I2)).plan == "free"
    # a token that is not a known user leaves it unowned until someone restores
    await h.store.apply_transaction(
        tx("8001", app_account_token=str(uuid.uuid4())), notification=NotificationMeta("uuid-3", "SUBSCRIBED"))
    assert h.count("entitlements") == 2
    assert len(await h.store.list_entitlements(a.id)) == 1
    # record-only notifications are remembered too
    assert await h.store.record_notification(NotificationMeta("uuid-test", "TEST")) is True
    assert await h.store.record_notification(NotificationMeta("uuid-test", "TEST")) is False
    assert await h.store.record_notification(NotificationMeta("uuid-1", "SUBSCRIBED")) is False
    with pytest.raises(StoreError):
        await h.store.apply_transaction(tx("8002"), user_id=str(uuid.uuid4()))


# ------------------------------------------------------------------ sessions


async def test_sessions_crud_and_ownership(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    b = await h.store.device_sign_in(I2, "ios", "1.0")
    s1 = session(started=T0 - timedelta(days=2), title="first")
    s2 = session(started=T0 - timedelta(days=1), title="second")
    assert await h.store.upsert_session(a.id, s1) == base.SESSION_OK
    h.clock.advance(minutes=10)
    assert await h.store.upsert_session(a.id, s2) == base.SESSION_OK
    listed = await h.store.list_sessions(a.id, None)
    assert [s["title"] for s in listed] == ["second", "first"]  # newest first
    assert listed[0]["started_at"] == T0 - timedelta(days=1)
    assert listed[0]["turns"] == s2["turns"] and listed[0]["seconds"] == 42
    assert set(listed[0]) == {"id", "source", "target", "started_at", "seconds", "title", "turns"}
    # since = changed after that instant
    assert [s["title"] for s in await h.store.list_sessions(a.id, T0 + timedelta(minutes=5))] == ["second"]
    assert await h.store.list_sessions(a.id, h.clock()) == []
    # upsert replaces
    h.clock.advance(minutes=10)
    await h.store.upsert_session(a.id, {**s1, "title": "renamed", "turns": []})
    renamed = [s for s in await h.store.list_sessions(a.id, None) if s["id"] == s1["id"]][0]
    assert (renamed["title"], renamed["turns"]) == ("renamed", [])
    assert [s["title"] for s in await h.store.list_sessions(a.id, T0 + timedelta(minutes=15))] == ["renamed"]
    # ownership
    assert await h.store.upsert_session(b.id, {**s1, "title": "stolen"}) == base.SESSION_FORBIDDEN
    await h.store.delete_session(b.id, s1["id"])  # not theirs: nothing happens
    assert await h.store.list_sessions(b.id, None) == []
    assert len(await h.store.list_sessions(a.id, None)) == 2
    await h.store.delete_session(a.id, s1["id"])
    await h.store.delete_session(a.id, s1["id"])  # idempotent
    assert [s["title"] for s in await h.store.list_sessions(a.id, None)] == ["second"]
    await h.store.upsert_session(b.id, session(title="b's"))
    await h.store.delete_all_sessions(a.id)
    assert await h.store.list_sessions(a.id, None) == []
    assert len(await h.store.list_sessions(b.id, None)) == 1


# ----------------------------------------------------------------- referrals


async def test_referral_rules(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    b = await h.store.device_sign_in(I2, "ios", "1.0")
    summary = await h.store.referral_summary(a.id, I1)
    assert (summary.code, summary.claimed, summary.can_claim) == (a.referral_code, 0, True)

    assert await h.store.claim_referral(b.id, I2, "ORIS-NOPE00") == base.CLAIM_INVALID_CODE
    assert await h.store.claim_referral(b.id, I2, b.referral_code) == base.CLAIM_OWN_CODE
    assert await h.store.claim_referral(b.id, I2, f"  {a.referral_code.lower()} ") == base.CLAIM_OK
    # both people got the bonus
    assert (await h.store.get_balance(a.id, I1)).bonus_remaining == 1800
    assert (await h.store.get_balance(b.id, I2)).bonus_remaining == 1800
    assert (await h.store.referral_summary(a.id, I1)).claimed == 1
    assert (await h.store.referral_summary(b.id, I2)).can_claim is False
    # one claim per user ...
    c = await h.store.device_sign_in(I3, "ios", "1.0")
    assert await h.store.claim_referral(b.id, I2, c.referral_code) == base.CLAIM_ALREADY
    assert await h.store.claim_referral(b.id, I3, c.referral_code) == base.CLAIM_ALREADY
    # ... and per install, even for a different user on that install
    assert await h.store.claim_referral(c.id, I2, a.referral_code) == base.CLAIM_ALREADY
    assert (await h.store.referral_summary(c.id, I2)).can_claim is False
    assert (await h.store.get_balance(a.id, I1)).bonus_remaining == 1800
    # a referrer may themselves claim somebody else's code
    assert await h.store.claim_referral(a.id, I1, c.referral_code) == base.CLAIM_OK
    assert (await h.store.get_balance(a.id, I1)).bonus_remaining == 3600
    assert (await h.store.get_balance(c.id, I3)).bonus_remaining == 1800


async def test_referral_window_is_14_days_from_first_use(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    b = await h.store.device_sign_in(I2, "ios", "1.0")
    h.clock.advance(days=14)
    assert (await h.store.referral_summary(b.id, I2)).can_claim is True
    h.clock.advance(seconds=1)
    assert (await h.store.referral_summary(b.id, I2)).can_claim is False
    assert await h.store.claim_referral(b.id, I2, a.referral_code) == base.CLAIM_WINDOW_CLOSED
    # a new account on an old install does not reopen the window
    await h.store.delete_user(b.id)
    reborn = await h.store.device_sign_in(I2, "ios", "1.0")
    assert await h.store.claim_referral(reborn.id, I2, a.referral_code) == base.CLAIM_WINDOW_CLOSED
    # a brand-new install can claim
    c = await h.store.device_sign_in(I3, "ios", "1.0")
    assert await h.store.claim_referral(c.id, I3, a.referral_code) == base.CLAIM_OK


async def test_deleting_an_account_does_not_free_the_install_to_claim_again(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    b = await h.store.device_sign_in(I2, "ios", "1.0")
    assert await h.store.claim_referral(b.id, I2, a.referral_code) == base.CLAIM_OK
    await h.store.delete_user(b.id)
    reborn = await h.store.device_sign_in(I2, "ios", "1.0")
    assert await h.store.claim_referral(reborn.id, I2, a.referral_code) == base.CLAIM_ALREADY
    assert (await h.store.get_balance(reborn.id, I2)).bonus_remaining == 0
    assert (await h.store.referral_summary(a.id, I1)).claimed == 1


# ------------------------------------------------------------------ feedback


async def test_feedback_daily_limit(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    b = await h.store.device_sign_in(I2, "ios", "1.0")
    h.clock.set(datetime(2026, 12, 6, 23, 0, tzinfo=UTC))
    contexts = [None, {"screen": "live", "n": 1}, "plain text", ["a", "b"], 7]
    for i in range(5):
        assert await h.store.add_feedback(a.id, f"note {i}", "a@example.com", contexts[i]) is True
    assert await h.store.add_feedback(a.id, "one too many", None, None) is False
    assert await h.store.add_feedback(b.id, "someone else", None, None) is True
    h.clock.set(datetime(2026, 12, 7, 0, 0, tzinfo=UTC))
    assert await h.store.add_feedback(a.id, "new day", None, None) is True
    assert h.count("feedback", a.id) == 6


# --------------------------------------------- tap to clarify (v1.1, 002 SQL)


async def test_free_clarify_allowance_is_three_per_user_and_per_install(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    assert await h.store.clarify_free_remaining(a.id, I1) == 3
    assert [await h.store.use_free_clarify(a.id, I1) for _ in range(4)] == [2, 1, 0, None]
    assert await h.store.clarify_free_remaining(a.id, I1) == 0
    assert h.count("clarify_uses") == 3  # the refused one wrote nothing

    # the same user on another install: the user's own use counts there too
    assert await h.store.clarify_free_remaining(a.id, I2) == 0
    assert await h.store.use_free_clarify(a.id, I2) is None
    # another user on the first install: the install's use counts
    b = await h.store.apple_sign_in(I3, "apple-sub-b", None, None)
    assert await h.store.clarify_free_remaining(b.id, I3) == 3
    assert await h.store.clarify_free_remaining(b.id, I1) == 0
    # the larger "used" figure wins: b used 1 elsewhere, install 2 has seen 0
    assert await h.store.use_free_clarify(b.id, I3) == 2
    assert await h.store.clarify_free_remaining(b.id, I2) == 2


async def test_free_clarify_use_survives_account_deletion_and_merge(h):
    anon = await h.store.device_sign_in(I1, "ios", "1.0")
    assert await h.store.use_free_clarify(anon.id, I1) == 2
    assert await h.store.use_free_clarify(anon.id, I1) == 1
    await h.store.delete_user(anon.id)
    assert h.count("clarify_uses") == 2 and h.count("clarify_uses", anon.id) == 0  # kept, anonymised
    again = await h.store.device_sign_in(I1, "ios", "1.0")
    assert again.id != anon.id and await h.store.clarify_free_remaining(again.id, I1) == 1

    # signing in to an existing Apple account: the anonymous user's uses stay with the install
    existing = await h.store.apple_sign_in(I2, "apple-sub-1", None, None)
    assert await h.store.use_free_clarify(again.id, I1) == 0
    merged = await h.store.apple_sign_in(I1, "apple-sub-1", None, None)
    assert merged.id == existing.id
    assert await h.store.clarify_free_remaining(merged.id, I1) == 0  # this install is used up
    assert await h.store.clarify_free_remaining(merged.id, I2) == 3  # the account itself used none

    # upgrading an anonymous user in place keeps its uses (same user id)
    fresh = await h.store.device_sign_in(I3, "ios", "1.0")
    assert await h.store.use_free_clarify(fresh.id, I3) == 2
    upgraded = await h.store.apple_sign_in(I3, "apple-sub-2", None, None)
    assert upgraded.id == fresh.id and await h.store.clarify_free_remaining(upgraded.id, "elsewhere") == 2


async def test_free_clarify_limit_is_configurable_and_unknown_users_are_errors(clock):
    for kind in KINDS:
        harness = Harness(kind, clock, StoreConfig(clarify_free_total=1))
        try:
            user = await harness.store.device_sign_in(I1, "ios", "1.0")
            assert await harness.store.clarify_free_remaining(user.id, I1) == 1
            assert await harness.store.use_free_clarify(user.id, I1) == 0
            assert await harness.store.use_free_clarify(user.id, I1) is None
            ghost = str(uuid.uuid4())
            with pytest.raises(StoreError):
                await harness.store.clarify_free_remaining(ghost, I1)
            with pytest.raises(StoreError):
                await harness.store.use_free_clarify(ghost, I1)
        finally:
            await harness.close()


# ---------------------------------------------------------- farming free minutes


async def test_deleting_the_account_never_restarts_the_welcome_on_any_phone(h):
    user = await h.store.apple_sign_in(I1, "apple-sub-1", None, None)
    await h.store.debit(user.id, I1, 1800, "s:0")
    await h.store.delete_user(user.id)
    # same Apple account, fresh sign-up, brand-new phone
    again = await h.store.apple_sign_in(I2, "apple-sub-1", None, None)
    assert again.id != user.id
    b = await h.store.get_balance(again.id, I2)
    assert (b.remaining, b.welcome_remaining, b.welcome_today) == (0, 0, 1800)
    h.clock.advance(days=1)
    assert (await h.store.get_balance(again.id, I2)).remaining == 300
    # ... and the daily ones are used up for both phones at once
    await h.store.debit(again.id, I2, 300, "s:1")
    await h.store.delete_user(again.id)
    third = await h.store.apple_sign_in(I3, "apple-sub-1", None, None)
    assert (await h.store.get_balance(third.id, I3)).remaining == 0
    # a different Apple account on the phone that already had its minutes
    puppet = await h.store.apple_sign_in(I1, "apple-sub-2", None, None)
    assert (await h.store.get_balance(puppet.id, I1)).welcome_remaining == 0


async def test_install_access_states(h):
    subject = hash_subject("apple-sub-1")
    user = await h.store.apple_sign_in(I1, "apple-sub-1", None, None)
    assert await h.store.install_access(I1) is None
    assert await h.store.subject_had_trial(subject) is False
    for state, expected in [("unverified", 300), ("spent", 300), ("granted", 1800)]:
        await h.store.set_install_access(I1, state, subject)
        assert await h.store.install_access(I1) == state
        assert (await h.store.get_balance(user.id, I1)).remaining == expected
    assert await h.store.subject_had_trial(subject) is True
    with pytest.raises(StoreError):
        await h.store.set_install_access(I1, "nonsense", subject)


async def test_a_block_outlives_the_account_and_leaves_paid_time_alone(h):
    user = await h.store.apple_sign_in(I1, "apple-sub-1", None, None)
    await h.store.grant_bonus(user.id, 600, "pack:1", "pack")
    await h.store.debit(user.id, I1, 10, "s:0")
    await h.store.debit(user.id, I2, 10, "s:1")
    assert await h.store.block_user(user.id, "farming") == 3  # two installs and the Apple account
    b = await h.store.get_balance(user.id, I1)
    assert (b.remaining, b.access) == (0, "blocked")
    assert (await h.store.debit(user.id, I1, 10, "s:2")).debited == 0
    await h.store.set_install_access(I1, "granted", None)  # a later device check cannot lift it
    assert await h.store.install_access(I1) == "blocked"
    await h.store.delete_user(user.id)
    h.clock.advance(days=2)
    back = await h.store.apple_sign_in(I3, "apple-sub-1", None, None)  # same Apple account, new phone
    assert (await h.store.get_balance(back.id, I3)).remaining == 0
    puppet = await h.store.apple_sign_in(I2, "apple-sub-2", None, None)  # new Apple account, same phone
    assert (await h.store.get_balance(puppet.id, I2)).remaining == 0
    await h.store.apply_transaction(tx("7000", purchase=h.clock()), user_id=back.id)
    assert (await h.store.get_balance(back.id, I3)).remaining == 36000
    with pytest.raises(StoreError):
        await h.store.block_user(str(uuid.uuid4()), "nobody")


async def test_apple_token_and_deletion_reason(h):
    user = await h.store.apple_sign_in(I1, "apple-sub-1", None, None)
    assert await h.store.apple_token(user.id) is None
    await h.store.save_apple_token(user.id, "r1")
    await h.store.save_apple_token(user.id, "r2")
    assert await h.store.apple_token(user.id) == "r2"
    await h.store.add_deletion_reason("price", None, "free", 3)
    await h.store.delete_user(user.id)
    assert await h.store.apple_token(user.id) is None
    assert h.count("deletion_reasons") == 1 and h.count("apple_tokens") == 0


# ---------------------------------------------- Memory vs SQL, randomized


if PG_DSN:  # only collected when a Postgres is available (no skips in the default run)

    @pytest.mark.parametrize("seed", range(1, int(os.environ.get("ORIS_PARITY_SEEDS", "6")) + 1))
    async def test_memory_and_sql_agree_on_random_histories(seed):
        """Drive both stores with the same random history and compare every balance."""
        rng = random.Random(seed)
        clock = FakeClock(datetime(2027, 1, 28, 22, 0, tzinfo=UTC) + timedelta(hours=rng.randrange(72)))
        config = StoreConfig(limits=Limits(welcome_seconds=900, daily_seconds=300, plan_seconds=5000, trip_seconds=2000))
        mem, sql = Harness("memory", clock, config), Harness("postgres", clock, config)
        installs = [f"hash-{i}" for i in range(4)]
        users: list[tuple[str, str]] = []  # (memory id, sql id)
        for inst in installs[:3]:
            users.append(((await mem.store.device_sign_in(inst, "ios", "1")).id,
                          (await sql.store.device_sign_in(inst, "ios", "1")).id))
        otids = ["900", "901", "902"]
        purchases: dict[str, datetime] = {}

        async def compare() -> None:
            for mem_id, sql_id in users:
                for inst in installs:
                    m = await mem.store.get_balance(mem_id, inst)
                    s = await sql.store.get_balance(sql_id, inst)
                    assert m == s, f"seed {seed} at {clock()}: {m} != {s}"

        for step in range(140):
            roll = rng.random()
            mem_id, sql_id = rng.choice(users)
            inst = rng.choice(installs)
            if roll < 0.45:
                seconds, key = rng.choice([0, 1, 7, 10, 10, 10, 60, 250, 900, 4000]), f"k:{step}"
                if rng.random() < 0.15:
                    key = f"k:{rng.randrange(max(step, 1))}"  # replay an old key
                m = await mem.store.debit(mem_id, inst, seconds, key)
                s = await sql.store.debit(sql_id, inst, seconds, key)
                assert (m.debited, m.replayed, m.by_bucket, m.balance) == (s.debited, s.replayed, s.by_bucket, s.balance)
            elif roll < 0.60:
                clock.advance(seconds=rng.choice([1, 30, 600, 3600, 20000, 86400, 86400 * 9, 86400 * 31]))
            elif roll < 0.70:
                seconds, key = rng.choice([30, 600, 1800]), f"g:{rng.randrange(40)}"
                assert await mem.store.grant_bonus(mem_id, seconds, key, "pack") == await sql.store.grant_bonus(
                    sql_id, seconds, key, "pack")
            elif roll < 0.90:
                otid = rng.choice(otids)
                plan = rng.choice(["monthly", "annual", "trip"])
                purchase = clock() - timedelta(seconds=rng.choice([0, 5, 3600, 86400 * 3, 86400 * 40]))
                if rng.random() < 0.3 and otid in purchases:
                    purchase = purchases[otid] - timedelta(days=rng.randrange(1, 50))  # stale transaction
                purchases[otid] = max(purchase, purchases.get(otid, purchase))
                days = {"monthly": 30, "annual": 365, "trip": 7}[plan]
                kw: dict[str, Any] = {}
                if rng.random() < 0.2:
                    kw["revoked_at"] = clock()
                if rng.random() < 0.2:
                    kw.update(grace_mode="set", grace_expires_at=purchase + timedelta(days=days + 16))
                elif rng.random() < 0.2:
                    kw["grace_mode"] = "clear"
                if rng.random() < 0.15:
                    kw["cap_expiry"] = True
                if rng.random() < 0.3:
                    kw["auto_renew"] = rng.random() < 0.5
                update = tx(otid, plan=plan, purchase=purchase, days=days, **kw)
                if rng.random() < 0.5:
                    assert await mem.store.apply_transaction(update, user_id=mem_id) == await sql.store.apply_transaction(
                        update, user_id=sql_id)
                else:
                    note = NotificationMeta(f"n:{rng.randrange(60)}", "DID_RENEW")
                    assert await mem.store.apply_transaction(update, notification=note) == await sql.store.apply_transaction(
                        update, notification=note)
            elif roll < 0.94:
                # sign in with one of two Apple accounts: upgrades, merges, hops installs
                idx = rng.randrange(len(users))
                sub_ = rng.choice(["apple-a", "apple-b"])
                m = (await mem.store.apple_sign_in(inst, sub_, None, None)).id
                s = (await sql.store.apple_sign_in(inst, sub_, None, None)).id
                users[idx] = (m, s)
                for i, (mem_id, sql_id) in enumerate(users):  # merged away?
                    gone = await mem.store.get_user(mem_id) is None
                    assert gone == (await sql.store.get_user(sql_id) is None)
                    if gone:
                        users[i] = (m, s)
            elif roll < 0.96:
                state = rng.choice(["granted", "spent", "unverified", "blocked"])
                for side in (mem, sql):
                    await side.store.set_install_access(inst, state, hash_subject("apple-a"))
            elif roll < 0.965:
                assert await mem.store.block_user(mem_id, "t") == await sql.store.block_user(sql_id, "t")
            else:
                # account deleted, then the install signs in again as a new user
                idx = rng.randrange(len(users))
                await mem.store.delete_user(users[idx][0])
                await sql.store.delete_user(users[idx][1])
                target = installs[idx % len(installs)]
                old = users[idx]
                fresh = ((await mem.store.device_sign_in(target, "ios", "1")).id,
                         (await sql.store.device_sign_in(target, "ios", "1")).id)
                users = [fresh if u == old else u for u in users]
            await compare()

        def shape(rows: list[dict]) -> list[tuple]:
            return [(r["kind"], r["bucket"], r["seconds"], r["install_hash"], r["entitlement_id"],
                     r["idempotency_key"], r["user_id"] is None) for r in rows]

        assert shape(mem.ledger()) == shape(sql.ledger())
        await mem.close()
        await sql.close()


# -------------------------------------------------------------- promo codes


async def test_promo_code_rules(h):
    a = await h.store.device_sign_in(I1, "ios", "1.0")
    b = await h.store.device_sign_in(I2, "ios", "1.0")
    c = await h.store.device_sign_in(I3, "ios", "1.0")
    h.add_promo("HOUR", bonus_seconds=3600)
    h.add_promo("PRESS", plan="annual", plan_days=30, max_redemptions=2)
    h.add_promo("BOTH", bonus_seconds=600, plan="trip", plan_days=7)
    h.add_promo("OLD", bonus_seconds=60, expires_at=T0 + timedelta(days=1))
    h.add_promo("OFF", bonus_seconds=60, active=False)

    assert (await h.store.redeem_promo(a.id, I1, "nope")).status == base.PROMO_INVALID
    assert (await h.store.redeem_promo(a.id, I1, "OFF")).status == base.PROMO_INVALID

    # bonus time: typed any way, redeemed once per person and per install
    before = (await h.store.get_balance(a.id, I1)).bonus_remaining
    got = await h.store.redeem_promo(a.id, I1, " ho-ur ")
    assert (got.status, got.bonus_seconds, got.plan) == (base.PROMO_OK, 3600, None)
    assert (await h.store.get_balance(a.id, I1)).bonus_remaining == before + 3600
    assert (await h.store.redeem_promo(a.id, I1, "HOUR")).status == base.PROMO_ALREADY
    assert (await h.store.redeem_promo(b.id, I1, "HOUR")).status == base.PROMO_ALREADY  # same install
    assert (await h.store.get_balance(a.id, I1)).bonus_remaining == before + 3600

    # a plan with no purchase, for the days the code says
    got = await h.store.redeem_promo(a.id, I1, "PRESS")
    assert (got.status, got.plan, got.plan_days) == (base.PROMO_OK, "annual", 30)
    assert got.plan_expires_at == T0 + timedelta(days=30)
    balance = await h.store.get_balance(a.id, I1)
    assert (balance.plan, balance.plan_remaining) == ("annual", CONFIG.limits.plan_seconds)
    ents = await h.store.list_entitlements(a.id)
    assert [(e.product_id, e.auto_renew) for e in ents] == [("promo", False)]

    # the total is a hard cap
    assert (await h.store.redeem_promo(b.id, I2, "PRESS")).status == base.PROMO_OK
    assert (await h.store.redeem_promo(c.id, I3, "PRESS")).status == base.PROMO_USED_UP
    assert (await h.store.get_balance(c.id, I3)).plan == "free"

    # both at once
    got = await h.store.redeem_promo(c.id, I3, "BOTH")
    assert (got.bonus_seconds, got.plan) == (600, "trip")
    balance = await h.store.get_balance(c.id, I3)
    assert (balance.plan, balance.plan_remaining) == ("trip", CONFIG.limits.trip_seconds)

    # the plan ends when its days do
    h.clock.advance(days=8)
    assert (await h.store.get_balance(c.id, I3)).plan == "free"
    assert (await h.store.redeem_promo(c.id, I3, "OLD")).status == base.PROMO_EXPIRED

    # deleting the account and coming back on the same install changes nothing
    await h.store.delete_user(c.id)
    again = await h.store.device_sign_in(I3, "ios", "1.0")
    assert (await h.store.redeem_promo(again.id, I3, "BOTH")).status == base.PROMO_ALREADY
