"""Shared domain enums for Metuse AI."""

from enum import StrEnum


class WorkspaceType(StrEnum):
    """Supported workspace tenancy modes."""

    AGENCY = "agency"
    CREATOR = "creator"


class RoleName(StrEnum):
    """Canonical workspace and client RBAC role names."""

    AGENCY_OWNER = "agency_owner"
    AGENCY_ADMIN = "agency_admin"
    AGENCY_MEMBER = "agency_member"
    CREATOR_OWNER = "creator_owner"
    CLIENT_REVIEWER = "client_reviewer"
    CLIENT_VIEWER = "client_viewer"


class MemberStatus(StrEnum):
    """Workspace membership lifecycle states."""

    ACTIVE = "active"
    INVITED = "invited"
    SUSPENDED = "suspended"
    REMOVED = "removed"


class ClientStatus(StrEnum):
    """Client account status within an agency or creator workspace."""

    ACTIVE = "active"
    PAUSED = "paused"
    ARCHIVED = "archived"


class IdentityProvider(StrEnum):
    """External or local user identity provider."""

    EMAIL = "email"
    META = "meta"
    SUPABASE = "supabase"


class WorkerTaskType(StrEnum):
    """Supported Phase 2 specialist worker task types."""

    RESEARCH = "research"
    WRITING = "writing"
    SEO_AEO = "seo_aeo"
    MEDIA_PLAN = "media_plan"


class WorkerJobStatus(StrEnum):
    """Lifecycle states for specialist AI worker jobs."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"


class MuseCapability(StrEnum):
    """Capabilities actually exposed by the Meta Model API / Muse layer (no video generation)."""

    REASONING_TOOL_USE = "reasoning_tool_use"
    REASONING_STRUCTURED_OUTPUT = "reasoning_structured_output"
    IMAGE_GENERATION = "image_generation"
    IMAGE_EDIT = "image_edit"
    AUDIO_TRANSCRIPTION = "audio_transcription"
    SEGMENTATION = "segmentation"


class BrandAssetType(StrEnum):
    """Categorized brand asset types stored in private object storage."""

    LOGO = "logo"
    PALETTE = "palette"
    FONT = "font"
    GUIDELINE = "guideline"
    PRODUCT_REFERENCE = "product_reference"
    OTHER = "other"


class VideoGenerationMode(StrEnum):
    """Supported unified video generation gateway modes."""

    TEXT_TO_VIDEO = "text_to_video"
    IMAGE_TO_VIDEO = "image_to_video"


class VideoJobStatus(StrEnum):
    """Provider-independent video generation job state machine states."""

    QUEUED = "queued"
    VALIDATING = "validating"
    SUBMITTED = "submitted"
    PROCESSING = "processing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class VideoFailureCategory(StrEnum):
    """Normalized provider-independent video generation failure categories."""

    VALIDATION = "validation"
    CAPABILITY = "capability"
    RATE_LIMITED = "rate_limited"
    PROVIDER_ERROR = "provider_error"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    BUDGET = "budget"


class AssetKind(StrEnum):
    """Canonical media asset kinds stored in private tenant object storage."""

    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    DOCUMENT = "document"


class AssetSourceType(StrEnum):
    """Provenance of a tenant-owned asset record."""

    UPLOAD = "upload"
    VIDEO_GENERATION = "video_generation"
    BRAND = "brand"
    RENDER = "render"


class RenderKind(StrEnum):
    """Cloud editing render output classification."""

    PREVIEW = "preview"
    FINAL = "final"


class RenderJobStatus(StrEnum):
    """Lifecycle states for isolated cloud editing render jobs."""

    QUEUED = "queued"
    VALIDATING = "validating"
    RENDERING = "rendering"
    QA_CHECKING = "qa_checking"
    SUCCEEDED = "succeeded"
    QA_FAILED = "qa_failed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ApprovalType(StrEnum):
    """Mandatory human-approval gate types (Section 9)."""

    STRATEGY = "strategy"
    CREATIVE = "creative"
    PUBLISHING = "publishing"
    CAMPAIGN_EXECUTION = "campaign_execution"
    BUDGET_CHANGE = "budget_change"


class ApprovalStatus(StrEnum):
    """Version-bound approval lifecycle states."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVISION_REQUESTED = "revision_requested"
    INVALIDATED = "invalidated"


class MetaConnectionType(StrEnum):
    """Supported Meta Unified Login onboarding connection types (Section 8.2)."""

    AGENCY_BUSINESS = "agency_business"
    CREATOR_PROFESSIONAL = "creator_professional"
    PAGE_ONLY = "page_only"
    ADS_ONLY = "ads_only"


