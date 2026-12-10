"""The persistence seam. Two implementations: MemoryStore and SupabaseStore.

Every method that touches money or identity is one atomic step. Callers never
read-then-write across two calls.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional, Protocol, runtime_checkable

from ..metering import Balance, Entitlement
from ..models import (
    DebitResult,
    NotificationMeta,
    PromoResult,
    ReferralSummary,
    RotateResult,
    TransactionUpdate,
    User,
)


class StoreError(Exception):
    """The store could not complete the operation (network, constraint, missing user).

    `transient` marks failures worth one retry (network error, 5xx).
    """

    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


# claim_referral statuses
CLAIM_OK = "ok"
CLAIM_INVALID_CODE = "invalid_code"
CLAIM_OWN_CODE = "own_code"
CLAIM_ALREADY = "already_claimed"
CLAIM_WINDOW_CLOSED = "window_closed"

# redeem_promo statuses
PROMO_OK = "ok"
PROMO_INVALID = "invalid_code"
PROMO_EXPIRED = "expired"
PROMO_USED_UP = "used_up"
PROMO_ALREADY = "already_redeemed"

# upsert_session statuses
SESSION_OK = "ok"
SESSION_FORBIDDEN = "forbidden"

# apply_transaction statuses
TX_APPLIED = "applied"
TX_DUPLICATE = "duplicate"

MAX_SESSIONS_LISTED = 500


@runtime_checkable
class Store(Protocol):
    def now(self) -> datetime: ...

    # ---- identity
    async def device_sign_in(self, install_hash: str, platform: str, app_version: str) -> User:
        """Create or return the anonymous user for this install."""

    async def apple_sign_in(
        self, install_hash: str, apple_sub: str, email: Optional[str], name: Optional[str]
    ) -> User:
        """Upgrade the install's anonymous user in place, or merge it into the existing Apple user."""

    async def get_user(self, user_id: str) -> Optional[User]: ...

    async def delete_user(self, user_id: str) -> None:
        """Delete user, sessions, tokens, feedback. Ledger rows stay, user id nulled."""

    async def add_deletion_reason(
        self, reason: Optional[str], comment: Optional[str], plan: str, account_age_days: int
    ) -> None:
        """Why someone left. Deliberately not tied to the (now deleted) person."""

    async def save_apple_token(self, user_id: str, refresh_token: str) -> None:
        """Apple's refresh token, kept only so that deletion can revoke it."""

    async def apple_token(self, user_id: str) -> Optional[str]: ...

    # ---- free-minute access: install states granted | spent | unverified | blocked
    async def install_access(self, install_hash: str) -> Optional[str]:
        """None when this install was never checked."""

    async def set_install_access(
        self, install_hash: str, state: str, subject_hash: Optional[str]
    ) -> None:
        """Record a device check. Never overwrites `blocked`."""

    async def subject_had_trial(self, subject_hash: str) -> bool:
        """Has this Apple account been granted the welcome minutes on any install?"""

    async def block_user(self, user_id: str, reason: str) -> int:
        """Cut a person off free minutes for good: their Apple account and every
        install they used. Returns how many keys were blocked. Survives deleting
        the account and signing up again. Paid time is not affected."""

    # ---- refresh tokens (hashed)
    async def insert_refresh_token(
        self, *, token_hash: str, user_id: str, install_hash: str, family_id: str, expires_at: datetime
    ) -> None: ...

    async def rotate_refresh_token(
        self, *, old_hash: str, new_hash: str, new_expires_at: datetime
    ) -> RotateResult:
        """Atomically consume `old_hash` and store `new_hash` in the same family.

        Presenting an already-used token revokes the whole family.
        """

    async def revoke_refresh_family(self, family_id: str) -> None: ...

    # ---- usage ledger
    async def get_balance(self, user_id: str, install_hash: str) -> Balance: ...

    async def debit(
        self, user_id: str, install_hash: str, seconds: int, idempotency_key: str
    ) -> DebitResult:
        """Charge up to `seconds` in spend order. Replays of a key change nothing."""

    async def grant_bonus(
        self, user_id: str, seconds: int, idempotency_key: str, reason: str
    ) -> bool:
        """Add bonus seconds. False when the key was already granted."""

    # ---- entitlements
    async def apply_transaction(
        self,
        tx: TransactionUpdate,
        *,
        user_id: Optional[str] = None,
        notification: Optional[NotificationMeta] = None,
    ) -> str:
        """Upsert the entitlement for tx.original_transaction_id.

        `user_id` set (verify/restore): the entitlement moves to that user.
        `notification` set: recorded first; a repeated uuid returns TX_DUPLICATE
        and changes nothing.
        """

    async def record_notification(self, notification: NotificationMeta) -> bool:
        """Remember a notification that needs no entitlement change. False if seen before."""

    async def list_entitlements(self, user_id: str) -> list[Entitlement]: ...

    # ---- saved sessions
    async def list_sessions(self, user_id: str, since: Optional[datetime]) -> list[dict[str, Any]]: ...

    async def upsert_session(self, user_id: str, session: dict[str, Any]) -> str: ...

    async def delete_session(self, user_id: str, session_id: str) -> None: ...

    async def delete_all_sessions(self, user_id: str) -> None: ...

    # ---- referrals
    async def referral_summary(self, user_id: str, install_hash: str) -> ReferralSummary: ...

    async def claim_referral(self, user_id: str, install_hash: str, code: str) -> str: ...

    # ---- promo codes (rows added by hand)
    async def redeem_promo(self, user_id: str, install_hash: str, code: str) -> PromoResult:
        """Atomically redeem a code: once per user and per install, within the
        code's own limits. Grants its bonus seconds and/or its plan for its days."""

    # ---- feedback
    async def add_feedback(
        self, user_id: str, message: str, email: Optional[str], context: Any
    ) -> bool:
        """Store feedback. False when the user is over the daily limit."""

    # ---- tap to clarify (v1.1): the free allowance
    async def clarify_free_remaining(self, user_id: str, install_hash: str) -> int:
        """Free clarifications left: the configured total minus max(used by
        this user, used by this install). Same rule as the welcome seconds."""

    async def use_free_clarify(self, user_id: str, install_hash: str) -> Optional[int]:
        """Atomically spend one free clarification. Returns how many are left
        afterwards, or None (and records nothing) when none was left."""

    async def aclose(self) -> None: ...
