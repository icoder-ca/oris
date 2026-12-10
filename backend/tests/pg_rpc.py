"""Test-only transport: call the oris_* SQL functions on a local Postgres
directly, exactly as PostgREST would (named arguments, JSON result).

Used by the store contract tests when ORIS_TEST_PG_DSN is set, so the SQL in
migrations/*.sql is exercised by the same tests as MemoryStore.
"""

from __future__ import annotations

from typing import Any

from app.store.base import StoreError

JSON_PARAMS = frozenset({"p_tx", "p_notification", "p_session", "p_context"})
TABLES = (
    "promo_redemptions",
    "promo_codes",
    "apple_tokens",
    "deletion_reasons",
    "blocked_subjects",
    "install_access",
    "clarify_uses",
    "feedback",
    "referral_claims",
    "sessions",
    "appstore_notifications",
    "entitlements",
    "usage_ledger",
    "refresh_tokens",
    "installs",
    "users",
)


class PgRpc:
    def __init__(self, dsn: str) -> None:
        import psycopg

        self._psycopg = psycopg
        self.conn = psycopg.connect(dsn, autocommit=True)

    def reset(self) -> None:
        self.conn.execute("truncate " + ", ".join(TABLES) + " restart identity cascade")

    def query(self, sql: str, params: Any = None) -> list[tuple]:
        return self.conn.execute(sql, params).fetchall()

    async def __call__(self, name: str, params: dict[str, Any]) -> Any:
        from psycopg.types.json import Jsonb

        assert name.startswith("oris_") and name.replace("_", "").isalnum()
        args = ", ".join(f"{key} => %({key})s" for key in params)
        values = {
            key: Jsonb(value) if key in JSON_PARAMS and value is not None else value
            for key, value in params.items()
        }
        try:
            row = self.conn.execute(f"select public.{name}({args})", values).fetchone()
        except self._psycopg.Error as exc:
            message = exc.diag.message_primary if exc.diag else str(exc)
            raise StoreError(f"{name}: {message}") from exc
        return row[0] if row else None

    async def aclose(self) -> None:
        self.conn.close()
