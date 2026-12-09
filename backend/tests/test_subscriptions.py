"""Apple In-App Purchase in APPSTORE_ENV=xcode with locally signed JWS
(ES256, self-signed certificate in x5c: the shape local StoreKit testing produces)."""

from __future__ import annotations

import asyncio
import base64
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.appstore import (
    AppleVerifier,
    AppStoreError,
    AppStoreUnavailable,
    NotificationInfo,
    RenewalInfo,
    TransactionInfo,
    XcodeVerifier,
    build_verifier,
    load_root_certificates,
    update_from_notification,
    update_from_transaction,
)

from .conftest import T0, make_settings, sign_in

UTC = timezone.utc
BUNDLE = "com.xectalabs.oris"
MONTHLY = f"{BUNDLE}.premium.monthly"
ANNUAL = f"{BUNDLE}.premium.annual"
TRIP = f"{BUNDLE}.premium.trip"
PLANS = {MONTHLY: "monthly", ANNUAL: "annual", TRIP: "trip"}


class LocalStoreKit:
    """Signs transactions and notifications the way Xcode's StoreKit testing does."""

    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "StoreKit Testing in Xcode")])
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(self.key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime(2026, 1, 1, tzinfo=UTC))
            .not_valid_after(datetime(2036, 1, 1, tzinfo=UTC))
            .sign(self.key, hashes.SHA256())
        )
        self.x5c = [base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()]
        self._counter = 0

    def sign(self, claims: dict[str, Any]) -> str:
        return jwt.encode(claims, self.key, algorithm="ES256", headers={"x5c": self.x5c})

    def transaction(
        self,
        *,
        product: str = MONTHLY,
        purchase: datetime = T0,
        days: Optional[float] = 30,
        original_id: str = "2000000000000001",
        transaction_id: Optional[str] = None,
        account: Optional[str] = None,
        revoked: Optional[datetime] = None,
        bundle: str = BUNDLE,
        environment: Optional[str] = "Xcode",
    ) -> str:
        self._counter += 1
        claims: dict[str, Any] = {
            "transactionId": transaction_id or f"{original_id}-{int(purchase.timestamp())}",
            "originalTransactionId": original_id,
            "bundleId": bundle,
            "productId": product,
            "purchaseDate": int(purchase.timestamp() * 1000),
            "originalPurchaseDate": int(purchase.timestamp() * 1000),
            "type": "Auto-Renewable Subscription",
            "inAppOwnershipType": "PURCHASED",
            "signedDate": int(purchase.timestamp() * 1000) + self._counter,
            "quantity": 1,
        }
        if days is not None:
            claims["expiresDate"] = int((purchase + timedelta(days=days)).timestamp() * 1000)
        if environment is not None:
            claims["environment"] = environment
        if account is not None:
            claims["appAccountToken"] = account
        if revoked is not None:
            claims["revocationDate"] = int(revoked.timestamp() * 1000)
            claims["revocationReason"] = 0
        return self.sign(claims)

    def notification(
        self,
        kind: str,
        signed_transaction: Optional[str],
        *,
        subtype: Optional[str] = None,
        note_uuid: Optional[str] = None,
        auto_renew: Optional[bool] = None,
        grace_until: Optional[datetime] = None,
    ) -> dict[str, str]:
        data: dict[str, Any] = {"bundleId": BUNDLE, "environment": "Xcode"}
        if signed_transaction is not None:
            data["signedTransactionInfo"] = signed_transaction
        renewal: dict[str, Any] = {}
        if auto_renew is not None:
            renewal["autoRenewStatus"] = 1 if auto_renew else 0
        if grace_until is not None:
            renewal["gracePeriodExpiresDate"] = int(grace_until.timestamp() * 1000)
        if renewal:
            data["signedRenewalInfo"] = self.sign(renewal)
        outer: dict[str, Any] = {
            "notificationType": kind,
            "notificationUUID": note_uuid or str(uuid.uuid4()),
            "version": "2.0",
            "signedDate": 0,
            "data": data,
        }
        if subtype:
            outer["subtype"] = subtype
        return {"signedPayload": self.sign(outer)}


