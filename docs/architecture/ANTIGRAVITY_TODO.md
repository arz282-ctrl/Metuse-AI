# Metuse AI Durable Runtime — Master Execution Checklist

Consolidated from the Metuse AI planning documents (`Metuse AI durable data model and storage pipeline.md`, `3Metuse AI implementation and launch plan.md`, `3Antigravity TODO_ Metuse AI durable runtime launch.md`, and `5 Antigravity TODO_ Metuse AI Organization-Grade Open-Source Build.md`).

## Core Must-Do Checklist

### 1. Guardrails, Contracts & Feature Flags
- [x] Add default-off feature flags (`AI_RUNTIME_DURABLE`, `AI_RUNTIME_TOOLS`, `AI_RUNTIME_APPROVALS`) and retention settings in `packages/shared/config.py` and `.env.example`.
- [x] Freeze typed contracts in `packages/ai_runtime/contracts.py` (sessions, turns, messages, events, checkpoints, tool calls, approvals, artifacts, provider attempts, blob refs, trace context, context readings).
- [x] Standardize normalized error classes (`fatal`, `retryable`, `cancelled`, `approval_required`, `provider_disabled`, `schema_invalid`), idempotency keys, and recursive secret redaction.
- [x] Define Metuse-owned boundaries (`DurableRunExecutor`, `ProviderAdapter`, `ToolRegistry`, `ObservabilitySink`) and RBAC permissions (`ai:read`, `ai:write`, `ai:approve`, `ai:*`).

### 2. Durable Data Model & Multi-Tenant RLS (Postgres / Supabase)
- [x] Add SQLAlchemy ORM models + Alembic migration `0013_durable_ai_runtime.py` for all 9 tables (`ai_sessions`, `ai_turns`, `ai_messages`, `ai_checkpoints`, `ai_events`, `ai_tool_calls`, `ai_approvals`, `ai_artifacts`, `ai_provider_attempts`) and workflow correlation columns on `worker_jobs` & `video_generation_jobs`.
- [x] Add Alembic migration `0014_ai_runtime_rls.py` enabling `FORCE ROW LEVEL SECURITY`, revoking excess `PUBLIC`/`anon`/`authenticated` grants, granting least-privilege to `metuse_app`, and adding locked sequence allocation (`allocate_ai_session_sequence`).
- [x] Add positive/negative SQL RLS test suite (`database/tests/ai_runtime_rls.sql`) and schema unit verification (`tests/unit/test_durable_ai_schema.py`).

### 3. Private Object Storage Pipeline (S3-Compatible)
- [x] Enforce tenant-scoped key prefix `workspaces/{workspace_id}/ai/sessions/{session_id}/...` with path-traversal guards in `packages/storage/keys.py`.
- [x] Implement `AiBlobStore` (`packages/ai_runtime/storage.py`) with SHA-256 content-addressed writes, payload offload thresholds, MIME/size validation, cross-tenant-checked signed download URLs, orphan scanner, and session deletion cascade.

### 4. Provider Runtime SPI & Resilient Routing
- [x] Implement `ProviderAdapter` protocol, `MuseProviderAdapter` wrapper, `ProviderCatalog`, `ProviderCircuitBreaker`, and `ProviderRouter` (`packages/ai_runtime/providers.py`).
- [x] Enforce 429/5xx jittered backoff, kill switch, attempt ledger, and strict prohibition on silent provider switching for approved external actions.

### 5. Durable Workflow Execution (Vercel Workflows + Swappable Executor)
- [x] Implement `DurableRunExecutor`, `LocalDurableExecutor`, `VercelWorkflowExecutor`, and stale-turn heartbeat watchdog (`packages/ai_runtime/executor.py`).
- [x] Build TypeScript Vercel Workflows package (`packages/ai_workflows/`) passing blob refs, handling approval hooks, retryable vs fatal errors, and cancellation.