class MetaConnectionStatus(StrEnum):
    """Lifecycle states for a Meta account connection."""

    ACTIVE = "active"
    RECONNECT_REQUIRED = "reconnect_required"
    REVOKED = "revoked"
    DISCONNECTED = "disconnected"


class MetaAssetType(StrEnum):
    """Discovered external Meta asset types."""

    INSTAGRAM_PROFESSIONAL = "instagram_professional"
    FACEBOOK_PAGE = "facebook_page"
    AD_ACCOUNT = "ad_account"


class InstagramAccountType(StrEnum):
    """Instagram account tier returned during eligibility inspection."""

    BUSINESS = "business"
    CREATOR = "creator"
    PERSONAL = "personal"


class ContentItemStatus(StrEnum):
    """Lifecycle states for a scheduled or published social content item."""

    DRAFT = "draft"
    SCHEDULED = "scheduled"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PublishMediaType(StrEnum):
    """Supported Instagram Professional publishing media types (Section 8.5)."""

    REELS = "reels"
    IMAGE = "image"
    VIDEO = "video"
    CAROUSEL = "carousel"
    STORY = "story"


class PublishingJobStatus(StrEnum):
    """Provider-independent publishing job state machine (Section 8.5)."""

    QUEUED = "queued"
    VALIDATING = "validating"
    CONTAINER_CREATING = "container_creating"
    CONTAINER_READY = "container_ready"
    PUBLISHING = "publishing"
    VERIFYING_REMOTE = "verifying_remote"
    PUBLISHED = "published"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AdDraftStatus(StrEnum):
    """Lifecycle states for approval-gated Meta ad campaign drafts (Section 8.6)."""

    DRAFT = "draft"
    VALIDATED = "validated"
    PENDING_APPROVAL = "pending_approval"
    EXECUTED = "executed"
    FAILED = "failed"


class AdObjective(StrEnum):
    """Supported Meta Marketing API campaign objectives."""

    OUTCOME_AWARENESS = "OUTCOME_AWARENESS"
    OUTCOME_TRAFFIC = "OUTCOME_TRAFFIC"
    OUTCOME_ENGAGEMENT = "OUTCOME_ENGAGEMENT"
    OUTCOME_LEADS = "OUTCOME_LEADS"
    OUTCOME_SALES = "OUTCOME_SALES"


