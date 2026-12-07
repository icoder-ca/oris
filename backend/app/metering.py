"""Pure balance maths. No I/O, no clocks: everything is passed in.

This module is the single Python statement of the money rules in PROTOCOL.md.
`MemoryStore` calls it directly; `migrations/001_init.sql` (`oris_balance`,
`oris_debit`) mirrors it line for line. If you change a rule here, change the
SQL in the same commit and run the Postgres parity tests (see README).

Rules
-----
* free:  daily (300 s, resets 00:00 UTC) -> welcome (1800 s, once) -> bonus
* paid:  plan (36000 s per billing month, or 10800 s per 7-day trip) -> bonus
* daily and welcome "used" = max(used by this user, used by this install)
* bonus = grants - bonus debits, per user, never expires, always spent last
* plan usage is counted per entitlement (original transaction id), so moving
  a subscription between accounts with "restore" can never refill it
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional, Sequence

UTC = timezone.utc

KIND_DEBIT = "debit"
KIND_GRANT = "grant"

BUCKET_DAILY = "daily"
BUCKET_WELCOME = "welcome"
BUCKET_PLAN = "plan"
BUCKET_BONUS = "bonus"
BUCKETS = (BUCKET_DAILY, BUCKET_WELCOME, BUCKET_PLAN, BUCKET_BONUS)

PLAN_FREE = "free"
PLAN_MONTHLY = "monthly"
PLAN_ANNUAL = "annual"
PLAN_TRIP = "trip"
PAID_PLANS = (PLAN_ANNUAL, PLAN_MONTHLY, PLAN_TRIP)
# When a user somehow holds two live entitlements, the bigger one wins.
PLAN_RANK = {PLAN_ANNUAL: 3, PLAN_MONTHLY: 2, PLAN_TRIP: 1}

FREE_ORDER = (BUCKET_DAILY, BUCKET_WELCOME, BUCKET_BONUS)
PAID_ORDER = (BUCKET_PLAN, BUCKET_BONUS)

TRIP_PERIOD = timedelta(days=7)


@dataclass(frozen=True)
class Limits:
    welcome_seconds: int = 1800
    daily_seconds: int = 300
    plan_seconds: int = 36000
    trip_seconds: int = 10800

    def plan_allowance(self, plan: str) -> int:
        return self.trip_seconds if plan == PLAN_TRIP else self.plan_seconds


@dataclass(frozen=True)
class LedgerRow:
    kind: str  # debit | grant
    bucket: str  # daily | welcome | plan | bonus
    seconds: int
    created_at: datetime
    user_id: Optional[str]
    install_hash: Optional[str]
    entitlement_id: Optional[str] = None
    idempotency_key: Optional[str] = None
    reason: Optional[str] = None


@dataclass(frozen=True)
class Entitlement:
    original_transaction_id: str
    user_id: Optional[str]
    product_id: str
    plan: str  # monthly | annual | trip
    transaction_id: str
    purchase_date: datetime
    expires_at: datetime
    revoked_at: Optional[datetime] = None
    grace_expires_at: Optional[datetime] = None
    auto_renew: bool = True
    environment: Optional[str] = None
    updated_at: Optional[datetime] = None


@dataclass(frozen=True)
class Balance:
    plan: str  # free | monthly | annual | trip
    entitlement_id: Optional[str]
    period: str  # day | month | week
    period_start: datetime
    resets_at: datetime
    allowance_seconds: int
    plan_remaining: int
    daily_remaining: int
    welcome_remaining: int
    bonus_remaining: int
    used_today: int

    @property
    def paid(self) -> bool:
        return self.plan != PLAN_FREE

    @property
    def remaining(self) -> int:
        if self.paid:
            return self.plan_remaining + self.bonus_remaining
        return self.daily_remaining + self.welcome_remaining + self.bonus_remaining

    def bucket_remaining(self, bucket: str) -> int:
        return {
            BUCKET_DAILY: self.daily_remaining,
            BUCKET_WELCOME: self.welcome_remaining,
            BUCKET_PLAN: self.plan_remaining,
            BUCKET_BONUS: self.bonus_remaining,
        }[bucket]


# --------------------------------------------------------------------------- time


def as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("naive datetime; all times must be timezone-aware")
    return dt.astimezone(UTC)


def day_start(now: datetime) -> datetime:
    """00:00 UTC of the day containing `now`."""
    n = as_utc(now)
    return n.replace(hour=0, minute=0, second=0, microsecond=0)


def next_day_start(now: datetime) -> datetime:
    return day_start(now) + timedelta(days=1)


def add_months(dt: datetime, months: int) -> datetime:
    """Calendar-month addition with end-of-month clamping (Jan 31 + 1 = Feb 28/29).

    Same result as Postgres `timestamp + make_interval(months => n)`.
    """
    idx = dt.year * 12 + (dt.month - 1) + months
    year, month0 = divmod(idx, 12)
    month = month0 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def plan_period(plan: str, anchor: datetime, now: datetime) -> tuple[datetime, datetime]:
    """[start, end) of the allowance period containing `now`.

    monthly/annual: billing months anchored on the purchase instant; always
    computed from the anchor (never iteratively) so a Jan 31 anchor gives
    Feb 28, Mar 31, Apr 30...
    trip: 7-day blocks from the purchase instant.
    A `now` before the anchor (clock skew) falls in the first period.
    """
    a = as_utc(anchor)
    n = as_utc(now)
    if plan == PLAN_TRIP:
        k = max(0, (n - a) // TRIP_PERIOD)
        start = a + TRIP_PERIOD * k
        return start, start + TRIP_PERIOD
    k = (n.year - a.year) * 12 + (n.month - a.month)
    if add_months(a, k) > n:
        k -= 1
    k = max(k, 0)
    return add_months(a, k), add_months(a, k + 1)


def period_name(plan: str) -> str:
    if plan == PLAN_FREE:
        return "day"
    return "week" if plan == PLAN_TRIP else "month"


# ------------------------------------------------------------------- entitlements


def entitlement_status(ent: Entitlement, now: datetime) -> str:
    """active | grace | expired | revoked, derived from dates only."""
    if ent.revoked_at is not None:
        return "revoked"
    if now < ent.expires_at:
        return "active"
    if ent.grace_expires_at is not None and now < ent.grace_expires_at:
        return "grace"
    return "expired"


def is_entitled(ent: Entitlement, now: datetime) -> bool:
    return entitlement_status(ent, now) in ("active", "grace")


def _rank_key(ent: Entitlement) -> tuple:
    return (PLAN_RANK.get(ent.plan, 0), ent.expires_at, ent.original_transaction_id)


def pick_active_entitlement(ents: Iterable[Entitlement], now: datetime) -> Optional[Entitlement]:
    live = [e for e in ents if is_entitled(e, now)]
    return max(live, key=_rank_key) if live else None


def pick_display_entitlement(ents: Iterable[Entitlement], now: datetime) -> Optional[Entitlement]:
    """The entitlement `/v1/me` describes: the live one, else the most recent lapsed one."""
    ents = list(ents)
    active = pick_active_entitlement(ents, now)
    if active is not None:
        return active
    if not ents:
        return None
    return max(ents, key=lambda e: (e.expires_at, e.original_transaction_id))


# ------------------------------------------------------------------------ balance


def _sum(rows: Iterable[LedgerRow]) -> int:
    return sum(r.seconds for r in rows)


def compute_balance(
    limits: Limits,
    entitlements: Sequence[Entitlement],
    rows: Sequence[LedgerRow],
    user_id: str,
    install_hash: Optional[str],
    now: datetime,
) -> Balance:
    """Balance for (user, install) at `now`, from the ledger alone.

    `entitlements` are the user's; `rows` may be the whole ledger.
    """
    now = as_utc(now)
    today = day_start(now)

    debits = [r for r in rows if r.kind == KIND_DEBIT]
    mine = [r for r in debits if r.user_id == user_id]
    here = [r for r in debits if install_hash is not None and r.install_hash == install_hash]

    def used(bucket: str, since: Optional[datetime]) -> int:
        def pick(rs: Iterable[LedgerRow]) -> int:
            return _sum(
                r for r in rs if r.bucket == bucket and (since is None or r.created_at >= since)
            )

        return max(pick(mine), pick(here))

    daily_remaining = max(0, limits.daily_seconds - used(BUCKET_DAILY, today))
    welcome_remaining = max(0, limits.welcome_seconds - used(BUCKET_WELCOME, None))

    granted = _sum(
        r for r in rows if r.kind == KIND_GRANT and r.bucket == BUCKET_BONUS and r.user_id == user_id
    )
    bonus_spent = _sum(r for r in mine if r.bucket == BUCKET_BONUS)
    bonus_remaining = max(0, granted - bonus_spent)

    used_today = max(
        _sum(r for r in mine if r.created_at >= today),
        _sum(r for r in here if r.created_at >= today),
    )

    ent = pick_active_entitlement(entitlements, now)
    if ent is None:
        return Balance(
            plan=PLAN_FREE,
            entitlement_id=None,
            period="day",
            period_start=today,
            resets_at=next_day_start(now),
            allowance_seconds=limits.daily_seconds,
            plan_remaining=0,
            daily_remaining=daily_remaining,
            welcome_remaining=welcome_remaining,
            bonus_remaining=bonus_remaining,
            used_today=used_today,
        )

    start, end = plan_period(ent.plan, ent.purchase_date, now)
    allowance = limits.plan_allowance(ent.plan)
    plan_used = _sum(
        r
        for r in debits
        if r.bucket == BUCKET_PLAN
        and r.entitlement_id == ent.original_transaction_id
        and r.created_at >= start
    )
    return Balance(
        plan=ent.plan,
        entitlement_id=ent.original_transaction_id,
        period=period_name(ent.plan),
        period_start=start,
        resets_at=end,
        allowance_seconds=allowance,
        plan_remaining=max(0, allowance - plan_used),
        daily_remaining=daily_remaining,
        welcome_remaining=welcome_remaining,
        bonus_remaining=bonus_remaining,
        used_today=used_today,
    )


def spend_order(balance: Balance) -> tuple[str, ...]:
    return PAID_ORDER if balance.paid else FREE_ORDER


def plan_debit(balance: Balance, seconds: int) -> list[tuple[str, int]]:
    """What a debit of `seconds` takes from which bucket, in spend order.

    Never takes more than is there: the sum of the result is
    min(seconds, balance.remaining). Empty list when nothing can be taken.
    """
    if seconds < 0:
        raise ValueError("seconds must be >= 0")
    left = seconds
    takes: list[tuple[str, int]] = []
    for bucket in spend_order(balance):
        if left <= 0:
            break
        take = min(left, balance.bucket_remaining(bucket))
        if take > 0:
            takes.append((bucket, take))
            left -= take
    return takes


def limit_code(balance: Balance, welcome_spent_this_stream: int = 0) -> str:
    """The `limit.code` to show when `balance.remaining` is 0.

    paid -> plan_limit. free -> welcome_used when this stream is the one that
    finished the welcome allowance, otherwise daily_limit.
    """
    if balance.paid:
        return "plan_limit"
    return "welcome_used" if welcome_spent_this_stream > 0 else "daily_limit"
