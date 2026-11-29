# Sprint A Report — Live Meta Publisher, S3 Guard, Global Webhooks

**Branch:** main (direct)
**Migration:** `0011_phase8b_persistent_secret_vault` -> `0012_sprint_a_global_meta_webhook_routing`
**Monthly Cloud Spend:** `$0/month` (unchanged; all new paths are mock-first)

Sprint A closes the last live-mode gaps left by Phase 8/8b: programmatic
publishing, persistent-media boot requirements, app-level webhooks, token
longevity, and ads spend/creative correctness. All live paths stay behind
`META_CONNECTIONS_MODE=live` with mock defaults.

---

## 1. LiveMetaPublisherClient (`packages/meta_integrations/publishing.py`)

- New `LiveMetaPublisherClient` implementing the `MetaPublisherClient` protocol:
  `check_publishing_limit`, `create_container` (REELS/image/CAROUSEL with
  children-then-parent creation), `publish_container`, `get_container_status`,
  `find_published_media_for_container`, `fetch_insights`, permalink fetch.
- REELS containers are marked `is_ai_generated=true`.
- Ambiguous-timeout recovery: `publish_container` raises
  `AmbiguousPublishTimeoutError` on transport timeout; `find_published_media_for_container`
  recovers the remotely-published media afterwards (no duplicates on retry).
- New `create_meta_publisher_client()` factory selects mock (default) vs live
  from `meta_connections_mode`; `deps.py` no longer hardcodes
  `MockMetaPublisherClient`.

## 2. Persistent S3 boot guard (`apps/api/deps.py`)

- Non-dev boot with `META_CONNECTIONS_MODE=live` and no `S3_ACCESS_KEY` /
  `S3_SECRET_KEY` now raises `RuntimeError` (Meta Graph requires publicly
  reachable signed media URLs). Mock modes outside dev/test emit a loud
  `WARNING` and keep serving on the in-memory backend.
- Guard order is deliberate: **S3 check fires before the secret-vault check**,
  so a live deploy missing both reports storage first.
- Resolved storage is now injected into the publishing and ads services.

## 3. Global (app-level) Meta webhooks

- New `global_webhook_router` (`apps/api/routes/meta.py`, mounted in `main.py`):
  `GET /api/v1/webhooks/meta` (hub challenge) and `POST /api/v1/webhooks/meta`
  returning `GlobalMetaWebhookReceipt` (`contracts.py`).
- `MetaConnectionService.ingest_global_webhook()` verifies the
  `X-Hub-Signature-256` HMAC, extracts asset ids from Meta's nested
  `entry[]/changes[]` envelope (flat payloads also handled), routes to owning
  workspaces, and fails closed (403) on bad verify token or signature.
- Migration `0012`: index on `meta_connected_assets.external_asset_id` plus a
  `SECURITY DEFINER` `lookup_meta_asset_workspaces(text[])` helper (RLS-safe,
  `EXECUTE` granted to `metuse_app` only) for asset-to-workspace routing.

## 4. Token longevity + business resolution (`client.py`)

- `LiveMetaGraphClient` exchanges short-lived user tokens (< 7 days) via
  `fb_exchange_token` for 60-day long-lived tokens at connect time.
- Resolves the owning Meta Business portfolio id (`/me/businesses`) for agency
  connections / `business_management` grants; stored as `meta_business_id`.

## 5. LiveMetaAdsClient fixes (`ads.py`)

- **100x spend bug fix:** insight `spend` strings (`"12.50"` dollars) convert to
  cents (`1250`) instead of truncating to `12`. Applies to campaign, ad-set,
  and ad levels.
- Full PAUSED-first creative chain: `adimages` upload -> `adcreatives`
  (`object_story_spec` with `image_hash`) -> `ads` (PAUSED, bound to ad set).

## 6. Deploy + docs

- `render.yaml`: new `sync: false` slots for `META_ALLOWED_REDIRECT_URIS`,
  `META_WEBHOOK_VERIFY_TOKEN`, and `S3_ENDPOINT` / `S3_PUBLIC_ENDPOINT` /
  `S3_ACCESS_KEY` / `S3_SECRET_KEY` / `S3_BUCKET` / `S3_REGION`.
- `docs/operations/production-launch.md`: Webhooks Callback URL step and the
  S3 + verify-token env rows.

## 7. Tests

- 10 new unit tests in `tests/unit/test_sprint_a_live_meta_and_storage.py`
  (mock transports only, zero network/DB): publisher limit/publish/insights,
  carousel, timeout recovery, S3 fail-fast + warn, render.yaml slots,
  token exchange + business id, webhook challenge/signature, ads spend + chain.
- 2 pre-existing tests updated for intended Sprint A behavior (see Verification):
  migration-head chain and S3-guard-aware vault test.

## 8. Verification

- `ruff check` / `ruff format --check`: clean (168 files).
- `mypy apps packages database tests` (strict, 126 files): 0 issues. One
  `union-attr` in the new `check_publishing_limit` was fixed by binding the
  config lookup to a name before `isinstance` narrowing; a stale `.mypy_cache`
  SQLite metastore was cleared to resolve an environmental crash.
- Unit: `106 passed`, including the 10 new Sprint A tests and the 2 updated
  tests (migration-head chain now pinned to `0012_*`; memory-vault test injects
  `InMemoryStorageBackend` so the earlier S3 guard does not mask it).
- Integration suite not run locally (requires live PostgreSQL 16); runs in CI.
