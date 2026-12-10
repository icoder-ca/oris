"""Plain domain types shared by the store, the routers and the relay."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from .metering import Balance, Limits

UTC = timezone.utc


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(dt: Optional[datetime]) -> Optional[str]:
    """ISO 8601 UTC, whole seconds, `Z` suffix (what Swift's ISO8601DateFormatter reads)."""
    if dt is None:
        return None
    return dt.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> datetime:
    """Parse an ISO 8601 instant. Naive values are rejected (ValueError)."""
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset")
    return dt.astimezone(UTC)


def hash_install(install_id: str) -> str:
    """Install ids are a device credential; only this hash is ever stored."""
    return hashlib.sha256(("oris:install:" + install_id.strip().lower()).encode()).hexdigest()


def hash_subject(apple_sub: str) -> str:
    """The Apple account, as the abuse limits remember it after the account is
    deleted. Same value as oris_subject_hash() in the SQL."""
    return hashlib.sha256(("oris:subject:" + apple_sub).encode()).hexdigest()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class User:
    id: str
    is_anonymous: bool
    referral_code: str
    created_at: datetime
    email: Optional[str] = None
    name: Optional[str] = None
    apple_sub: Optional[str] = None

    def public(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "is_anonymous": self.is_anonymous}
        if self.email:
            out["email"] = self.email
        if self.name:
            out["name"] = self.name
        return out


@dataclass(frozen=True)
class StoreConfig:
    limits: Limits = field(default_factory=Limits)
    referral_bonus_seconds: int = 1800
    referral_window_days: int = 14
    feedback_per_day: int = 5
    clarify_free_total: int = 3


@dataclass(frozen=True)
class RotateResult:
    status: str  # ok | invalid | reused | revoked | expired
    user_id: Optional[str] = None
    install_hash: Optional[str] = None
    family_id: Optional[str] = None


@dataclass(frozen=True)
class PromoResult:
    status: str  # ok | invalid_code | expired | used_up | already_redeemed
    bonus_seconds: int = 0
    plan: Optional[str] = None
    plan_days: Optional[int] = None
    plan_expires_at: Optional[datetime] = None


@dataclass(frozen=True)
class DebitResult:
    debited: int
    replayed: bool
    by_bucket: dict[str, int]
    balance: Balance


@dataclass(frozen=True)
class ReferralSummary:
    code: str
    claimed: int
    can_claim: bool


@dataclass(frozen=True)
class NotificationMeta:
    uuid: str
    type: str
    subtype: Optional[str] = None


@dataclass(frozen=True)
class TransactionUpdate:
    """One verified App Store transaction plus what it should do to the entitlement.

    Period fields always come from the transaction. The modifiers say what a
    notification adds on top (see app/appstore.py for the mapping).
    """

    original_transaction_id: str
    transaction_id: str
    product_id: str
    plan: str
    purchase_date: datetime
    expires_at: datetime
    revoked_at: Optional[datetime] = None
    app_account_token: Optional[str] = None
    environment: Optional[str] = None
    auto_renew: Optional[bool] = None  # None = leave as stored
    grace_mode: str = "keep"  # keep | set | clear
    grace_expires_at: Optional[datetime] = None
    cap_expiry: bool = False  # EXPIRED: make sure expires_at is not in the future

    def to_json(self) -> dict[str, Any]:
        return {
            "original_transaction_id": self.original_transaction_id,
            "transaction_id": self.transaction_id,
            "product_id": self.product_id,
            "plan": self.plan,
            "purchase_date": self.purchase_date.astimezone(UTC).isoformat(),
            "expires_at": self.expires_at.astimezone(UTC).isoformat(),
            "revoked_at": self.revoked_at.astimezone(UTC).isoformat() if self.revoked_at else None,
            "app_account_token": self.app_account_token,
            "environment": self.environment,
            "auto_renew": self.auto_renew,
            "grace_mode": self.grace_mode,
            "grace_expires_at": (
                self.grace_expires_at.astimezone(UTC).isoformat() if self.grace_expires_at else None
            ),
            "cap_expiry": self.cap_expiry,
        }
