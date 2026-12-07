"""Apple In-App Purchase: StoreKit 2 JWS verification and App Store Server
Notifications V2.

Layers
------
1. A *verifier* turns signed data into plain `TransactionInfo` /
   `NotificationInfo`:
     * `AppleVerifier`  (APPSTORE_ENV=sandbox|production) uses Apple's
       `app-store-server-library` `SignedDataVerifier`: x5c chain validated to
       the Apple root certificates in `certs/`, OCSP checked, bundle id (and
       app Apple id in production) checked.
     * `XcodeVerifier`  (APPSTORE_ENV=xcode) decodes the payload WITHOUT
       chain validation, because local StoreKit testing signs with a local
       certificate. It still requires our bundle id. Never allowed in prod
       (see Settings.problems()).
     * `UnavailableVerifier` is what you get in sandbox/production when no
       root certificates are present: every call fails closed.
2. Pure functions map that to a `TransactionUpdate` (what the entitlement
   should become). The store applies it atomically.

Entitlement state is derived from dates, never stored as a flag:
   revoked_at set           -> revoked
   now < expires_at         -> active
   now < grace_expires_at   -> grace   (billing retry with grace period)
   otherwise                -> expired
so a missed notification can delay a renewal showing up but can never leave
a lapsed subscription active.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Protocol

import jwt

from .config import Settings
from .metering import PLAN_TRIP, TRIP_PERIOD
from .models import NotificationMeta, TransactionUpdate

log = logging.getLogger("oris.appstore")

UTC = timezone.utc

HANDLED_NOTIFICATIONS = frozenset(
    {
        "SUBSCRIBED",
        "DID_RENEW",
        "EXPIRED",
        "DID_FAIL_TO_RENEW",
        "GRACE_PERIOD_EXPIRED",
        "REFUND",
        "REVOKE",
        "DID_CHANGE_RENEWAL_STATUS",
    }
)


class AppStoreError(Exception):
    """The signed data is not acceptable (bad signature, wrong app, unknown product)."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


class AppStoreUnavailable(Exception):
    """Verification cannot be done right now (no root certificates, OCSP unreachable)."""


# ------------------------------------------------------------------ plain payloads


@dataclass(frozen=True)
class TransactionInfo:
    transaction_id: str
    original_transaction_id: str
    product_id: str
    bundle_id: Optional[str]
    purchase_date: datetime
    expires_date: Optional[datetime]
    revocation_date: Optional[datetime]
    app_account_token: Optional[str]
    environment: Optional[str]


@dataclass(frozen=True)
class RenewalInfo:
    auto_renew: Optional[bool]
    grace_period_expires_date: Optional[datetime]


@dataclass(frozen=True)
class NotificationInfo:
    uuid: str
    type: str
    subtype: Optional[str]
    transaction: Optional[TransactionInfo]
    renewal: Optional[RenewalInfo]

    @property
    def meta(self) -> NotificationMeta:
        return NotificationMeta(self.uuid, self.type, self.subtype)


def _ms(value: Any) -> Optional[datetime]:
    """Apple timestamps are milliseconds since the epoch."""
    if value is None:
        return None
    return datetime.fromtimestamp(int(value) / 1000, tz=UTC)


def _raw(value: Any) -> Any:
    """Enum -> its raw value (the library decodes some fields to enums)."""
    return getattr(value, "value", value)


