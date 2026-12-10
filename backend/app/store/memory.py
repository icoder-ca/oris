"""In-memory Store for tests and local dev.

It is the reference implementation: `migrations/*.sql` mirror every method
here as a Postgres function with the same name prefixed `oris_`.
All methods run without awaiting, so each one is atomic on the event loop.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from ..metering import (
    ACCESS_BLOCKED,
    ACCESS_NO_TRIAL,
    ACCESS_OK,
    BUCKET_BONUS,
    BUCKET_PLAN,
    KIND_DEBIT,
    KIND_GRANT,
    Balance,
    Entitlement,
    LedgerRow,
    compute_balance,
    day_start,
    plan_debit,
    spend_order,
)
from ..models import (
    DebitResult,
    NotificationMeta,
    PromoResult,
    ReferralSummary,
    RotateResult,
    StoreConfig,
    TransactionUpdate,
    User,
    hash_subject,
    utcnow,
)
from .base import (
    CLAIM_ALREADY,
    CLAIM_INVALID_CODE,
    CLAIM_OK,
    CLAIM_OWN_CODE,
    CLAIM_WINDOW_CLOSED,
    MAX_SESSIONS_LISTED,
    PROMO_ALREADY,
    PROMO_EXPIRED,
    PROMO_INVALID,
    PROMO_OK,
    PROMO_USED_UP,
    SESSION_FORBIDDEN,
    SESSION_OK,
    TX_APPLIED,
    TX_DUPLICATE,
    StoreError,
)

REFERRAL_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no I, O, 0, 1


class MemoryStore:
    def __init__(
        self,
        config: Optional[StoreConfig] = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.config = config or StoreConfig()
        self.clock = clock
        self.users: dict[str, User] = {}
        self.installs: dict[str, dict[str, Any]] = {}
        self.refresh_tokens: dict[str, dict[str, Any]] = {}
        self.ledger: list[LedgerRow] = []
        self.entitlements: dict[str, Entitlement] = {}
        self.promo_codes: dict[str, dict[str, Any]] = {}
        self.promo_redemptions: list[dict[str, Any]] = []
        self.notifications: dict[str, dict[str, Any]] = {}
        self.sessions: dict[str, dict[str, Any]] = {}
        self.referral_claims: list[dict[str, Any]] = []
        self.feedback: list[dict[str, Any]] = []
        self.clarify_uses: list[dict[str, Any]] = []
        self.install_states: dict[str, dict[str, Any]] = {}  # SQL: install_access
        self.blocked_subjects: dict[str, str] = {}
        self.deletion_reasons: list[dict[str, Any]] = []
        self.apple_tokens: dict[str, str] = {}

    def now(self) -> datetime:
        return self.clock()

    # ------------------------------------------------------------------ identity

    def _new_referral_code(self) -> str:
        taken = {u.referral_code for u in self.users.values()}
        while True:
            code = "ORIS-" + "".join(secrets.choice(REFERRAL_ALPHABET) for _ in range(6))
            if code not in taken:
                return code

    def _create_user(self, *, is_anonymous: bool, **fields: Any) -> User:
        user = User(
            id=str(uuid.uuid4()),
            is_anonymous=is_anonymous,
            referral_code=self._new_referral_code(),
            created_at=self.now(),
            **fields,
        )
        self.users[user.id] = user
        return user

    def _touch_install(self, install_hash: str, platform: Optional[str], app_version: Optional[str]) -> dict:
        now = self.now()
        inst = self.installs.get(install_hash)
        if inst is None:
            inst = {
                "anon_user_id": None,
                "platform": platform,
                "app_version": app_version,
                "created_at": now,
                "last_seen_at": now,
            }
            self.installs[install_hash] = inst
        else:
            inst["last_seen_at"] = now
            if platform is not None:
                inst["platform"] = platform
            if app_version is not None:
                inst["app_version"] = app_version
        return inst

    async def device_sign_in(self, install_hash: str, platform: str, app_version: str) -> User:
        inst = self._touch_install(install_hash, platform, app_version)
        user = self.users.get(inst["anon_user_id"]) if inst["anon_user_id"] else None
        if user is not None and user.is_anonymous:
            return user
        user = self._create_user(is_anonymous=True)
        inst["anon_user_id"] = user.id
        return user

    async def apple_sign_in(
        self, install_hash: str, apple_sub: str, email: Optional[str], name: Optional[str]
    ) -> User:
        inst = self._touch_install(install_hash, None, None)
        anon = self.users.get(inst["anon_user_id"]) if inst["anon_user_id"] else None
        if anon is not None and not anon.is_anonymous:
            anon = None
        existing = next((u for u in self.users.values() if u.apple_sub == apple_sub), None)

        if existing is None:
            if anon is not None:
                # Upgrade in place: same id, so sessions and usage simply stay.
                user = replace(
                    anon,
                    is_anonymous=False,
                    apple_sub=apple_sub,
                    email=email,
                    name=name or anon.name,
                )
                self.users[user.id] = user
            else:
                user = self._create_user(
                    is_anonymous=False, apple_sub=apple_sub, email=email, name=name
                )
            inst["anon_user_id"] = None
            return user

        if anon is not None and anon.id != existing.id:
            self._merge_user(anon.id, existing.id)
        inst["anon_user_id"] = None
        user = replace(existing, email=email or existing.email, name=existing.name or name)
        self.users[user.id] = user
        return user

    def _merge_user(self, src: str, dst: str) -> None:
        """Fold anonymous user `src` into `dst`, then delete `src`."""
        for sess in self.sessions.values():
            if sess["user_id"] == src:
                sess["user_id"] = dst
        # Bonus seconds (and plan usage, which follows the entitlement) move.
        # Daily and welcome rows are anonymised by the delete below.
        self.ledger = [
            replace(r, user_id=dst)
            if r.user_id == src and r.bucket in (BUCKET_BONUS, BUCKET_PLAN)
            else r
            for r in self.ledger
        ]
        for key, ent in list(self.entitlements.items()):
            if ent.user_id == src:
                self.entitlements[key] = replace(ent, user_id=dst)
        dst_has_claim = any(c["claimer_user_id"] == dst for c in self.referral_claims)
        for claim in self.referral_claims:
            if claim["referrer_user_id"] == src:
                claim["referrer_user_id"] = dst
            if claim["claimer_user_id"] == src:
                claim["claimer_user_id"] = None if dst_has_claim else dst
        for fb in self.feedback:
            if fb["user_id"] == src:
                fb["user_id"] = dst
        self._delete_user_row(src)

    def _delete_user_row(self, user_id: str) -> None:
        """What `delete from users` does through the foreign keys."""
        self.users.pop(user_id, None)
        self.apple_tokens.pop(user_id, None)
        self.sessions = {k: v for k, v in self.sessions.items() if v["user_id"] != user_id}
        self.refresh_tokens = {
            k: v for k, v in self.refresh_tokens.items() if v["user_id"] != user_id
        }
        self.feedback = [f for f in self.feedback if f["user_id"] != user_id]
        for used in self.promo_redemptions:
            if used["user_id"] == user_id:
                used["user_id"] = None
        self.ledger = [replace(r, user_id=None) if r.user_id == user_id else r for r in self.ledger]
        for key, ent in list(self.entitlements.items()):
            if ent.user_id == user_id:
                self.entitlements[key] = replace(ent, user_id=None)
        for inst in self.installs.values():
            if inst["anon_user_id"] == user_id:
                inst["anon_user_id"] = None
        for claim in self.referral_claims:
            if claim["claimer_user_id"] == user_id:
                claim["claimer_user_id"] = None
            if claim["referrer_user_id"] == user_id:
                claim["referrer_user_id"] = None
        for use in self.clarify_uses:  # kept with the install hash, like the ledger
            if use["user_id"] == user_id:
                use["user_id"] = None

    async def get_user(self, user_id: str) -> Optional[User]:
        return self.users.get(user_id)

    async def delete_user(self, user_id: str) -> None:
        self._delete_user_row(user_id)

    async def add_deletion_reason(
        self, reason: Optional[str], comment: Optional[str], plan: str, account_age_days: int
    ) -> None:
        self.deletion_reasons.append(
            {"reason": reason, "comment": comment, "plan": plan, "account_age_days": account_age_days}
        )

    async def save_apple_token(self, user_id: str, refresh_token: str) -> None:
        if user_id in self.users:
            self.apple_tokens[user_id] = refresh_token

    async def apple_token(self, user_id: str) -> Optional[str]:
        return self.apple_tokens.get(user_id)

    # ---------------------------------------------------------- free-minute access

    def _subject(self, user_id: str) -> Optional[str]:
        user = self.users.get(user_id)
        return hash_subject(user.apple_sub) if user and user.apple_sub else None

    def _access(self, user_id: str, install_hash: Optional[str]) -> str:
        state = self.install_states.get(install_hash or "", {}).get("state")
        if state == "blocked" or self._subject(user_id) in self.blocked_subjects:
            return ACCESS_BLOCKED
        return ACCESS_NO_TRIAL if state in ("spent", "unverified") else ACCESS_OK

    async def install_access(self, install_hash: str) -> Optional[str]:
        return self.install_states.get(install_hash, {}).get("state")

    async def set_install_access(
        self, install_hash: str, state: str, subject_hash: Optional[str]
    ) -> None:
        if state not in ("granted", "spent", "unverified", "blocked"):
            raise StoreError("invalid access state")
        if self.install_states.get(install_hash, {}).get("state") != "blocked":
            self.install_states[install_hash] = {"state": state, "subject_hash": subject_hash}

    async def subject_had_trial(self, subject_hash: str) -> bool:
        return any(
            row["state"] == "granted" and row["subject_hash"] == subject_hash
            for row in self.install_states.values()
        )

    async def block_user(self, user_id: str, reason: str) -> int:
        if user_id not in self.users:
            raise StoreError("user_not_found")
        subject = self._subject(user_id)
        installs = {
            r.install_hash
            for r in self.ledger
            if r.install_hash and (r.user_id == user_id or (subject and r.subject_hash == subject))
        }
        installs |= {t["install_hash"] for t in self.refresh_tokens.values() if t["user_id"] == user_id}
        installs |= {
            key for key, row in self.install_states.items() if subject and row["subject_hash"] == subject
        }
        for install in installs:
            self.install_states[install] = {"state": "blocked", "subject_hash": subject}
        if subject:
            self.blocked_subjects[subject] = reason
        return len(installs) + (1 if subject else 0)

    # ------------------------------------------------------------ refresh tokens

    async def insert_refresh_token(
        self, *, token_hash: str, user_id: str, install_hash: str, family_id: str, expires_at: datetime
    ) -> None:
        if user_id not in self.users:
            raise StoreError("user_not_found")
        self.refresh_tokens[token_hash] = {
            "user_id": user_id,
            "install_hash": install_hash,
            "family_id": family_id,
            "created_at": self.now(),
            "expires_at": expires_at,
            "used_at": None,
            "revoked_at": None,
        }

    async def rotate_refresh_token(
        self, *, old_hash: str, new_hash: str, new_expires_at: datetime
    ) -> RotateResult:
        now = self.now()
        row = self.refresh_tokens.get(old_hash)
        if row is None:
            return RotateResult("invalid")
        if row["used_at"] is not None:
            await self.revoke_refresh_family(row["family_id"])
            return RotateResult("reused")
        if row["revoked_at"] is not None:
            return RotateResult("revoked")
        if row["expires_at"] <= now:
            return RotateResult("expired")
        row["used_at"] = now
        self.refresh_tokens[new_hash] = {
            "user_id": row["user_id"],
            "install_hash": row["install_hash"],
            "family_id": row["family_id"],
            "created_at": now,
            "expires_at": new_expires_at,
            "used_at": None,
            "revoked_at": None,
        }
        return RotateResult("ok", row["user_id"], row["install_hash"], row["family_id"])

    async def revoke_refresh_family(self, family_id: str) -> None:
        now = self.now()
        for row in self.refresh_tokens.values():
            if row["family_id"] == family_id and row["revoked_at"] is None:
                row["revoked_at"] = now

    # --------------------------------------------------------------------- usage

    def _balance(self, user_id: str, install_hash: str) -> Balance:
        if user_id not in self.users:
            raise StoreError("user_not_found")
        ents = [e for e in self.entitlements.values() if e.user_id == user_id]
        return compute_balance(
            self.config.limits,
            ents,
            self.ledger,
            user_id,
            install_hash,
            self.now(),
            subject_hash=self._subject(user_id),
            access=self._access(user_id, install_hash),
        )

    async def get_balance(self, user_id: str, install_hash: str) -> Balance:
        return self._balance(user_id, install_hash)

    async def debit(
        self, user_id: str, install_hash: str, seconds: int, idempotency_key: str
    ) -> DebitResult:
        if seconds < 0:
            raise StoreError("seconds must be >= 0")
        if not idempotency_key:
            raise StoreError("idempotency_key required")
        before = self._balance(user_id, install_hash)

        prior = [
            r for r in self.ledger if r.kind == KIND_DEBIT and r.idempotency_key == idempotency_key
        ]
        if prior:
            by_bucket: dict[str, int] = {}
            for r in prior:
                if r.seconds:
                    by_bucket[r.bucket] = by_bucket.get(r.bucket, 0) + r.seconds
            return DebitResult(sum(by_bucket.values()), True, by_bucket, before)

        now = self.now()
        takes = plan_debit(before, seconds)
        # A debit that can take nothing still writes a 0-second row, so the key
        # is spent and a late retry can never charge.
        rows = takes or [(spend_order(before)[-1], 0)]
        for bucket, take in rows:
            self.ledger.append(
                LedgerRow(
                    kind=KIND_DEBIT,
                    bucket=bucket,
                    seconds=take,
                    created_at=now,
                    user_id=user_id,
                    install_hash=install_hash,
                    entitlement_id=before.entitlement_id if bucket == BUCKET_PLAN else None,
                    idempotency_key=idempotency_key,
                    reason="interpret",
                    subject_hash=self._subject(user_id),
                )
            )
        after = self._balance(user_id, install_hash)
        return DebitResult(sum(t for _, t in takes), False, dict(takes), after)

    async def grant_bonus(
        self, user_id: str, seconds: int, idempotency_key: str, reason: str
    ) -> bool:
        if seconds <= 0:
            raise StoreError("seconds must be > 0")
        if user_id not in self.users:
            raise StoreError("user_not_found")
        if any(r.kind == KIND_GRANT and r.idempotency_key == idempotency_key for r in self.ledger):
            return False
        self._grant(user_id, None, seconds, idempotency_key, reason)
        return True

    def _grant(
        self, user_id: str, install_hash: Optional[str], seconds: int, key: str, reason: str
    ) -> None:
        self.ledger.append(
            LedgerRow(
                kind=KIND_GRANT,
                bucket=BUCKET_BONUS,
                seconds=seconds,
                created_at=self.now(),
                user_id=user_id,
                install_hash=install_hash,
                idempotency_key=key,
                reason=reason,
            )
        )

    # -------------------------------------------------------------- entitlements

    async def apply_transaction(
        self,
        tx: TransactionUpdate,
        *,
        user_id: Optional[str] = None,
        notification: Optional[NotificationMeta] = None,
    ) -> str:
        now = self.now()
        if user_id is not None and user_id not in self.users:
            raise StoreError("user_not_found")
        if notification is not None and not self._record_notification(notification):
            return TX_DUPLICATE

        token_user = tx.app_account_token if tx.app_account_token in self.users else None
        row = self.entitlements.get(tx.original_transaction_id)
        if row is None:
            expires_at = tx.expires_at
            if tx.cap_expiry and expires_at > now:
                expires_at = now
            self.entitlements[tx.original_transaction_id] = Entitlement(
                original_transaction_id=tx.original_transaction_id,
                user_id=user_id or token_user,
                product_id=tx.product_id,
                plan=tx.plan,
                transaction_id=tx.transaction_id,
                purchase_date=tx.purchase_date,
                expires_at=expires_at,
                revoked_at=tx.revoked_at,
                grace_expires_at=tx.grace_expires_at if tx.grace_mode == "set" else None,
                auto_renew=True if tx.auto_renew is None else tx.auto_renew,
                environment=tx.environment,
                updated_at=now,
            )
            return TX_APPLIED

        changes: dict[str, Any] = {"updated_at": now}
        newer = tx.purchase_date >= row.purchase_date
        if newer:
            # A later (or the same) billing period replaces the stored one.
            changes.update(
                product_id=tx.product_id,
                plan=tx.plan,
                transaction_id=tx.transaction_id,
                purchase_date=tx.purchase_date,
                expires_at=tx.expires_at,
                revoked_at=tx.revoked_at,
                environment=tx.environment,
            )
        # A refund of an older period does not touch the current one.
        if tx.auto_renew is not None:
            changes["auto_renew"] = tx.auto_renew
        if tx.grace_mode == "set":
            changes["grace_expires_at"] = tx.grace_expires_at
        elif tx.grace_mode == "clear":
            changes["grace_expires_at"] = None
        expires_at = changes.get("expires_at", row.expires_at)
        if tx.cap_expiry and expires_at > now:
            changes["expires_at"] = now
        if user_id is not None:
            changes["user_id"] = user_id
        elif row.user_id is None and token_user is not None:
            changes["user_id"] = token_user
        self.entitlements[tx.original_transaction_id] = replace(row, **changes)
        return TX_APPLIED

    def _record_notification(self, n: NotificationMeta) -> bool:
        if n.uuid in self.notifications:
            return False
        self.notifications[n.uuid] = {
            "type": n.type,
            "subtype": n.subtype,
            "received_at": self.now(),
        }
        return True

    async def record_notification(self, notification: NotificationMeta) -> bool:
        return self._record_notification(notification)

    async def list_entitlements(self, user_id: str) -> list[Entitlement]:
        return [e for e in self.entitlements.values() if e.user_id == user_id]

    # ------------------------------------------------------------------ sessions

    async def list_sessions(self, user_id: str, since: Optional[datetime]) -> list[dict[str, Any]]:
        mine = [
            s
            for s in self.sessions.values()
            if s["user_id"] == user_id and (since is None or s["updated_at"] > since)
        ]
        mine.sort(key=lambda s: (s["data"]["started_at"], s["data"]["id"]), reverse=True)
        return [dict(s["data"]) for s in mine[:MAX_SESSIONS_LISTED]]

    async def upsert_session(self, user_id: str, session: dict[str, Any]) -> str:
        if user_id not in self.users:
            raise StoreError("user_not_found")
        now = self.now()
        existing = self.sessions.get(session["id"])
        if existing is not None and existing["user_id"] != user_id:
            return SESSION_FORBIDDEN
        self.sessions[session["id"]] = {
            "user_id": user_id,
            "data": dict(session),
            "created_at": existing["created_at"] if existing else now,
            "updated_at": now,
        }
        return SESSION_OK

    async def delete_session(self, user_id: str, session_id: str) -> None:
        existing = self.sessions.get(session_id)
        if existing is not None and existing["user_id"] == user_id:
            del self.sessions[session_id]

    async def delete_all_sessions(self, user_id: str) -> None:
        self.sessions = {k: v for k, v in self.sessions.items() if v["user_id"] != user_id}

    # ----------------------------------------------------------------- referrals

    def _first_use(self, user: User, install_hash: str) -> datetime:
        inst = self.installs.get(install_hash)
        if inst is not None and inst["created_at"] < user.created_at:
            return inst["created_at"]
        return user.created_at

    def _has_claimed(self, user_id: str, install_hash: str) -> bool:
        return any(
            c["claimer_user_id"] == user_id or c["install_hash"] == install_hash
            for c in self.referral_claims
        )

    def _window_open(self, user: User, install_hash: str) -> bool:
        deadline = self._first_use(user, install_hash) + timedelta(
            days=self.config.referral_window_days
        )
        return self.now() <= deadline

    async def referral_summary(self, user_id: str, install_hash: str) -> ReferralSummary:
        user = self.users.get(user_id)
        if user is None:
            raise StoreError("user_not_found")
        claimed = sum(1 for c in self.referral_claims if c["referrer_user_id"] == user_id)
        can_claim = not self._has_claimed(user_id, install_hash) and self._window_open(
            user, install_hash
        )
        return ReferralSummary(user.referral_code, claimed, can_claim)

    async def claim_referral(self, user_id: str, install_hash: str, code: str) -> str:
        user = self.users.get(user_id)
        if user is None:
            raise StoreError("user_not_found")
        wanted = code.strip().upper()
        referrer = next((u for u in self.users.values() if u.referral_code == wanted), None)
        if referrer is None:
            return CLAIM_INVALID_CODE
        if referrer.id == user_id:
            return CLAIM_OWN_CODE
        if self._has_claimed(user_id, install_hash):
            return CLAIM_ALREADY
        if not self._window_open(user, install_hash):
            return CLAIM_WINDOW_CLOSED
        claim_id = str(uuid.uuid4())
        self.referral_claims.append(
            {
                "id": claim_id,
                "code": wanted,
                "referrer_user_id": referrer.id,
                "claimer_user_id": user_id,
                "install_hash": install_hash,
                "created_at": self.now(),
            }
        )
        bonus = self.config.referral_bonus_seconds
        self._grant(user_id, install_hash, bonus, f"referral:{claim_id}:claimer", "referral")
        self._grant(referrer.id, None, bonus, f"referral:{claim_id}:referrer", "referral")
        return CLAIM_OK

    # --------------------------------------------------------------- promo codes

    def add_promo_code(
        self,
        code: str,
        *,
        bonus_seconds: int = 0,
        plan: Optional[str] = None,
        plan_days: Optional[int] = None,
        max_redemptions: Optional[int] = None,
        expires_at: Optional[datetime] = None,
        active: bool = True,
    ) -> None:
        """What adding a row to promo_codes by hand does in the real database."""
        self.promo_codes[code.upper()] = dict(
            bonus_seconds=bonus_seconds, plan=plan, plan_days=plan_days,
            max_redemptions=max_redemptions, expires_at=expires_at, active=active,
        )

    async def redeem_promo(self, user_id: str, install_hash: str, code: str) -> PromoResult:
        if user_id not in self.users:
            raise StoreError("user_not_found")
        now = self.now()
        wanted = "".join(ch for ch in code.upper() if ch.isascii() and ch.isalnum())
        promo = self.promo_codes.get(wanted)
        if promo is None or not promo["active"]:
            return PromoResult(PROMO_INVALID)
        if promo["expires_at"] is not None and now >= promo["expires_at"]:
            return PromoResult(PROMO_EXPIRED)
        mine = [r for r in self.promo_redemptions if r["code"] == wanted]
        if any(r["user_id"] == user_id or r["install_hash"] == install_hash for r in mine):
            return PromoResult(PROMO_ALREADY)
        if promo["max_redemptions"] is not None and len(mine) >= promo["max_redemptions"]:
            return PromoResult(PROMO_USED_UP)
        self.promo_redemptions.append(
            {"code": wanted, "user_id": user_id, "install_hash": install_hash, "created_at": now}
        )
        if promo["bonus_seconds"] > 0:
            self._grant(user_id, install_hash, promo["bonus_seconds"], f"promo:{wanted}:{user_id}", "promo")
        ends = None
        if promo["plan"] is not None:
            key = f"promo:{wanted}:{user_id}"
            ends = now + timedelta(days=promo["plan_days"])
            self.entitlements[key] = Entitlement(
                original_transaction_id=key, user_id=user_id, product_id="promo", plan=promo["plan"],
                transaction_id=key, purchase_date=now, expires_at=ends, auto_renew=False,
                environment="Promo", updated_at=now,
            )
        return PromoResult(PROMO_OK, promo["bonus_seconds"], promo["plan"], promo["plan_days"], ends)

    # ------------------------------------------------------------------ feedback

    async def add_feedback(
        self, user_id: str, message: str, email: Optional[str], context: Any
    ) -> bool:
        if user_id not in self.users:
            raise StoreError("user_not_found")
        now = self.now()
        today = day_start(now)
        sent_today = sum(
            1 for f in self.feedback if f["user_id"] == user_id and f["created_at"] >= today
        )
        if sent_today >= self.config.feedback_per_day:
            return False
        self.feedback.append(
            {
                "id": str(uuid.uuid4()),
                "user_id": user_id,
                "message": message,
                "email": email,
                "context": context,
                "created_at": now,
            }
        )
        return True

    # ------------------------------------------------------------------- clarify

    def _clarify_left(self, user_id: str, install_hash: str) -> int:
        if user_id not in self.users:
            raise StoreError("user_not_found")
        by_user = sum(1 for u in self.clarify_uses if u["user_id"] == user_id)
        by_install = sum(1 for u in self.clarify_uses if u["install_hash"] == install_hash)
        return max(0, self.config.clarify_free_total - max(by_user, by_install))

    async def clarify_free_remaining(self, user_id: str, install_hash: str) -> int:
        return self._clarify_left(user_id, install_hash)

    async def use_free_clarify(self, user_id: str, install_hash: str) -> Optional[int]:
        left = self._clarify_left(user_id, install_hash)
        if left <= 0:
            return None
        self.clarify_uses.append(
            {"user_id": user_id, "install_hash": install_hash, "created_at": self.now()}
        )
        return left - 1

    async def aclose(self) -> None:
        return None