@pytest.fixture(scope="module")
def sk() -> LocalStoreKit:
    return LocalStoreKit()


def verify(env, user, signed: str):
    return env.client.post("/v1/subscriptions/verify", headers=user.headers, json={"signed_transaction": signed})


def notify(env, payload: dict):
    return env.client.post("/v1/app-store/notifications", json=payload)


def me(env, user) -> dict:
    return env.client.get("/v1/me", headers=user.headers).json()


# -------------------------------------------------------------------- verify


def test_verify_grants_the_plan_allowance(env, sk):
    user = sign_in(env.client)
    resp = verify(env, user, sk.transaction(account=user.user_id))
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "plan": {
            "id": "monthly",
            "product_id": MONTHLY,
            "renews_at": "2027-01-05T12:00:00Z",
            "expires_at": "2027-01-05T12:00:00Z",
            "status": "active",
        },
        "usage": {
            "remaining_seconds": 36000,
            "allowance_seconds": 36000,
            "period": "month",
            "resets_at": "2027-01-06T12:00:00Z",
            "daily_remaining_seconds": 0,
            "welcome_remaining_seconds": 1800,
            "bonus_remaining_seconds": 0,
            "used_today_seconds": 0,
            "phase": "plan",
            "limit_code": None,
        },
    }
    assert me(env, user)["plan"]["id"] == "monthly"
    ent = env.store.entitlements["2000000000000001"]
    assert (ent.user_id, ent.plan, ent.environment) == (user.user_id, "monthly", "Xcode")


def test_duplicate_verify_is_idempotent(env, sk):
    user = sign_in(env.client)
    signed = sk.transaction()
    first = verify(env, user, signed).json()
    asyncio.run(env.store.debit(user.user_id, "any-install", 100, "s:0"))
    second = verify(env, user, signed)
    assert second.status_code == 200
    assert second.json()["plan"] == first["plan"]
    assert second.json()["usage"]["remaining_seconds"] == 35900  # no second allowance
    assert len(env.store.entitlements) == 1


@pytest.mark.parametrize("product, plan, period, allowance", [
    (ANNUAL, "annual", "month", 36000),
    (TRIP, "trip", "month", 10800),
])
def test_products_map_to_plans(env, sk, product, plan, period, allowance):
    user = sign_in(env.client)
    days = 365 if plan == "annual" else 31
    body = verify(env, user, sk.transaction(product=product, days=days)).json()
    assert (body["plan"]["id"], body["usage"]["period"], body["usage"]["allowance_seconds"]) == (plan, period, allowance)
    assert body["usage"]["remaining_seconds"] == allowance


def test_verify_rejects_what_it_should(env, sk):
    user = sign_in(env.client)
    bad = [
        "not-a-jws",
        sk.transaction(bundle="com.someone.else"),
        sk.transaction(product="com.xectalabs.oris.premium.lifetime"),
        sk.transaction(environment="Production"),  # Apple-signed data must not take the unverified path
        sk.sign({"hello": "world", "bundleId": BUNDLE}),
        sk.transaction(product=MONTHLY, days=None),  # a subscription without an expiry
    ]
    for signed in bad:
        resp = verify(env, user, signed)
        assert resp.status_code == 400, signed
        assert resp.json()["error"]["code"] == "invalid_transaction"
    assert env.store.entitlements == {}
    assert env.client.post("/v1/subscriptions/verify", json={"signed_transaction": "x"}).status_code == 401
    assert env.client.post("/v1/subscriptions/verify", headers=user.headers, json={}).status_code == 400


def test_restore_applies_valid_transactions_and_skips_bad_ones(env, sk):
    user = sign_in(env.client)
    resp = env.client.post(
        "/v1/subscriptions/restore",
        headers=user.headers,
        json={"signed_transactions": ["garbage", sk.transaction(product=TRIP, days=7, original_id="31"),
                                      sk.transaction(product=MONTHLY, original_id="32")]},
    )
    assert resp.status_code == 200
    assert resp.json()["plan"]["id"] == "monthly"  # the bigger live plan wins
    assert set(env.store.entitlements) == {"31", "32"}
    nothing = env.client.post("/v1/subscriptions/restore", headers=user.headers, json={"signed_transactions": []})
    assert nothing.status_code == 200 and nothing.json()["plan"]["id"] == "monthly"
    all_bad = env.client.post("/v1/subscriptions/restore", headers=user.headers,
                              json={"signed_transactions": ["a", "b"]})
    assert all_bad.status_code == 400