class AuditAction(StrEnum):
    """Canonical append-only audit log action identifiers."""

    AUTH_REGISTER = "auth.register"
    AUTH_LOGIN = "auth.login"
    AUTH_LOGIN_FAILED = "auth.login_failed"
    AUTH_LOGOUT = "auth.logout"
    AUTH_META_LOGIN_START = "auth.meta_login_start"
    AUTH_META_LOGIN_CALLBACK = "auth.meta_login_callback"
    AUTH_GOOGLE_LOGIN_START = "auth.google_login_start"
    AUTH_GOOGLE_LOGIN_CALLBACK = "auth.google_login_callback"
    AUTH_ACCOUNT_DELETED = "auth.account_deleted"
    WORKSPACE_CREATED = "workspace.created"
    WORKSPACE_UPDATED = "workspace.updated"
    WORKSPACE_MEMBER_ADDED = "workspace.member_added"
    WORKSPACE_MEMBER_UPDATED = "workspace.member_updated"
    WORKSPACE_MEMBER_REMOVED = "workspace.member_removed"
    CLIENT_CREATED = "client.created"
    CLIENT_UPDATED = "client.updated"
    BRAND_PROFILE_UPSERTED = "brand_profile.upserted"
    BRAND_ASSET_CREATED = "brand_asset.created"
    BRAND_ASSET_ACCESSED = "brand_asset.accessed"
    WORKER_JOB_CREATED = "worker_job.created"
    WORKER_JOB_COMPLETED = "worker_job.completed"
    WORKER_JOB_FAILED = "worker_job.failed"
    WORKSPACE_BUDGET_UPDATED = "workspace_budget.updated"
    PROJECT_CREATED = "project.created"
    ASSET_CREATED = "asset.created"
    ASSET_UPLOAD_URL_CREATED = "asset.upload_url_created"
    ASSET_UPLOAD_COMPLETED = "asset.upload_completed"
    VIDEO_JOB_CREATED = "video_job.created"
    VIDEO_JOB_COMPLETED = "video_job.completed"
    VIDEO_JOB_FAILED = "video_job.failed"
    VIDEO_JOB_CANCELLED = "video_job.cancelled"
    EDITING_PLAN_CREATED = "editing_plan.created"
    RENDER_JOB_CREATED = "render_job.created"
    RENDER_JOB_COMPLETED = "render_job.completed"
    RENDER_JOB_FAILED = "render_job.failed"
    APPROVAL_CREATED = "approval.created"
    APPROVAL_APPROVED = "approval.approved"
    APPROVAL_REJECTED = "approval.rejected"
    APPROVAL_REVISION_REQUESTED = "approval.revision_requested"
    APPROVAL_INVALIDATED = "approval.invalidated"
    META_LOGIN_STARTED = "meta.login_started"
    META_CONNECTION_CREATED = "meta.connection_created"
    META_CONNECTION_RECONNECTED = "meta.connection_reconnected"
    META_CONNECTION_DISCONNECTED = "meta.connection_disconnected"
    META_CONNECTION_REVOKED = "meta.connection_revoked"
    META_PERSONAL_ACCOUNT_BLOCKED = "meta.personal_account_blocked"
    META_WEBHOOK_RECEIVED = "meta.webhook_received"
    META_ASSETS_UPDATED = "meta.assets_updated"
    CONTENT_ITEM_CREATED = "content_item.created"
    CONTENT_ITEM_SCHEDULED = "content_item.scheduled"
    PUBLISHING_JOB_CREATED = "publishing_job.created"
    PUBLISHING_JOB_PUBLISHED = "publishing_job.published"
    PUBLISHING_JOB_FAILED = "publishing_job.failed"
    INSIGHTS_SYNCED = "insights.synced"
    AD_ACCOUNTS_SYNCED = "ads.accounts_synced"
    AD_INSIGHTS_SYNCED = "ads.insights_synced"
    AD_DRAFT_CREATED = "ads.draft_created"
    AD_DRAFT_UPDATED = "ads.draft_updated"
    AD_DRAFT_VALIDATED = "ads.draft_validated"
    AD_DRAFT_APPROVAL_REQUESTED = "ads.draft_approval_requested"
    AD_CAMPAIGN_EXECUTED = "ads.campaign_executed"
    AD_BUDGET_APPROVAL_REQUESTED = "ads.budget_approval_requested"
    AD_BUDGET_CHANGED = "ads.budget_changed"
    AD_MUTATION_FAILED = "ads.mutation_failed"
    AD_PIXEL_UPDATED = "ads.pixel_updated"
    AD_CAPI_EVENT_SENT = "ads.capi_event_sent"
    # Durable AI Runtime audit actions
    AI_SESSION_CREATED = "ai.session_created"
    AI_SESSION_ARCHIVED = "ai.session_archived"
    AI_SESSION_DELETED = "ai.session_deleted"
    AI_TURN_QUEUED = "ai.turn_queued"
    AI_TURN_INTERRUPTED = "ai.turn_interrupted"
    AI_TURN_RESUMED = "ai.turn_resumed"
    AI_TURN_COMPLETED = "ai.turn_completed"
    AI_TURN_FAILED = "ai.turn_failed"
    AI_TOOL_REQUESTED = "ai.tool_requested"
    AI_TOOL_EXECUTED = "ai.tool_executed"
    AI_TOOL_DENIED = "ai.tool_denied"
    AI_TOOL_CANCELLED = "ai.tool_cancelled"
    AI_APPROVAL_REQUESTED = "ai.approval_requested"
    AI_APPROVAL_RESOLVED = "ai.approval_resolved"
    AI_CONTEXT_COMPACTED = "ai.context_compacted"
    AI_BLOB_ACCESSED = "ai.blob_accessed"
    AI_OPERATOR_ACTION = "ai.operator_action"


class AiSessionStatus(StrEnum):
    """Durable AI session lifecycle states."""

    ACTIVE = "active"
    WAITING_APPROVAL = "waiting_approval"
    INTERRUPTED = "interrupted"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    ARCHIVED = "archived"


class AiTurnStatus(StrEnum):
    """Durable AI turn execution states."""

    QUEUED = "queued"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    INTERRUPTED = "interrupted"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AiRuntimeKind(StrEnum):
    """Supported AI runtime execution kinds."""

    MUSE = "muse"
    OPENAI_COMPATIBLE = "openai_compatible"
    LOCAL = "local"
    OTHER = "other"


