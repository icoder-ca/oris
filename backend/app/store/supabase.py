"""Supabase (Postgres) Store.

Every method is one call to a Postgres function from migrations/001_init.sql
and the later migrations
through PostgREST (`POST {SUPABASE_URL}/rest/v1/rpc/<function>`) with the
service-role key, so each step is one transaction. There is no business
logic here: only argument and result mapping.

`rpc` is injectable. Production uses PostgREST over httpx; the parity tests
call the same SQL functions on a local Postgres (tests/pg_rpc.py).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any, Awaitable, Callable, Optional

import httpx

from ..metering import Balance, Entitlement
from ..models import (
    UTC,
    DebitResult,
    NotificationMeta,
    PromoResult,
    ReferralSummary,
    RotateResult,
    StoreConfig,
    TransactionUpdate,
    User,
    parse_iso,
    utcnow,
)
from .base import StoreError

log = logging.getLogger("oris.store")

Rpc = Callable[[str, dict[str, Any]], Awaitable[Any]]


def _dt(value: Optional[str]) -> Optional[datetime]:
    return parse_iso(value) if value else None


def _ts(value: Optional[datetime]) -> Optional[str]:
    return value.astimezone(UTC).isoformat() if value else None


def _user(row: Optional[dict[str, Any]]) -> Optional[User]:
    if not row:
        return None
    return User(
        id=row["id"],
        is_anonymous=row["is_anonymous"],
        referral_code=row["referral_code"],
        created_at=parse_iso(row["created_at"]),
        email=row.get("email"),
        name=row.get("name"),
        apple_sub=row.get("apple_sub"),
    )


def _balance(row: dict[str, Any]) -> Balance:
    return Balance(
        plan=row["plan"],
        entitlement_id=row.get("entitlement_id"),
        period=row["period"],
        period_start=parse_iso(row["period_start"]),
        resets_at=parse_iso(row["resets_at"]),
        allowance_seconds=int(row["allowance_seconds"]),
        plan_remaining=int(row["plan_remaining"]),
        daily_remaining=int(row["daily_remaining"]),
        welcome_remaining=int(row["welcome_remaining"]),
        bonus_remaining=int(row["bonus_remaining"]),
        used_today=int(row["used_today"]),
        welcome_today=int(row.get("welcome_today", 0)),
        access=row.get("access", "ok"),
    )


def _entitlement(row: dict[str, Any]) -> Entitlement:
    return Entitlement(
        original_transaction_id=row["original_transaction_id"],
        user_id=row.get("user_id"),
        product_id=row["product_id"],
        plan=row["plan"],
        transaction_id=row["transaction_id"],
        purchase_date=parse_iso(row["purchase_date"]),
        expires_at=parse_iso(row["expires_at"]),
        revoked_at=_dt(row.get("revoked_at")),
        grace_expires_at=_dt(row.get("grace_expires_at")),
        auto_renew=bool(row.get("auto_renew", True)),
        environment=row.get("environment"),
        updated_at=_dt(row.get("updated_at")),
    )


class PostgrestRpc:
    """Calls Postgres functions through Supabase's PostgREST endpoint."""

    def __init__(
        self,
        url: str,
        service_role_key: str,
        timeout: float = 10.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=url.rstrip("/") + "/rest/v1",
            headers={
                "apikey": service_role_key,
                "Authorization": f"Bearer {service_role_key}",
                "Content-Type": "application/json",
            },
            timeout=timeout,
            transport=transport,
        )

    async def __call__(self, name: str, params: dict[str, Any]) -> Any:
        try:
            resp = await self._client.post(f"/rpc/{name}", json=params)
        except httpx.HTTPError as exc:
            raise StoreError(f"{name}: {type(exc).__name__}", transient=True) from exc
        if resp.status_code >= 400:
            # PostgREST error body: {"code", "message", "details", "hint"}.
            # Our functions only ever raise short fixed messages.
            message = ""
            try:
                message = str(resp.json().get("message", ""))[:200]
            except Exception:  # noqa: BLE001 - body may not be JSON
                pass
            raise StoreError(
                f"{name}: http {resp.status_code} {message}".strip(),
                transient=resp.status_code >= 500,
            )
        if not resp.content:
            return None
        return resp.json()

    async def aclose(self) -> None:
        await self._client.aclose()


