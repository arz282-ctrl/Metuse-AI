"""Environment configuration and PostgreSQL URL normalization for Metuse AI."""

from __future__ import annotations

from typing import Any

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from packages.shared.scrubbing import scrub_secrets

DEV_APP_ENVS = frozenset({"development", "dev", "local", "test"})
NON_DEV_APP_ENVS = frozenset({"production", "prod", "staging", "stage"})


def normalize_database_url(url: str) -> str:
    """Normalize postgresql:// or postgres:// DSNs to SQLAlchemy psycopg v3 driver URLs."""
    stripped = url.strip()
    lowered = stripped.lower()
    if lowered.startswith("postgresql+psycopg://"):
        return stripped
    if lowered.startswith("postgresql://"):
        return "postgresql+psycopg://" + stripped[len("postgresql://") :]
    if lowered.startswith("postgres://"):
        return "postgresql+psycopg://" + stripped[len("postgres://") :]
    return stripped


class BaseAppSettings(BaseSettings):
    """Shared application settings loaded from environment / .env without leaking secrets."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "development"
    postgres_host_port: int = 5433
    database_url: SecretStr = SecretStr("postgresql://metuse:change-me@localhost:5433/metuse")
    app_database_url: SecretStr | None = None
    migration_database_url: SecretStr | None = None
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")
    s3_internal_endpoint_url: str | None = None
    s3_public_endpoint_url: str | None = None
    s3_endpoint: str = "http://localhost:9000"
    s3_public_endpoint: str | None = None
    s3_access_key: SecretStr = SecretStr("")
    s3_secret_key: SecretStr = SecretStr("")
    s3_bucket: str = "metuse-dev"
    s3_region: str = "us-east-1"
    s3_presign_ttl_seconds: int = 900
    temporal_address: str = "localhost:7233"
    # "memory" (dev/test only) or "db" (required outside dev/test)
    secret_store_backend: str = "memory"  # noqa: S105
    app_jwt_secret: SecretStr = SecretStr("")
    jwt_expires_seconds: int = 3600
    session_cookie_secure: bool = True
    app_cors_origins: str = "http://localhost:3000,http://localhost:3001"
    meta_auth_mode: str = "mock_dev"
    meta_app_id: str = ""
    meta_app_secret: SecretStr = SecretStr("")
    meta_config_id: str = ""
    meta_redirect_uri: str = "http://localhost:3000/auth/meta/callback"
    meta_allowed_redirect_uris: str = ""
    meta_webhook_verify_token: SecretStr = SecretStr("")

    # Google identity OAuth (sign-in only; never coupled to Meta business assets)
    google_auth_mode: str = "mock_dev"
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    google_redirect_uri: str = "http://localhost:3000/auth/google/callback"
    google_allowed_redirect_uris: str = ""

    # Supabase managed infrastructure (optional; server-only secrets never exposed to browser)
    next_public_supabase_url: str = ""
    next_public_supabase_anon_key: str = ""
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    supabase_secret_key: SecretStr = SecretStr("")
    supabase_jwks_url: str = ""
    supabase_service_role_key: SecretStr = SecretStr("")
    supabase_jwt_secret: SecretStr = SecretStr("")

    # Cloudflare & monitoring (optional in Phase 1)
    cloudflare_account_id: str = ""
    cloudflare_api_token: SecretStr = SecretStr("")
    sentry_dsn: str = ""

    # Meta Muse (Model API) — strictly separate from Meta Graph / Marketing API credentials
    muse_base_url: str = "https://api.meta.ai/v1"
    muse_api_key: SecretStr = SecretStr("")
    muse_mode: str = "mock"
    muse_timeout_seconds: float = 30.0
    muse_max_retries: int = 2
    muse_kill_switch: bool = False

    # Unified Video Generation Gateway (strictly independent of Meta Muse)
    video_gateway_mode: str = "mock"
    video_kill_switch: bool = False
    runway_base_url: str = "https://api.dev.runwayml.com/v1"
    runway_api_version: str = "2024-11-06"
    runway_api_key: SecretStr = SecretStr("")
    runway_webhook_secret: SecretStr = SecretStr("")
    video_poll_base_delay_seconds: float = 2.0
    video_poll_max_delay_seconds: float = 60.0
    video_max_poll_attempts: int = 30

    # Cloud Editing & Isolated Render Runtime (Phase 4)
    render_mode: str = "mock"
    render_kill_switch: bool = False
    render_timeout_seconds: int = 120
    render_max_output_bytes: int = 250 * 1024 * 1024
    render_cost_per_second_usd: float = 0.01
    ucuts_repo_path: str = ""

    # Meta Graph / Instagram Unified Login (Phase 5 — strictly separate from Meta Muse)
    meta_connections_mode: str = "mock"
    meta_graph_api_version: str = "v22.0"
    meta_graph_base_url: str = "https://graph.facebook.com"
    meta_secret_encryption_key: SecretStr = SecretStr("")
    publishing_kill_switch: bool = False
    ads_kill_switch: bool = False
    ads_max_daily_budget_cents: int = 500_000

    # Durable AI Runtime feature flags & lifecycle policy (default-off for safe rollout)
    ai_runtime_durable: bool = False
    ai_runtime_tools: bool = False
    ai_runtime_approvals: bool = True
    ai_event_retention_days: int = 90
    ai_checkpoint_retention_days: int = 30
    ai_artifact_retention_days: int = 365
    ai_max_turn_attempts: int = 3
    ai_stale_turn_heartbeat_seconds: int = 120
    ai_payload_inline_max_bytes: int = 16_384
    ai_persona_id: str = "musel"
    ai_persona_version: str = "musel.v1"
    workflow_vm: str = "quickjs"
    vercel_workflow_base_url: str = ""
    vercel_workflow_token: SecretStr = SecretStr("")
    langfuse_enabled: bool = False
    langfuse_host: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr = SecretStr("")

    def is_dev_env(self) -> bool:
        """Return True only when APP_ENV is an explicit development/local/test value."""
        normalized = self.app_env.strip().lower()
        return normalized in DEV_APP_ENVS and normalized not in NON_DEV_APP_ENVS

    def get_s3_internal_endpoint_url(self) -> str:
        """Return internal S3 endpoint used for server-to-server object storage calls."""
        if self.s3_internal_endpoint_url and self.s3_internal_endpoint_url.strip():
            return self.s3_internal_endpoint_url.strip().rstrip("/")
        return self.s3_endpoint.strip().rstrip("/")

    def get_s3_public_endpoint_url(self) -> str:
        """Return browser-accessible S3 endpoint used strictly for SigV4 presigned URLs."""
        for candidate in (
            self.s3_public_endpoint_url,
            self.s3_public_endpoint,
            self.s3_internal_endpoint_url,
            self.s3_endpoint,
        ):
            if candidate and candidate.strip():
                return candidate.strip().rstrip("/")
        return "http://localhost:9000"

    def get_cors_origins(self) -> list[str]:
        """Return parsed, non-wildcard CORS allowlist origins."""
        return [
            origin.strip().rstrip("/")
            for origin in self.app_cors_origins.split(",")
            if origin.strip() and origin.strip() != "*"
        ]

    def get_meta_allowed_redirect_uris(self) -> frozenset[str]:
        """Return exact redirect URI allowlist for Meta identity OAuth."""
        allowed: set[str] = set()
        if self.meta_redirect_uri.strip():
            allowed.add(self.meta_redirect_uri.strip())
        for item in self.meta_allowed_redirect_uris.split(","):
            cleaned = item.strip()
            if cleaned:
                allowed.add(cleaned)
        return frozenset(allowed)

    def get_google_allowed_redirect_uris(self) -> frozenset[str]:
        """Return exact redirect URI allowlist for Google identity OAuth."""
        allowed: set[str] = set()
        if self.google_redirect_uri.strip():
            allowed.add(self.google_redirect_uri.strip())
        for item in self.google_allowed_redirect_uris.split(","):
            cleaned = item.strip()
            if cleaned:
                allowed.add(cleaned)
        return frozenset(allowed)

    def get_sqlalchemy_database_url(self, *, use_app_role: bool = False) -> str:
        """Return psycopg-normalized SQLAlchemy URL for runtime or owner connections."""
        if use_app_role:
            if (
                self.app_database_url is None
                or not self.app_database_url.get_secret_value().strip()
            ):
                raise ValueError("APP_DATABASE_URL must be configured when use_app_role=True")
            raw = self.app_database_url.get_secret_value()
        elif self.migration_database_url is not None and (
            self.migration_database_url.get_secret_value().strip()
        ):
            raw = self.migration_database_url.get_secret_value()
        else:
            raw = self.database_url.get_secret_value()
        return normalize_database_url(raw)

    def safe_summary(self) -> dict[str, Any]:
        """Return a secret-scrubbed summary suitable for structured startup logs."""
        raw = {
            "app_env": self.app_env,
            "postgres_host_port": self.postgres_host_port,
            "database_url": self.database_url.get_secret_value(),
            "app_database_url": (
                self.app_database_url.get_secret_value() if self.app_database_url else None
            ),
            "redis_url": self.redis_url.get_secret_value(),
            "s3_internal_endpoint_url": self.get_s3_internal_endpoint_url(),
            "s3_public_endpoint_url": self.get_s3_public_endpoint_url(),
            "s3_bucket": self.s3_bucket,
            "temporal_address": self.temporal_address,
            "secret_store_backend": self.secret_store_backend,
            "app_jwt_secret_configured": bool(self.app_jwt_secret.get_secret_value()),
            "session_cookie_secure": True if not self.is_dev_env() else self.session_cookie_secure,
            "meta_app_id": self.meta_app_id,
            "meta_app_secret_configured": bool(self.meta_app_secret.get_secret_value()),
            "google_auth_mode": self.google_auth_mode,
            "google_client_configured": bool(
                self.google_client_id.strip()
                and self.google_client_secret.get_secret_value().strip()
            ),
            "supabase_url_configured": bool(
                (self.supabase_url or self.next_public_supabase_url).strip()
            ),
            "supabase_jwks_url_configured": bool(self.supabase_jwks_url.strip()),
            "supabase_secret_key_configured": bool(
                self.supabase_secret_key.get_secret_value().strip()
            ),
            "supabase_service_role_configured": bool(
                self.supabase_service_role_key.get_secret_value().strip()
            ),
            "supabase_jwt_secret_configured": bool(
                self.supabase_jwt_secret.get_secret_value().strip()
            ),
            "cloudflare_account_configured": bool(self.cloudflare_account_id.strip()),
            "sentry_dsn_configured": bool(self.sentry_dsn.strip()),
            "muse_base_url": self.muse_base_url,
            "muse_mode": self.muse_mode,
            "muse_api_key_configured": bool(self.muse_api_key.get_secret_value().strip()),
            "muse_kill_switch": self.muse_kill_switch,
            "video_gateway_mode": self.video_gateway_mode,
            "video_kill_switch": self.video_kill_switch,
            "runway_api_key_configured": bool(self.runway_api_key.get_secret_value().strip()),
            "runway_webhook_secret_configured": bool(
                self.runway_webhook_secret.get_secret_value().strip()
            ),
            "render_mode": self.render_mode,
            "render_kill_switch": self.render_kill_switch,
            "meta_connections_mode": self.meta_connections_mode,
            "meta_graph_api_version": self.meta_graph_api_version,
            "meta_secret_encryption_key_configured": bool(
                self.meta_secret_encryption_key.get_secret_value().strip()
            ),
            "publishing_kill_switch": self.publishing_kill_switch,
            "ads_kill_switch": self.ads_kill_switch,
            "ads_max_daily_budget_cents": self.ads_max_daily_budget_cents,
            "ai_runtime_durable": self.ai_runtime_durable,
            "ai_runtime_tools": self.ai_runtime_tools,
            "ai_runtime_approvals": self.ai_runtime_approvals,
            "ai_event_retention_days": self.ai_event_retention_days,
            "ai_checkpoint_retention_days": self.ai_checkpoint_retention_days,
            "ai_max_turn_attempts": self.ai_max_turn_attempts,
            "ai_persona_id": self.ai_persona_id,
            "ai_persona_version": self.ai_persona_version,
            "workflow_vm": self.workflow_vm,
            "vercel_workflow_configured": bool(
                self.vercel_workflow_base_url.strip()
                and self.vercel_workflow_token.get_secret_value().strip()
            ),
            "langfuse_enabled": self.langfuse_enabled,
            "langfuse_configured": bool(
                self.langfuse_host.strip()
                and self.langfuse_public_key.strip()
                and self.langfuse_secret_key.get_secret_value().strip()
            ),
        }
        scrubbed = scrub_secrets(raw)
        return scrubbed if isinstance(scrubbed, dict) else {}