class AiMessageRole(StrEnum):
    """Normalized durable AI conversation message roles."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"
    APPROVAL = "approval"
    ARTIFACT = "artifact"


class AiVisibility(StrEnum):
    """Strict separation between user-visible, operator, and internal/system records."""

    USER = "user"
    OPERATOR = "operator"
    INTERNAL = "internal"
    SYSTEM = "system"


class AiRedactionStatus(StrEnum):
    """Redaction verification state for persisted messages and payloads."""

    CLEAN = "clean"
    REDACTED = "redacted"
    PENDING = "pending"


class AiCheckpointType(StrEnum):
    """Deterministic workflow boundary types for resumable checkpoints."""

    TURN_START = "turn_start"
    TOOL_BOUNDARY = "tool_boundary"
    APPROVAL_WAIT = "approval_wait"
    COMPACTION = "compaction"
    TURN_COMPLETE = "turn_complete"
    MANUAL = "manual"


class AiEventType(StrEnum):
    """Append-only durable AI product event types."""

    SESSION_CREATED = "session_created"
    TURN_QUEUED = "turn_queued"
    TURN_STARTED = "turn_started"
    TEXT_DELTA = "text_delta"
    STATUS_UPDATE = "status_update"
    TOOL_REQUESTED = "tool_requested"
    TOOL_STARTED = "tool_started"
    TOOL_PROGRESS = "tool_progress"
    TOOL_COMPLETED = "tool_completed"
    APPROVAL_REQUESTED = "approval_requested"
    APPROVAL_RESOLVED = "approval_resolved"
    ARTIFACT_EMITTED = "artifact_emitted"
    CHECKPOINT_CREATED = "checkpoint_created"
    CONTEXT_COMPACTED = "context_compacted"
    USAGE_RECORDED = "usage_recorded"
    TURN_INTERRUPTED = "turn_interrupted"
    TURN_COMPLETED = "turn_completed"
    TURN_FAILED = "turn_failed"
    SESSION_ARCHIVED = "session_archived"
    SESSION_DELETED = "session_deleted"


class AiEventSource(StrEnum):
    """Origin subsystem emitting an append-only durable AI event."""

    API = "api"
    WORKFLOW = "workflow"
    PROVIDER = "provider"
    TOOL = "tool"
    APPROVAL = "approval"
    WEBHOOK = "webhook"


class AiToolCallStatus(StrEnum):
    """Authorization and execution lifecycle for an AI tool call."""

    REQUESTED = "requested"
    APPROVED = "approved"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    DENIED = "denied"
    CANCELLED = "cancelled"


class AiToolScope(StrEnum):
    """Allowlisted capability scopes for durable AI tools."""

    WORKSPACE_READ = "workspace.read"
    BRAND_READ = "brand.read"
    ASSET_READ = "asset.read"
    CONTENT_WRITE = "content.write"
    VIDEO_GENERATE = "video.generate"
    PUBLISH_PREPARE = "publish.prepare"
    PUBLISH_EXECUTE = "publish.execute"
    ADS_READ = "ads.read"
    ADS_EXECUTE = "ads.execute"


class AiApprovalType(StrEnum):
    """High-impact runtime action categories requiring exact-hash human approval."""

    PUBLISH = "publish"
    MESSAGE = "message"
    SPEND = "spend"
    ACCOUNT_CHANGE = "account_change"
    EXTERNAL_WRITE = "external_write"
    SENSITIVE_DATA = "sensitive_data"


class AiApprovalStatus(StrEnum):
    """Lifecycle states for version-bound runtime approvals."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    SUPERSEDED = "superseded"


class AiArtifactStatus(StrEnum):
    """Lifecycle states for typed workflow artifacts."""

    DRAFT = "draft"
    VALIDATED = "validated"
    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"
    SUPERSEDED = "superseded"
    FAILED = "failed"


class AiProviderAttemptStatus(StrEnum):
    """Execution states for individual provider call attempts."""

    STARTED = "started"
    SUCCEEDED = "succeeded"
    RETRYABLE_FAILURE = "retryable_failure"
    FATAL_FAILURE = "fatal_failure"
    CANCELLED = "cancelled"


class AiRetentionClass(StrEnum):
    """Private object storage lifecycle retention tiers."""

    TRANSIENT_PAYLOAD = "transient_payload"
    EVENT_PAYLOAD = "event_payload"
    CHECKPOINT = "checkpoint"
    ATTACHMENT = "attachment"
    ARTIFACT = "artifact"
    AUDIT_REQUIRED = "audit_required"


class AiMemoryScope(StrEnum):
    """Isolated memory scopes preventing cross-tenant or cross-brand leakage."""

    EPHEMERAL = "ephemeral"
    SESSION = "session"
    PROJECT = "project"
    CLIENT = "client"
    BRAND = "brand"
    WORKSPACE = "workspace"