def test_restore_on_another_account_moves_the_subscription_without_refilling_it(env, sk):
    buyer, other = sign_in(env.client), sign_in(env.client)
    signed = sk.transaction(account=buyer.user_id)
    verify(env, buyer, signed)
    asyncio.run(env.store.debit(buyer.user_id, "install-x", 30000, "s:0"))
    moved = env.client.post("/v1/subscriptions/restore", headers=other.headers,
                            json={"signed_transactions": [signed]}).json()
    assert (moved["plan"]["id"], moved["usage"]["remaining_seconds"]) == ("monthly", 6000)
    assert me(env, buyer)["plan"]["id"] == "free"


def test_plan_expires_on_its_own_without_any_notification(env, sk, clock):
    user = sign_in(env.client)
    verify(env, user, sk.transaction())
    clock.advance(days=30)
    user = sign_in(env.client, user.install_id)  # fresh access token
    body = me(env, user)
    assert body["plan"] == {"id": "free", "product_id": MONTHLY, "renews_at": None,
                            "expires_at": "2027-01-05T12:00:00Z", "status": "expired"}
    assert (body["usage"]["period"], body["usage"]["remaining_seconds"]) == ("day", 1800)


# ------------------------------------------------------------- notifications


def test_expiry_notification_removes_the_plan(env, sk, clock):
    user = sign_in(env.client)
    signed = sk.transaction()
    verify(env, user, signed)
    clock.advance(days=2)
    user = sign_in(env.client, user.install_id)  # fresh access token (they last an hour)
    resp = notify(env, sk.notification("EXPIRED", signed, subtype="VOLUNTARY", auto_renew=False))
    assert resp.status_code == 200 and resp.json() == {"ok": True}
    plan = me(env, user)["plan"]
    assert (plan["id"], plan["status"], plan["renews_at"]) == ("free", "expired", None)
    assert me(env, user)["usage"]["remaining_seconds"] == 1800


def test_refund_notification_revokes_and_duplicate_notification_is_ignored(env, sk, clock):
    user = sign_in(env.client)
    signed = sk.transaction()
    verify(env, user, signed)
    refund = sk.notification(
        "REFUND", sk.transaction(revoked=T0 + timedelta(hours=3)), note_uuid="11111111-aaaa-bbbb-cccc-000000000001")
    assert notify(env, refund).status_code == 200
    plan = me(env, user)["plan"]
    assert (plan["id"], plan["status"]) == ("free", "revoked")

    # the user buys again; the new period is active
    clock.advance(days=1)
    user = sign_in(env.client, user.install_id)
    again = sk.transaction(purchase=clock())
    assert verify(env, user, again).json()["plan"]["status"] == "active"
    # Apple re-delivers the old REFUND (same notificationUUID): nothing changes
    assert notify(env, refund).status_code == 200
    assert me(env, user)["plan"]["status"] == "active"
    assert len(env.store.notifications) == 1
    # ... and a late REFUND for the OLD period (new uuid) does not revoke the new one
    late = sk.notification("REFUND", sk.transaction(revoked=T0 + timedelta(hours=3)))
    assert notify(env, late).status_code == 200
    assert me(env, user)["plan"]["status"] == "active"


def test_revoke_notification(env, sk):
    user = sign_in(env.client)
    signed = sk.transaction()
    verify(env, user, signed)
    notify(env, sk.notification("REVOKE", signed))  # family sharing withdrawn: no revocationDate
    assert me(env, user)["plan"]["status"] == "revoked"