def transaction_from_claims(claims: Mapping[str, Any]) -> TransactionInfo:
    try:
        return TransactionInfo(
            transaction_id=str(claims["transactionId"]),
            original_transaction_id=str(claims["originalTransactionId"]),
            product_id=str(claims["productId"]),
            bundle_id=claims.get("bundleId"),
            purchase_date=_ms(claims["purchaseDate"]),  # type: ignore[arg-type]
            expires_date=_ms(claims.get("expiresDate")),
            revocation_date=_ms(claims.get("revocationDate")),
            app_account_token=claims.get("appAccountToken"),
            environment=_raw(claims.get("environment")),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise AppStoreError("invalid_transaction", "transaction is missing required fields") from exc


def renewal_from_claims(claims: Mapping[str, Any]) -> RenewalInfo:
    status = _raw(claims.get("autoRenewStatus"))
    return RenewalInfo(
        auto_renew=None if status is None else int(status) == 1,
        grace_period_expires_date=_ms(claims.get("gracePeriodExpiresDate")),
    )


# ------------------------------------------------------------------------ verifiers


class AppStoreVerifier(Protocol):
    """Synchronous (the Apple library does blocking OCSP calls): run in a thread."""

    def verify_transaction(self, signed_transaction: str) -> TransactionInfo: ...

    def verify_notification(self, signed_payload: str) -> NotificationInfo: ...


def _decode_unverified(jws: str) -> dict[str, Any]:
    try:
        claims = jwt.decode(jws, options={"verify_signature": False})
    except jwt.PyJWTError as exc:
        raise AppStoreError("invalid_jws", "not a decodable JWS") from exc
    if not isinstance(claims, dict):
        raise AppStoreError("invalid_jws", "JWS payload is not an object")
    return claims


class XcodeVerifier:
    """Local StoreKit testing only: no certificate chain validation."""

    def __init__(self, bundle_id: str) -> None:
        self._bundle_id = bundle_id

    def _check_app(self, claims: Mapping[str, Any]) -> None:
        if claims.get("bundleId") != self._bundle_id:
            raise AppStoreError("wrong_app", "bundle id does not match")
        environment = _raw(claims.get("environment"))
        if environment not in (None, "Xcode"):
            # Apple-signed data must go through real verification.
            raise AppStoreError("wrong_environment", "expected the Xcode environment")

    def verify_transaction(self, signed_transaction: str) -> TransactionInfo:
        claims = _decode_unverified(signed_transaction)
        self._check_app(claims)
        return transaction_from_claims(claims)

    def verify_notification(self, signed_payload: str) -> NotificationInfo:
        outer = _decode_unverified(signed_payload)
        note_uuid, note_type = outer.get("notificationUUID"), outer.get("notificationType")
        if not note_uuid or not note_type:
            raise AppStoreError("invalid_notification", "notification is missing its id or type")
        data = outer.get("data") or {}
        transaction = renewal = None
        if data:
            self._check_app(data)
            if data.get("signedTransactionInfo"):
                transaction = self.verify_transaction(data["signedTransactionInfo"])
            if data.get("signedRenewalInfo"):
                renewal = renewal_from_claims(_decode_unverified(data["signedRenewalInfo"]))
        return NotificationInfo(str(note_uuid), str(note_type), outer.get("subtype"), transaction, renewal)


class UnavailableVerifier:
    def __init__(self, reason: str) -> None:
        self._reason = reason

    def verify_transaction(self, signed_transaction: str) -> TransactionInfo:
        raise AppStoreUnavailable(self._reason)

    def verify_notification(self, signed_payload: str) -> NotificationInfo:
        raise AppStoreUnavailable(self._reason)


def _attrs(obj: Any, names: tuple[str, ...]) -> dict[str, Any]:
    return {name: getattr(obj, name, None) for name in names}


_TX_FIELDS = (
    "transactionId",
    "originalTransactionId",
    "productId",
    "bundleId",
    "purchaseDate",
    "expiresDate",
    "revocationDate",
    "appAccountToken",
)


class AppleVerifier:
    """Real verification with Apple's App Store Server Library."""

    def __init__(self, verifiers: list[Any]) -> None:
        # In production: [production, sandbox]; the second is tried only when
        # the first says "wrong environment" (App Review / TestFlight).
        self._verifiers = verifiers

    def _each(self, fn):  # noqa: ANN001, ANN202
        from appstoreserverlibrary.signed_data_verifier import (
            VerificationException,
            VerificationStatus,
        )

        last: Optional[Exception] = None
        for verifier in self._verifiers:
            try:
                return fn(verifier)
            except VerificationException as exc:
                last = exc
                if exc.status == VerificationStatus.INVALID_ENVIRONMENT:
                    continue
                if exc.status == VerificationStatus.RETRYABLE_VERIFICATION_FAILURE:
                    raise AppStoreUnavailable("certificate status check failed") from exc
                raise AppStoreError("verification_failed", exc.status.name) from exc
        raise AppStoreError("wrong_environment", "signed for a different App Store environment") from last

    @staticmethod
    def _tx(decoded: Any) -> TransactionInfo:
        claims = _attrs(decoded, _TX_FIELDS)
        claims["environment"] = getattr(decoded, "rawEnvironment", None) or _raw(
            getattr(decoded, "environment", None)
        )
        return transaction_from_claims(claims)

    def verify_transaction(self, signed_transaction: str) -> TransactionInfo:
        return self._each(
            lambda v: self._tx(v.verify_and_decode_signed_transaction(signed_transaction))
        )

    def verify_notification(self, signed_payload: str) -> NotificationInfo:
        def run(verifier: Any) -> NotificationInfo:
            body = verifier.verify_and_decode_notification(signed_payload)
            note_type = getattr(body, "rawNotificationType", None) or _raw(body.notificationType)
            subtype = getattr(body, "rawSubtype", None) or _raw(body.subtype)
            if not body.notificationUUID or not note_type:
                raise AppStoreError("invalid_notification", "notification is missing its id or type")
            transaction = renewal = None
            data = body.data
            if data is not None and data.signedTransactionInfo:
                transaction = self._tx(
                    verifier.verify_and_decode_signed_transaction(data.signedTransactionInfo)
                )
            if data is not None and data.signedRenewalInfo:
                info = verifier.verify_and_decode_renewal_info(data.signedRenewalInfo)
                renewal = renewal_from_claims(
                    {
                        "autoRenewStatus": getattr(info, "rawAutoRenewStatus", None),
                        "gracePeriodExpiresDate": info.gracePeriodExpiresDate,
                    }
                )
            return NotificationInfo(str(body.notificationUUID), str(note_type), subtype, transaction, renewal)

        return self._each(run)


def load_root_certificates(certs_dir: str) -> list[bytes]:
    """Apple root CA certificates (DER, *.cer / *.der) from `certs_dir`."""
    root = Path(certs_dir)
    if not root.is_dir():
        return []
    return [p.read_bytes() for p in sorted(root.iterdir()) if p.suffix.lower() in (".cer", ".der")]


def build_verifier(settings: Settings) -> AppStoreVerifier:
    if settings.appstore_env == "xcode":
        log.warning(
            "appstore: APPSTORE_ENV=xcode, purchases are accepted WITHOUT signature "
            "verification (local StoreKit testing only)"
        )
        return XcodeVerifier(settings.apple_bundle_id)

    roots = load_root_certificates(settings.appstore_certs_dir)
    if not roots:
        reason = (
            f"no Apple root certificates (*.cer) found in '{settings.appstore_certs_dir}/'; "
            "purchase verification and App Store notifications are DISABLED (failing closed). "
            "See README: 'Apple root certificates'."
        )
        log.error("appstore: %s", reason)
        return UnavailableVerifier("Apple root certificates are not installed")

    from appstoreserverlibrary.models.Environment import Environment
    from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier

    def make(environment: Any) -> Any:
        return SignedDataVerifier(
            root_certificates=roots,
            enable_online_checks=True,
            environment=environment,
            bundle_id=settings.apple_bundle_id,
            app_apple_id=settings.appstore_apple_id,
        )

    if settings.appstore_env == "production":
        verifiers = [make(Environment.PRODUCTION)]
        if settings.appstore_allow_sandbox:
            verifiers.append(make(Environment.SANDBOX))
    else:
        verifiers = [make(Environment.SANDBOX)]
    log.info(
        "appstore: verifying with %d Apple root certificate(s)",
        len(roots),
        extra={"appstore_env": settings.appstore_env, "environments": len(verifiers)},
    )
    return AppleVerifier(verifiers)


# ------------------------------------------------- payload -> entitlement update


def _account_token(value: Optional[str]) -> Optional[str]:
    """appAccountToken is the Oris user id; keep it only if it is a UUID."""
    if not value:
        return None
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return None


def update_from_transaction(info: TransactionInfo, product_plans: Mapping[str, str]) -> TransactionUpdate:
    """verify / restore: sync the entitlement to this transaction."""
    plan = product_plans.get(info.product_id)
    if plan is None:
        raise AppStoreError("unknown_product", "product id is not an Oris plan")
    expires = info.expires_date
    if expires is None:
        if plan != PLAN_TRIP:
            raise AppStoreError("invalid_transaction", "subscription has no expiry date")
        expires = info.purchase_date + TRIP_PERIOD
    return TransactionUpdate(
        original_transaction_id=info.original_transaction_id,
        transaction_id=info.transaction_id,
        product_id=info.product_id,
        plan=plan,
        purchase_date=info.purchase_date,
        expires_at=expires,
        revoked_at=info.revocation_date,
        app_account_token=_account_token(info.app_account_token),
        environment=info.environment,
    )


def update_from_notification(
    note: NotificationInfo, product_plans: Mapping[str, str], now: datetime
) -> Optional[TransactionUpdate]:
    """What an App Store Server Notification V2 does to the entitlement.

    None = nothing to change (unhandled type, no transaction, or not one of
    our products); the caller still records the notification uuid.
    """
    if note.type not in HANDLED_NOTIFICATIONS or note.transaction is None:
        return None
    if note.transaction.product_id not in product_plans:
        return None
    base = update_from_transaction(note.transaction, product_plans)
    auto = note.renewal.auto_renew if note.renewal else None
    grace_until = note.renewal.grace_period_expires_date if note.renewal else None

    if note.type in ("SUBSCRIBED", "DID_RENEW"):
        return replace(base, auto_renew=True if auto is None else auto, grace_mode="clear")
    if note.type == "EXPIRED":
        return replace(base, auto_renew=auto, grace_mode="clear", cap_expiry=True)
    if note.type == "DID_FAIL_TO_RENEW":
        if note.subtype == "GRACE_PERIOD" and grace_until is not None:
            # Billing retry with a grace period: service continues until then.
            return replace(base, auto_renew=auto, grace_mode="set", grace_expires_at=grace_until)
        return replace(base, auto_renew=auto, grace_mode="clear")
    if note.type == "GRACE_PERIOD_EXPIRED":
        return replace(base, auto_renew=auto, grace_mode="clear", cap_expiry=True)
    if note.type in ("REFUND", "REVOKE"):
        return replace(base, revoked_at=base.revoked_at or now)
    if note.type == "DID_CHANGE_RENEWAL_STATUS":
        if note.subtype == "AUTO_RENEW_ENABLED":
            auto = True
        elif note.subtype == "AUTO_RENEW_DISABLED":
            auto = False
        return replace(base, auto_renew=auto)
    return None  # pragma: no cover - HANDLED_NOTIFICATIONS is exhaustive above


__all__ = [
    "AppStoreError",
    "AppStoreUnavailable",
    "AppStoreVerifier",
    "AppleVerifier",
    "NotificationInfo",
    "RenewalInfo",
    "TransactionInfo",
    "UnavailableVerifier",
    "XcodeVerifier",
    "build_verifier",
    "load_root_certificates",
    "update_from_notification",
    "update_from_transaction",
]