class AiErrorClass(StrEnum):
    """Normalized durable runtime error classification for retry/workflow decisions."""

    FATAL = "fatal"
    RETRYABLE = "retryable"
    CANCELLED = "cancelled"
    APPROVAL_REQUIRED = "approval_required"
    PROVIDER_DISABLED = "provider_disabled"
    SCHEMA_INVALID = "schema_invalid"


class ErrorCode(StrEnum):
    """Canonical UPPER_SNAKE_CASE API and domain error codes."""

    BAD_REQUEST = "BAD_REQUEST"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    UNAUTHORIZED = "UNAUTHORIZED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    WORKSPACE_CONTEXT_REQUIRED = "WORKSPACE_CONTEXT_REQUIRED"
    WORKSPACE_ACCESS_DENIED = "WORKSPACE_ACCESS_DENIED"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    EMAIL_ALREADY_EXISTS = "EMAIL_ALREADY_EXISTS"
    WORKSPACE_MEMBER_LIMIT_EXCEEDED = "WORKSPACE_MEMBER_LIMIT_EXCEEDED"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    CAPABILITY_NOT_SUPPORTED = "CAPABILITY_NOT_SUPPORTED"
    PROVIDER_DISABLED = "PROVIDER_DISABLED"
    NO_ELIGIBLE_PROVIDER = "NO_ELIGIBLE_PROVIDER"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    WEBHOOK_SIGNATURE_INVALID = "WEBHOOK_SIGNATURE_INVALID"
    MEDIA_QA_FAILED = "MEDIA_QA_FAILED"
    APPROVAL_INVALIDATED = "APPROVAL_INVALIDATED"
    UNSUPPORTED_TIMELINE_OPERATION = "UNSUPPORTED_TIMELINE_OPERATION"
    META_PERSONAL_ACCOUNT_INELIGIBLE = "META_PERSONAL_ACCOUNT_INELIGIBLE"
    META_PERMISSION_MISSING = "META_PERMISSION_MISSING"
    META_RECONNECT_REQUIRED = "META_RECONNECT_REQUIRED"
    META_OAUTH_STATE_INVALID = "META_OAUTH_STATE_INVALID"
    META_REDIRECT_URI_NOT_ALLOWED = "META_REDIRECT_URI_NOT_ALLOWED"
    CONTENT_APPROVAL_REQUIRED = "CONTENT_APPROVAL_REQUIRED"
    PUBLISHING_LIMIT_EXCEEDED = "PUBLISHING_LIMIT_EXCEEDED"
    CONTAINER_EXPIRED = "CONTAINER_EXPIRED"
    ADS_APPROVAL_REQUIRED = "ADS_APPROVAL_REQUIRED"
    ADS_APPROVAL_STALE = "ADS_APPROVAL_STALE"
    ADS_DRAFT_VALIDATION_FAILED = "ADS_DRAFT_VALIDATION_FAILED"
    ADS_KILL_SWITCH_ACTIVE = "ADS_KILL_SWITCH_ACTIVE"
    ADS_BUDGET_CONFIRMATION_REQUIRED = "ADS_BUDGET_CONFIRMATION_REQUIRED"
    ADS_SPEND_CAP_EXCEEDED = "ADS_SPEND_CAP_EXCEEDED"
    INVALID_TASK_TYPE = "INVALID_TASK_TYPE"
    SCHEMA_VALIDATION_FAILED = "SCHEMA_VALIDATION_FAILED"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    EXTERNAL_SERVICE_ERROR = "EXTERNAL_SERVICE_ERROR"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    AI_RUNTIME_DISABLED = "AI_RUNTIME_DISABLED"
    AI_APPROVAL_REQUIRED = "AI_APPROVAL_REQUIRED"
    AI_APPROVAL_EXPIRED = "AI_APPROVAL_EXPIRED"
    AI_APPROVAL_SUBJECT_MISMATCH = "AI_APPROVAL_SUBJECT_MISMATCH"
    AI_TOOL_NOT_ALLOWED = "AI_TOOL_NOT_ALLOWED"
    AI_TOOL_SCOPE_DENIED = "AI_TOOL_SCOPE_DENIED"
    AI_TURN_CANCELLED = "AI_TURN_CANCELLED"
    AI_RETRYABLE_ERROR = "AI_RETRYABLE_ERROR"
    AI_PAYLOAD_TOO_LARGE = "AI_PAYLOAD_TOO_LARGE"
    AI_PROMPT_INJECTION_BLOCKED = "AI_PROMPT_INJECTION_BLOCKED"