def test_renewal_grace_period_and_renewal_status_notifications(env, sk, clock):
    user = sign_in(env.client)
    first = sk.transaction()
    verify(env, user, first)

    notify(env, sk.notification("DID_CHANGE_RENEWAL_STATUS", first, subtype="AUTO_RENEW_DISABLED", auto_renew=False))
    plan = me(env, user)["plan"]
    assert (plan["status"], plan["renews_at"], plan["expires_at"]) == ("active", None, "2027-01-05T12:00:00Z")
    notify(env, sk.notification("DID_CHANGE_RENEWAL_STATUS", first, subtype="AUTO_RENEW_ENABLED", auto_renew=True))
    assert me(env, user)["plan"]["renews_at"] == "2027-01-05T12:00:00Z"

    # the renewal fails; Apple grants a billing grace period
    clock.set(T0 + timedelta(days=30, minutes=5))
    user = sign_in(env.client, user.install_id)
    assert me(env, user)["plan"]["status"] == "expired"
    grace_until = T0 + timedelta(days=36)
    notify(env, sk.notification("DID_FAIL_TO_RENEW", first, subtype="GRACE_PERIOD", grace_until=grace_until))
    plan = me(env, user)["plan"]
    assert (plan["id"], plan["status"], plan["expires_at"], plan["renews_at"]) == (
        "monthly", "grace", "2027-01-11T12:00:00Z", None)
    assert me(env, user)["usage"]["period"] == "month"

    # billing recovers: DID_RENEW with the next period
    renewed = sk.transaction(purchase=T0 + timedelta(days=30))
    notify(env, sk.notification("DID_RENEW", renewed, subtype="BILLING_RECOVERY", auto_renew=True))
    plan = me(env, user)["plan"]
    assert (plan["status"], plan["expires_at"]) == ("active", "2027-02-04T12:00:00Z")
    assert env.store.entitlements["2000000000000001"].grace_expires_at is None

    # next time the grace period runs out
    clock.set(T0 + timedelta(days=61))
    user = sign_in(env.client, user.install_id)
    notify(env, sk.notification("DID_FAIL_TO_RENEW", renewed, subtype="GRACE_PERIOD",
                                grace_until=T0 + timedelta(days=66)))
    assert me(env, user)["plan"]["status"] == "grace"
    notify(env, sk.notification("GRACE_PERIOD_EXPIRED", renewed, auto_renew=True))
    assert me(env, user)["plan"]["status"] == "expired"
    # a failed renewal WITHOUT a grace period gives no extra service
    notify(env, sk.notification("DID_FAIL_TO_RENEW", renewed))
    assert me(env, user)["plan"]["id"] == "free"


def test_subscribed_notification_before_verify_attaches_by_app_account_token(env, sk):
    user = sign_in(env.client)
    signed = sk.transaction(account=user.user_id.upper())  # StoreKit reports UUIDs in upper case
    assert notify(env, sk.notification("SUBSCRIBED", signed, subtype="INITIAL_BUY", auto_renew=True)).status_code == 200
    assert me(env, user)["plan"]["id"] == "monthly"


def test_unhandled_and_foreign_notifications_are_acknowledged_and_remembered(env, sk):
    user = sign_in(env.client)
    verify(env, user, sk.transaction())
    for payload in (
        sk.notification("TEST", None),
        sk.notification("PRICE_INCREASE", sk.transaction()),
        sk.notification("DID_RENEW", sk.transaction(product="com.xectalabs.oris.coins.100", original_id="77")),
    ):
        assert notify(env, payload).status_code == 200
    assert len(env.store.notifications) == 3 and len(env.store.entitlements) == 1
    assert me(env, user)["plan"]["status"] == "active"


def test_notifications_are_rejected_when_not_ours_or_malformed(env, sk):
    assert notify(env, {"signedPayload": "garbage"}).status_code == 400
    assert notify(env, {}).status_code == 400
    foreign = sk.sign({"notificationType": "REFUND", "notificationUUID": "u-1",
                       "data": {"bundleId": "com.someone.else", "environment": "Xcode",
                                "signedTransactionInfo": sk.transaction()}})
    resp = notify(env, {"signedPayload": foreign})
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "invalid_notification"
    no_uuid = sk.sign({"notificationType": "REFUND", "data": {"bundleId": BUNDLE}})
    assert notify(env, {"signedPayload": no_uuid}).status_code == 400
    assert env.store.notifications == {}


