"""Settings, read from environment variables (and a local `.env` if present)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

from .metering import Limits
from .models import StoreConfig

SONIOX_WS_URL = "wss://stt-rt.soniox.com/transcribe-websocket"
ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
MIN_AUTH_SECRET_LENGTH = 32


class ConfigError(RuntimeError):
    pass


class Settings(BaseSettings):
    # Blank values (as in a freshly copied .env.example) count as "not set".
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    # ---- environment
    env: Literal["dev", "prod"] = "dev"
    log_level: str = "INFO"

    # ---- our own tokens
    auth_secret: str = ""  # HS256 key for access tokens; required in prod
    access_token_ttl_seconds: int = 3600
    refresh_token_ttl_days: int = 60

    # ---- persistence
    store: Literal["memory", "supabase"] = "memory"
    supabase_url: str = ""
    supabase_service_role_key: str = ""

    # ---- speech engine
    engine: Literal["mock", "soniox"] = "mock"
    soniox_api_key: str = ""
    soniox_model: str = "stt-rt-v6"
    soniox_url: str = SONIOX_WS_URL
    # Qwen live translate (Alibaba Cloud Model Studio). An extra engine, never
    # the default: it is offered when both the key and the URL are set. The
    # URL carries the workspace id, e.g.
    # wss://<WorkspaceId>.ap-southeast-1.maas.aliyuncs.com/api-ws/v1/realtime
    qwen_api_key: str = ""
    qwen_model: str = "qwen3.8-livetranslate-flash-realtime"
    qwen_base_url: str = ""

    # ---- language model (refined pass, tap to clarify)
    llm: Literal["none", "mock", "anthropic"] = "none"
    anthropic_api_key: str = ""
    llm_model: str = "claude-haiku-5-5"
    llm_effort: str = "low"  # output_config.effort; blank = the model's default
    anthropic_url: str = ANTHROPIC_MESSAGES_URL
    refine_timeout_seconds: float = 4.0  # a refined turn later than this is dropped
    refine_flush_seconds: float = 1.0  # at stream end, how long an in-flight one may take
    refine_context_turns: int = 8
    clarify_free_total: int = 3
    clarify_per_hour: int = 60
    clarify_timeout_seconds: float = 12.0

    # ---- Public pages (/privacy, /support, /terms)
    legal_name: str = "Oris"
    support_email: Optional[str] = None

    # ---- Apple
    apple_bundle_id: str = "com.xectalabs.oris"
    appstore_env: Literal["xcode", "sandbox", "production"] = "xcode"
    appstore_apple_id: Optional[int] = None
    appstore_certs_dir: str = "certs"
    # App Review and TestFlight buy in the sandbox against the production
    # server, so production also accepts sandbox-signed data unless disabled.
    appstore_allow_sandbox: bool = True
    # One key from the Apple developer portal with DeviceCheck and Sign in with
    # Apple enabled. DeviceCheck is what makes the one-time minutes one per
    # physical device (see app/apple_server.py); Sign in with Apple lets a
    # deleted account also be revoked at Apple. Off until all three are set.
    apple_team_id: str = ""
    apple_key_id: str = ""
    apple_private_key: str = ""  # the .p8 contents; "\\n" for newlines is fine

    # ---- money rules (seconds)
    welcome_seconds: int = 1800
    daily_seconds: int = 300
    plan_seconds: int = 36000
    trip_seconds: int = 10800
    referral_bonus_seconds: int = 1800
    referral_window_days: int = 14
    referral_require_signed_in: bool = False
    # Guests (POST /v1/auth/device) get no free minutes. On in production.
    require_sign_in: bool = False

    # ---- live interpreting
    grace_seconds: int = 20
    debit_tick_seconds: int = 10
    low_balance_warning_seconds: int = 60
    idle_timeout_seconds: int = 0  # 0 = silence never ends a conversation
    max_stream_seconds: int = 17400  # 4 h 50 min: the speech provider caps a stream at 5 h
    start_timeout_seconds: float = 10.0
    drain_timeout_seconds: float = 3.0
    max_audio_frame_bytes: int = 256 * 1024
    audio_queue_frames: int = 64

    # ---- misc
    min_app_version: str = "1.0.0"
    feedback_per_day: int = 5
    rate_auth_per_minute: int = 30
    rate_feedback_per_minute: int = 10
    rate_referral_per_minute: int = 10
    rate_promo_per_minute: int = 6

    # ---- songs (lyrics with a line-for-line translation)
    songs_enabled: bool = True
    lyrics_provider: Literal["lrclib", "none"] = "lrclib"
    rate_songs_per_minute: int = 20
    songs_timeout_seconds: float = 45.0
    songs_per_day: int = 40  # paid plans: new translations per user per 24 h

    # ------------------------------------------------------------------ derived

    @property
    def is_prod(self) -> bool:
        return self.env == "prod"

    @property
    def limits(self) -> Limits:
        return Limits(
            welcome_seconds=self.welcome_seconds,
            daily_seconds=self.daily_seconds,
            plan_seconds=self.plan_seconds,
            trip_seconds=self.trip_seconds,
        )

    @property
    def store_config(self) -> StoreConfig:
        return StoreConfig(
            limits=self.limits,
            referral_bonus_seconds=self.referral_bonus_seconds,
            referral_window_days=self.referral_window_days,
            feedback_per_day=self.feedback_per_day,
            clarify_free_total=self.clarify_free_total,
        )

    @property
    def product_plans(self) -> dict[str, str]:
        """App Store product id -> plan id."""
        prefix = f"{self.apple_bundle_id}.premium."
        return {prefix + "annual": "annual", prefix + "monthly": "monthly", prefix + "trip": "trip"}

    def problems(self) -> list[str]:
        """Everything that makes this configuration unsafe to run."""
        out: list[str] = []
        if self.store == "supabase" and not (self.supabase_url and self.supabase_service_role_key):
            out.append("STORE=supabase needs SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY")
        if self.engine == "soniox" and not self.soniox_api_key:
            out.append("ENGINE=soniox needs SONIOX_API_KEY")
        if self.qwen_api_key and not self.qwen_base_url:
            out.append(
                "QWEN_API_KEY needs QWEN_BASE_URL "
                "(wss://<WorkspaceId>.ap-southeast-1.maas.aliyuncs.com/api-ws/v1/realtime)"
            )
        if self.llm == "anthropic" and not self.anthropic_api_key:
            out.append("LLM=anthropic needs ANTHROPIC_API_KEY")
        apple_key = (self.apple_team_id, self.apple_key_id, self.apple_private_key)
        if any(apple_key) and not all(apple_key):
            out.append("APPLE_TEAM_ID, APPLE_KEY_ID and APPLE_PRIVATE_KEY go together")
        if self.appstore_env == "production" and self.appstore_apple_id is None:
            out.append("APPSTORE_ENV=production needs APPSTORE_APPLE_ID")
        if self.auth_secret and len(self.auth_secret) < MIN_AUTH_SECRET_LENGTH:
            out.append(f"AUTH_SECRET must be at least {MIN_AUTH_SECRET_LENGTH} characters")
        if self.is_prod:
            if not self.auth_secret:
                out.append("ENV=prod needs AUTH_SECRET")
            if self.store != "supabase":
                out.append("ENV=prod needs STORE=supabase (the memory store forgets everything)")
            if self.engine == "mock":
                out.append("ENV=prod must not run ENGINE=mock (it would bill for scripted text)")
            if self.llm == "mock":
                out.append("ENV=prod must not run LLM=mock (it would show made-up text)")
            if self.appstore_env == "xcode":
                out.append(
                    "ENV=prod must not run APPSTORE_ENV=xcode (it accepts unsigned purchases)"
                )
        return out

    def validate_runtime(self) -> None:
        problems = self.problems()
        if problems:
            raise ConfigError("invalid configuration: " + "; ".join(problems))