class SupabaseStore:
    def __init__(
        self,
        url: str = "",
        service_role_key: str = "",
        config: Optional[StoreConfig] = None,
        *,
        clock: Optional[Callable[[], datetime]] = None,
        rpc: Optional[Rpc] = None,
    ) -> None:
        self.config = config or StoreConfig()
        self._clock = clock
        if rpc is None:
            if not url or not service_role_key:
                raise ValueError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required")
            rpc = PostgrestRpc(url, service_role_key)
        self._rpc_impl = rpc

    def now(self) -> datetime:
        return self._clock() if self._clock else utcnow()

    def _p_now(self) -> Optional[str]:
        # No injected clock: let the database clock decide (one clock for all machines).
        return _ts(self._clock()) if self._clock else None

    async def _rpc(self, name: str, params: dict[str, Any], *, retry: bool = False) -> Any:
        """`retry` only for calls that are safe to repeat (reads, keyed debits)."""
        attempts = 2 if retry else 1
        for attempt in range(attempts):
            try:
                return await self._rpc_impl(name, params)
            except StoreError as exc:
                if attempt + 1 < attempts and exc.transient:
                    log.warning("store call failed, retrying", extra={"rpc": name})
                    await asyncio.sleep(0.2)
                    continue
                raise
        raise StoreError(name)  # pragma: no cover

    def _limits(self) -> dict[str, int]:
        limits = self.config.limits
        return {
            "p_welcome": limits.welcome_seconds,
            "p_daily": limits.daily_seconds,
            "p_plan": limits.plan_seconds,
            "p_trip": limits.trip_seconds,
        }

    # ------------------------------------------------------------------ identity

    async def device_sign_in(self, install_hash: str, platform: str, app_version: str) -> User:
        row = await self._rpc(
            "oris_device_sign_in",
            {
                "p_install_hash": install_hash,
                "p_platform": platform,
                "p_app_version": app_version,
                "p_now": self._p_now(),
            },
        )
        user = _user(row)
        if user is None:
            raise StoreError("oris_device_sign_in returned no user")
        return user

    async def apple_sign_in(
        self, install_hash: str, apple_sub: str, email: Optional[str], name: Optional[str]
    ) -> User:
        row = await self._rpc(
            "oris_apple_sign_in",
            {
                "p_install_hash": install_hash,
                "p_apple_sub": apple_sub,
                "p_email": email,
                "p_name": name,
                "p_now": self._p_now(),
            },
        )
        user = _user(row)
        if user is None:
            raise StoreError("oris_apple_sign_in returned no user")
        return user

    async def get_user(self, user_id: str) -> Optional[User]:
        return _user(await self._rpc("oris_get_user", {"p_user_id": user_id}, retry=True))

    async def delete_user(self, user_id: str) -> None:
        await self._rpc("oris_delete_user", {"p_user_id": user_id})

    async def add_deletion_reason(
        self, reason: Optional[str], comment: Optional[str], plan: str, account_age_days: int
    ) -> None:
        await self._rpc(
            "oris_add_deletion_reason",
            {
                "p_reason": reason,
                "p_comment": comment,
                "p_plan": plan,
                "p_account_age_days": account_age_days,
                "p_now": self._p_now(),
            },
        )

    async def save_apple_token(self, user_id: str, refresh_token: str) -> None:
        await self._rpc(
            "oris_save_apple_token", {"p_user_id": user_id, "p_refresh_token": refresh_token}
        )

    async def apple_token(self, user_id: str) -> Optional[str]:
        return await self._rpc("oris_apple_token", {"p_user_id": user_id}, retry=True)

    # ---------------------------------------------------------- free-minute access

    async def install_access(self, install_hash: str) -> Optional[str]:
        return await self._rpc("oris_install_access", {"p_install_hash": install_hash}, retry=True)

    async def set_install_access(
        self, install_hash: str, state: str, subject_hash: Optional[str]
    ) -> None:
        await self._rpc(
            "oris_set_install_access",
            {
                "p_install_hash": install_hash,
                "p_state": state,
                "p_subject_hash": subject_hash,
                "p_now": self._p_now(),
            },
        )

    async def subject_had_trial(self, subject_hash: str) -> bool:
        return bool(
            await self._rpc("oris_subject_had_trial", {"p_subject_hash": subject_hash}, retry=True)
        )

    async def block_user(self, user_id: str, reason: str) -> int:
        return int(
            await self._rpc(
                "oris_block_user", {"p_user_id": user_id, "p_reason": reason, "p_now": self._p_now()}
            )
        )

    # ------------------------------------------------------------ refresh tokens

    async def insert_refresh_token(
        self, *, token_hash: str, user_id: str, install_hash: str, family_id: str, expires_at: datetime
    ) -> None:
        await self._rpc(
            "oris_insert_refresh_token",
            {
                "p_token_hash": token_hash,
                "p_user_id": user_id,
                "p_install_hash": install_hash,
                "p_family_id": family_id,
                "p_expires_at": _ts(expires_at),
                "p_now": self._p_now(),
            },
        )

    async def rotate_refresh_token(
        self, *, old_hash: str, new_hash: str, new_expires_at: datetime
    ) -> RotateResult:
        row = await self._rpc(
            "oris_rotate_refresh_token",
            {
                "p_old_hash": old_hash,
                "p_new_hash": new_hash,
                "p_new_expires_at": _ts(new_expires_at),
                "p_now": self._p_now(),
            },
        )
        return RotateResult(
            row["status"], row.get("user_id"), row.get("install_hash"), row.get("family_id")
        )

    async def revoke_refresh_family(self, family_id: str) -> None:
        await self._rpc(
            "oris_revoke_refresh_family", {"p_family_id": family_id, "p_now": self._p_now()}
        )

    # --------------------------------------------------------------------- usage

    async def get_balance(self, user_id: str, install_hash: str) -> Balance:
        row = await self._rpc(
            "oris_balance",
            {
                "p_user_id": user_id,
                "p_install_hash": install_hash,
                **self._limits(),
                "p_now": self._p_now(),
            },
            retry=True,
        )
        return _balance(row)

    async def debit(
        self, user_id: str, install_hash: str, seconds: int, idempotency_key: str
    ) -> DebitResult:
        row = await self._rpc(
            "oris_debit",
            {
                "p_user_id": user_id,
                "p_install_hash": install_hash,
                "p_seconds": int(seconds),
                "p_idempotency_key": idempotency_key,
                **self._limits(),
                "p_now": self._p_now(),
            },
            retry=True,  # safe: the idempotency key makes a repeat a no-op
        )
        return DebitResult(
            debited=int(row["debited"]),
            replayed=bool(row["replayed"]),
            by_bucket={k: int(v) for k, v in (row.get("by_bucket") or {}).items()},
            balance=_balance(row["balance"]),
        )

    async def grant_bonus(
        self, user_id: str, seconds: int, idempotency_key: str, reason: str
    ) -> bool:
        return bool(
            await self._rpc(
                "oris_grant_bonus",
                {
                    "p_user_id": user_id,
                    "p_seconds": int(seconds),
                    "p_idempotency_key": idempotency_key,
                    "p_reason": reason,
                    "p_now": self._p_now(),
                },
                retry=True,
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
        row = await self._rpc(
            "oris_apply_transaction",
            {
                "p_tx": tx.to_json(),
                "p_user_id": user_id,
                "p_notification": _notification(notification),
                "p_now": self._p_now(),
            },
        )
        return row["status"]

    async def record_notification(self, notification: NotificationMeta) -> bool:
        return bool(
            await self._rpc(
                "oris_record_notification",
                {"p_notification": _notification(notification), "p_now": self._p_now()},
            )
        )

    async def list_entitlements(self, user_id: str) -> list[Entitlement]:
        rows = await self._rpc("oris_list_entitlements", {"p_user_id": user_id}, retry=True)
        return [_entitlement(r) for r in rows or []]

    # ------------------------------------------------------------------ sessions

    async def list_sessions(self, user_id: str, since: Optional[datetime]) -> list[dict[str, Any]]:
        rows = await self._rpc(
            "oris_list_sessions", {"p_user_id": user_id, "p_since": _ts(since)}, retry=True
        )
        out = []
        for row in rows or []:
            item = dict(row)
            item["started_at"] = parse_iso(item["started_at"])
            out.append(item)
        return out

    async def upsert_session(self, user_id: str, session: dict[str, Any]) -> str:
        payload = dict(session)
        payload["started_at"] = _ts(payload["started_at"])
        row = await self._rpc(
            "oris_upsert_session",
            {"p_user_id": user_id, "p_session": payload, "p_now": self._p_now()},
        )
        return row["status"]

    async def delete_session(self, user_id: str, session_id: str) -> None:
        await self._rpc("oris_delete_session", {"p_user_id": user_id, "p_session_id": session_id})

    async def delete_all_sessions(self, user_id: str) -> None:
        await self._rpc("oris_delete_all_sessions", {"p_user_id": user_id})

    # ----------------------------------------------------------------- referrals

    async def referral_summary(self, user_id: str, install_hash: str) -> ReferralSummary:
        row = await self._rpc(
            "oris_referral_summary",
            {
                "p_user_id": user_id,
                "p_install_hash": install_hash,
                "p_window_days": self.config.referral_window_days,
                "p_now": self._p_now(),
            },
            retry=True,
        )
        return ReferralSummary(row["code"], int(row["claimed"]), bool(row["can_claim"]))

    async def claim_referral(self, user_id: str, install_hash: str, code: str) -> str:
        row = await self._rpc(
            "oris_claim_referral",
            {
                "p_user_id": user_id,
                "p_install_hash": install_hash,
                "p_code": code,
                "p_bonus": self.config.referral_bonus_seconds,
                "p_window_days": self.config.referral_window_days,
                "p_now": self._p_now(),
            },
        )
        return row["status"]

    # --------------------------------------------------------------- promo codes

    async def redeem_promo(self, user_id: str, install_hash: str, code: str) -> PromoResult:
        row = await self._rpc(
            "oris_redeem_promo",
            {"p_user_id": user_id, "p_install_hash": install_hash, "p_code": code, "p_now": self._p_now()},
        )
        ends = row.get("plan_expires_at")
        return PromoResult(
            status=row["status"],
            bonus_seconds=int(row.get("bonus_seconds") or 0),
            plan=row.get("plan"),
            plan_days=row.get("plan_days"),
            plan_expires_at=parse_iso(ends) if ends else None,
        )

    # ------------------------------------------------------------------ feedback

    async def add_feedback(
        self, user_id: str, message: str, email: Optional[str], context: Any
    ) -> bool:
        return bool(
            await self._rpc(
                "oris_add_feedback",
                {
                    "p_user_id": user_id,
                    "p_message": message,
                    "p_email": email,
                    "p_context": context,
                    "p_max_per_day": self.config.feedback_per_day,
                    "p_now": self._p_now(),
                },
            )
        )

    # ------------------------------------------------------------------- clarify

    async def clarify_free_remaining(self, user_id: str, install_hash: str) -> int:
        return int(
            await self._rpc(
                "oris_clarify_free_remaining",
                {
                    "p_user_id": user_id,
                    "p_install_hash": install_hash,
                    "p_limit": self.config.clarify_free_total,
                },
                retry=True,
            )
        )

    async def use_free_clarify(self, user_id: str, install_hash: str) -> Optional[int]:
        row = await self._rpc(
            "oris_use_free_clarify",
            {
                "p_user_id": user_id,
                "p_install_hash": install_hash,
                "p_limit": self.config.clarify_free_total,
                "p_now": self._p_now(),
            },
        )
        return int(row["remaining"]) if row["used"] else None

    async def aclose(self) -> None:
        close = getattr(self._rpc_impl, "aclose", None)
        if close is not None:
            await close()


def _notification(n: Optional[NotificationMeta]) -> Optional[dict[str, Any]]:
    if n is None:
        return None
    return {"uuid": n.uuid, "type": n.type, "subtype": n.subtype}