# ------------------------------------------------- real verification, offline


def test_sandbox_without_root_certificates_fails_closed(make_app, sk, tmp_path, caplog):
    with caplog.at_level("ERROR", logger="oris.appstore"):
        env = make_app(appstore_env="sandbox", appstore_certs_dir=str(tmp_path))
    assert "no Apple root certificates" in caplog.text and "DISABLED" in caplog.text
    user = sign_in(env.client)
    resp = verify(env, user, sk.transaction())
    assert resp.status_code == 503 and resp.json()["error"]["code"] == "appstore_unavailable"
    assert notify(env, sk.notification("SUBSCRIBED", sk.transaction())).status_code == 503
    assert env.store.entitlements == {} and env.store.notifications == {}


def test_sandbox_with_a_root_certificate_rejects_locally_signed_data(make_app, sk, tmp_path):
    """With real verification on, a JWS whose chain does not end at the
    installed root is refused (here: our self-signed local key)."""
    other_root = LocalStoreKit()
    (tmp_path / "SomeRoot.cer").write_bytes(base64.b64decode(other_root.x5c[0]))
    (tmp_path / "README.md").write_text("ignored")
    assert len(load_root_certificates(str(tmp_path))) == 1
    env = make_app(appstore_env="sandbox", appstore_certs_dir=str(tmp_path))
    assert isinstance(env.app.state.ctx.appstore, AppleVerifier)
    user = sign_in(env.client)
    resp = verify(env, user, sk.transaction(environment="Sandbox"))
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "invalid_transaction"
    assert notify(env, sk.notification("SUBSCRIBED", sk.transaction())).status_code == 400
    assert env.store.entitlements == {}


def test_production_falls_back_to_the_sandbox_verifier_only_for_wrong_environment():
    from appstoreserverlibrary.signed_data_verifier import VerificationException, VerificationStatus

    class Decoded:
        transactionId = "t1"
        originalTransactionId = "o1"
        productId = MONTHLY
        bundleId = BUNDLE
        purchaseDate = int(T0.timestamp() * 1000)
        expiresDate = int((T0 + timedelta(days=30)).timestamp() * 1000)
        revocationDate = None
        appAccountToken = None
        rawEnvironment = "Sandbox"

    class Fake:
        def __init__(self, status=None):
            self.status, self.calls = status, 0

        def verify_and_decode_signed_transaction(self, signed):
            self.calls += 1
            if self.status is not None:
                raise VerificationException(self.status)
            return Decoded()

    production, sandbox = Fake(VerificationStatus.INVALID_ENVIRONMENT), Fake()
    info = AppleVerifier([production, sandbox]).verify_transaction("jws")
    assert (info.environment, info.original_transaction_id, production.calls, sandbox.calls) == ("Sandbox", "o1", 1, 1)

    bad_chain, never = Fake(VerificationStatus.INVALID_CHAIN), Fake()
    with pytest.raises(AppStoreError):
        AppleVerifier([bad_chain, never]).verify_transaction("jws")
    assert never.calls == 0  # a bad signature is never retried elsewhere

    with pytest.raises(AppStoreUnavailable):
        AppleVerifier([Fake(VerificationStatus.RETRYABLE_VERIFICATION_FAILURE)]).verify_transaction("jws")
    with pytest.raises(AppStoreError):
        AppleVerifier([Fake(VerificationStatus.INVALID_ENVIRONMENT)]).verify_transaction("jws")


def test_build_verifier_picks_by_environment(tmp_path):
    assert isinstance(build_verifier(make_settings(appstore_env="xcode")), XcodeVerifier)
    (tmp_path / "AppleRootCA-G3.cer").write_bytes(base64.b64decode(LocalStoreKit().x5c[0]))
    prod = build_verifier(make_settings(appstore_env="production", appstore_apple_id=6740000000,
                                        appstore_certs_dir=str(tmp_path)))
    assert isinstance(prod, AppleVerifier) and len(prod._verifiers) == 2
    strict = build_verifier(make_settings(appstore_env="production", appstore_apple_id=6740000000,
                                          appstore_certs_dir=str(tmp_path), appstore_allow_sandbox=False))
    assert len(strict._verifiers) == 1