### 6. Event Replay API & Reconnecting Live UI
- [x] Implement transactional append-only `EventStore`, `rebuild_session_projection()`, and SSE frame formatting (`packages/ai_runtime/events.py`).
- [x] Wire FastAPI endpoints (`apps/api/routes/ai_sessions.py`, `ai_events.py`, `ai_approvals.py`) including SSE stream and `?after={sequence}` cursor replay.
- [x] Build reconnecting Live AI Session Console (`apps/web/src/app/(app)/ai/page.tsx`) with `AiEventStreamClient` cursor tracking, gap detection, exponential backoff, tool/approval/artifact cards, context headroom, and keyboard/ARIA accessibility.

### 7. Approval-First Tool Registry & Safe External Actions
- [x] Implement allowlisted `ToolRegistry` (`packages/ai_runtime/tools.py`) with Pydantic/JSON Schema validation, scopes, timeouts, output truncation/scrubbing, idempotency, and hard blocks on shell/unrestricted browser tools.
- [x] Implement `ApprovalService` (`packages/ai_runtime/approvals.py`) with exact `subject_sha256` binding, expiry, reviewer RBAC verification, subject-change invalidation, and remote-state verification before retrying external writes.

### 8. Context Management & Scoped Memory
- [x] Implement `ContextManager` (`packages/ai_runtime/context.py`) with headroom tracking, rolling window, durable summary + compaction checkpoints, isolated memory scopes, prompt-injection detection, and strict exclusion of hidden CoT from user-visible memory.

### 9. Specialist Migration (Dual-Run Parity)
- [x] Implement `packages/ai_runtime/specialists.py` bridging `research`, `writing`, `seo_aeo`, and `media_plan` into durable child turns preserving Pydantic schemas + parent orchestration workflow (`research -> strategy -> creative -> review`) + dual-run parity verification.

### 10. Observability, Evals & Release Gates
- [x] Implement OTel/Langfuse-compatible redacted span emitter & deterministic eval runner (`packages/ai_runtime/observability.py`).
- [x] Verify all 5 Release Gates (Data Safety, Runtime Durability, Product Usefulness, Operations, External Action Safety) with automated unit, API, schema, security, and frontend build evidence.

## Optional / Later-Stage Scale & Enterprise Track
- OpenFGA ReBAC service (when matrix permissions outgrow Postgres/Supabase RLS + workspace/client roles).
- Keycloak enterprise IdP/SSO + SCIM (only if Supabase Auth OIDC/SAML cannot cover enterprise requirements).
- Temporal migration behind `DurableRunExecutor` (when run duration/worker scale outgrows Vercel Workflows).
- LangGraph inside worker activities for complex cyclic subagent graphs.
- Nango OAuth connectors, Guardrails AI layered validators, signed internal MCP catalog, Unleash flag control plane, Arize Phoenix evaluation comparison, and monthly `ai_events` partitioning.

## Verification evidence — 2026-12-07 (Muse Code session)

- `ruff format --check .`: 193 files formatted. `ruff check .`: all checks passed.
- `mypy apps packages database tests` (strict): no issues in 148 source files.
- `pytest tests/unit`: 145 passed, including 39 AI runtime tests
  (`test_ai_runtime_core`, `test_ai_runtime_api`,
  `test_ai_runtime_storage_and_providers`, `test_durable_ai_schema`)
  and 45 Meta/LLM suites (`phase2_workers_and_muse`,
  `phase5_meta_connections`, `phase6_publishing`, `phase7_ads`,
  `phase8_social_auth_and_capi`, `sprint_a_live_meta_and_storage`).
- `alembic heads`: single head `0014_ai_runtime_rls`.
- Web: `tsc --noEmit` clean, `pnpm run build` 19 static routes
  (`/`, `/ai`, `/ads`, `/connections`, `/studio`, `/video`, ...).
- Live-execution wiring verified in code (`apps/api/deps.py` resolves
  `LiveMetaAdsClient` / `LiveMetaPublisherClient` / `LiveMuseAdapter`
  from settings when modes are `live`); no live credentials in repo,
  so mock-mode tests are the executed evidence and live Meta/Muse calls
  remain owner-gated (Meta App Review + `MUSE_API_KEY`).
- Still owner-gated (not code): Phase 11 pilot rollout (Sentry alerts
  content, 20 internal runs, pilot cohort), Meta App Review approvals,
  production env values in Render.