# ----------------------------------------------------- pure mapping functions


def info(**kw: Any) -> TransactionInfo:
    base = dict(transaction_id="t1", original_transaction_id="o1", product_id=MONTHLY, bundle_id=BUNDLE,
                purchase_date=T0, expires_date=T0 + timedelta(days=30), revocation_date=None,
                app_account_token=None, environment="Xcode")
    base.update(kw)
    return TransactionInfo(**base)


def test_update_from_transaction():
    update = update_from_transaction(info(app_account_token="6F9619FF-8B86-D011-B42D-00C04FC964FF"), PLANS)
    assert (update.plan, update.expires_at, update.grace_mode, update.auto_renew, update.cap_expiry) == (
        "monthly", T0 + timedelta(days=30), "keep", None, False)
    assert update.app_account_token == "6f9619ff-8b86-d011-b42d-00c04fc964ff"
    assert update_from_transaction(info(app_account_token="not-a-uuid"), PLANS).app_account_token is None
    trip = update_from_transaction(info(product_id=TRIP, expires_date=None), PLANS)
    assert trip.expires_at == T0 + timedelta(days=31)  # a pass without an expiry lasts its month
    with pytest.raises(AppStoreError):
        update_from_transaction(info(product_id="other"), PLANS)


@pytest.mark.parametrize("kind, subtype, renewal, expect", [
    ("SUBSCRIBED", "INITIAL_BUY", None, dict(auto_renew=True, grace_mode="clear", cap_expiry=False)),
    ("DID_RENEW", None, RenewalInfo(True, None), dict(auto_renew=True, grace_mode="clear")),
    ("EXPIRED", "VOLUNTARY", RenewalInfo(False, None), dict(auto_renew=False, grace_mode="clear", cap_expiry=True)),
    ("DID_FAIL_TO_RENEW", "GRACE_PERIOD", RenewalInfo(True, T0 + timedelta(days=36)),
     dict(grace_mode="set", grace_expires_at=T0 + timedelta(days=36))),
    ("DID_FAIL_TO_RENEW", None, RenewalInfo(True, None), dict(grace_mode="clear", grace_expires_at=None)),
    ("GRACE_PERIOD_EXPIRED", None, None, dict(grace_mode="clear", cap_expiry=True)),
    ("DID_CHANGE_RENEWAL_STATUS", "AUTO_RENEW_DISABLED", None, dict(auto_renew=False, grace_mode="keep")),
    ("DID_CHANGE_RENEWAL_STATUS", "AUTO_RENEW_ENABLED", RenewalInfo(False, None), dict(auto_renew=True)),
])
def test_update_from_notification(kind, subtype, renewal, expect):
    note = NotificationInfo("u1", kind, subtype, info(), renewal)
    update = update_from_notification(note, PLANS, T0 + timedelta(days=1))
    assert update is not None
    for field, value in expect.items():
        assert getattr(update, field) == value, field
    assert update.revoked_at is None


def test_refund_and_revoke_set_a_revocation_time():
    now = T0 + timedelta(days=1)
    with_date = NotificationInfo("u1", "REFUND", None, info(revocation_date=T0 + timedelta(hours=2)), None)
    assert update_from_notification(with_date, PLANS, now).revoked_at == T0 + timedelta(hours=2)
    without = NotificationInfo("u2", "REVOKE", None, info(), None)
    assert update_from_notification(without, PLANS, now).revoked_at == now


def test_notifications_that_change_nothing():
    now = T0
    assert update_from_notification(NotificationInfo("u", "TEST", None, None, None), PLANS, now) is None
    assert update_from_notification(NotificationInfo("u", "PRICE_INCREASE", None, info(), None), PLANS, now) is None
    assert update_from_notification(NotificationInfo("u", "DID_RENEW", None, info(product_id="x"), None), PLANS, now) is None
    assert update_from_notification(NotificationInfo("u", "REFUND", None, None, None), PLANS, now) is None
