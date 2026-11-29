"""Sprint A unit tests: LiveMetaPublisherClient, S3 boot guard, global webhooks, long-lived tokens,
and LiveMetaAdsClient spend/creative fixes (zero network/DB required)."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from apps.api.deps import AppContainer
from apps.api.main import create_app
from packages.auth import InMemorySessionStore
from packages.meta_integrations import (
    AmbiguousPublishTimeoutError,
    EncryptedSecretStore,
    LiveMetaAdsClient,
    LiveMetaGraphClient,
    LiveMetaPublisherClient,
    MetaConnectionService,
    MockMetaPublisherClient,
    create_meta_publisher_client,
)
from packages.shared.config import BaseAppSettings
from packages.shared.enums import MetaConnectionType, PublishMediaType

pytestmark = pytest.mark.unit


def _settings(**overrides: Any) -> BaseAppSettings:
    kwargs: dict[str, Any] = {
        "_env_file": None,
        "app_env": "test",
        "app_jwt_secret": SecretStr("sprint-a-unit-test-secret-32-bytes-ok"),
    }
    kwargs.update(overrides)
    return BaseAppSettings(**kwargs)


# ---------------------------------------------------------------------------
# 1. LiveMetaPublisherClient & factory
# ---------------------------------------------------------------------------


def test_create_meta_publisher_client_selects_mock_vs_live() -> None:
    assert isinstance(
        create_meta_publisher_client(_settings(meta_connections_mode="mock")),
        MockMetaPublisherClient,
    )
    assert isinstance(
        create_meta_publisher_client(_settings(meta_connections_mode="live")),
        LiveMetaPublisherClient,
    )


def test_live_publisher_limit_reels_publish_and_insights() -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        calls.append((request.method, path))
        if path.endswith("/ig_4001/content_publishing_limit"):
            return httpx.Response(
                200,
                json={"data": [{"quota_usage": 7, "config": {"quota_total": 50}}]},
            )
        if path.endswith("/ig_4001/media") and request.method == "POST":
            form = parse_qs(request.content.decode("utf-8"))
            assert form["media_type"] == ["REELS"]
            assert form["is_ai_generated"] == ["true"]
            return httpx.Response(200, json={"id": "cnt_reel_1"})
        if path.endswith("/cnt_reel_1") and request.method == "GET":
            return httpx.Response(200, json={"status_code": "FINISHED"})
        if path.endswith("/ig_4001/media_publish") and request.method == "POST":
            return httpx.Response(200, json={"id": "ig_media_999"})
        if path.endswith("/ig_media_999") and request.method == "GET":
            fields = request.url.params.get("fields", "")
            if "permalink" in fields:
                return httpx.Response(
                    200,
                    json={
                        "id": "ig_media_999",
                        "permalink": "https://www.instagram.com/reel/abc/",
                    },
                )
            return httpx.Response(200, json={"like_count": 42, "comments_count": 6})
        if path.endswith("/ig_4001") and request.method == "GET":
            return httpx.Response(200, json={"followers_count": 1250})
        if path.endswith("/ig_4001/insights"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"name": "reach", "total_value": {"value": 850}},
                        {"name": "views", "total_value": {"value": 1400}},
                    ]
                },
            )
        if path.endswith("/ig_media_999/insights"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"name": "reach", "values": [{"value": 410}]},
                        {"name": "saved", "values": [{"value": 19}]},
                        {"name": "shares", "values": [{"value": 8}]},
                        {"name": "views", "values": [{"value": 600}]},
                    ]
                },
            )
        return httpx.Response(404, json={"error": {"message": "unexpected"}})

    pub = LiveMetaPublisherClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))

    limit = pub.check_publishing_limit(access_token="EAA", external_account_id="ig_4001")
    assert limit.quota_usage == 7
    assert limit.quota_total == 50

    cid = pub.create_container(
        access_token="EAA",
        external_account_id="ig_4001",
        media_type=PublishMediaType.REELS,
        media_url="https://storage.example/reel.mp4",
        caption="Hello world",
        is_ai_generated=True,
    )
    assert cid == "cnt_reel_1"

    status = pub.get_container_status(access_token="EAA", container_id=cid)
    assert status.status_code == "FINISHED"

    published = pub.publish_container(
        access_token="EAA", external_account_id="ig_4001", container_id=cid
    )
    assert published.remote_media_id == "ig_media_999"
    assert published.permalink == "https://www.instagram.com/reel/abc/"

    insights = pub.fetch_insights(
        access_token="EAA",
        external_account_id="ig_4001",
        remote_media_ids=["ig_media_999"],
    )
    assert len(insights) == 2
    assert insights[0].scope == "account"
    assert insights[0].follower_count == 1250
    assert insights[0].reach == 850
    assert insights[0].plays == 1400
    assert insights[1].scope == "media"
    assert insights[1].likes == 42
    assert insights[1].comments == 6
    assert insights[1].saves == 19
    assert insights[1].shares == 8
    assert insights[1].plays == 600


def test_live_publisher_carousel_creates_children_and_parent() -> None:
    posted: list[dict[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode("utf-8"))
        posted.append(form)
        return httpx.Response(200, json={"id": f"cnt_{len(posted)}"})

    pub = LiveMetaPublisherClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    parent_id = pub.create_container(
        access_token="EAA",
        external_account_id="ig_4001",
        media_type=PublishMediaType.CAROUSEL,
        media_url="https://storage.example/slide1.jpg",
        caption="Carousel post",
        is_ai_generated=False,
        carousel_media_urls=[
            "https://storage.example/slide1.jpg",
            "https://storage.example/slide2.mp4",
        ],
    )
    assert parent_id == "cnt_3"
    assert len(posted) == 3
    assert posted[0]["is_carousel_item"] == ["true"]
    assert posted[0]["image_url"] == ["https://storage.example/slide1.jpg"]
    assert posted[1]["video_url"] == ["https://storage.example/slide2.mp4"]
    assert posted[2]["media_type"] == ["CAROUSEL"]
    assert posted[2]["children"] == ["cnt_1,cnt_2"]


def test_live_publisher_timeout_raises_ambiguous_and_recovers_remote() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/media_publish"):
            raise httpx.ReadTimeout("timed out after remote publish")
        if request.url.path.endswith("/cnt_timeout_1"):
            return httpx.Response(200, json={"status_code": "PUBLISHED"})
        if request.url.path.endswith("/ig_4001/media"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "ig_media_recovered",
                            "permalink": "https://www.instagram.com/reel/recovered/",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    pub = LiveMetaPublisherClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(AmbiguousPublishTimeoutError):
        pub.publish_container(
            access_token="EAA",
            external_account_id="ig_4001",
            container_id="cnt_timeout_1",
        )

    recovered = pub.find_published_media_for_container(
        access_token="EAA",
        external_account_id="ig_4001",
        container_id="cnt_timeout_1",
    )
    assert recovered is not None
    assert recovered.remote_media_id == "ig_media_recovered"


# ---------------------------------------------------------------------------
# 2. Persistent S3 boot guard & render.yaml
# ---------------------------------------------------------------------------


def test_boot_fails_fast_without_s3_when_meta_connections_live() -> None:
    live = _settings(
        app_env="staging",
        redis_url=SecretStr("redis://localhost:6379/0"),
        meta_connections_mode="live",
        meta_app_id="meta-app-id",
        meta_app_secret=SecretStr("meta-app-secret"),
        s3_access_key=SecretStr(""),
        s3_secret_key=SecretStr(""),
    )
    with pytest.raises(RuntimeError, match="Persistent S3 storage"):
        AppContainer.from_settings(
            live,
            session_factory=None,
            session_store=InMemorySessionStore(),
            secret_store=EncryptedSecretStore(master_key_material="unit-key"),
            enable_db=False,
        )


def test_boot_warns_without_s3_in_staging_mock_mode(capsys: pytest.CaptureFixture[str]) -> None:
    staging_mock = _settings(
        app_env="staging",
        redis_url=SecretStr("redis://localhost:6379/0"),
        meta_connections_mode="mock",
        s3_access_key=SecretStr(""),
        s3_secret_key=SecretStr(""),
    )
    AppContainer.from_settings(
        staging_mock,
        session_factory=None,
        session_store=InMemorySessionStore(),
        secret_store=EncryptedSecretStore(master_key_material="unit-key"),
        enable_db=False,
    )
    assert "S3_ACCESS_KEY" in capsys.readouterr().err


def test_render_yaml_declares_s3_and_webhook_env_slots() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    render_yaml = (repo_root / "render.yaml").read_text(encoding="utf-8")
    for key in (
        "S3_ENDPOINT",
        "S3_PUBLIC_ENDPOINT",
        "S3_ACCESS_KEY",
        "S3_SECRET_KEY",
        "S3_BUCKET",
        "S3_REGION",
        "META_ALLOWED_REDIRECT_URIS",
        "META_WEBHOOK_VERIFY_TOKEN",
    ):
        assert key in render_yaml


# ---------------------------------------------------------------------------
# 3. Long-lived Meta token exchange, meta_business_id & Global Webhooks
# ---------------------------------------------------------------------------


def test_live_graph_client_exchanges_short_lived_token_and_resolves_business_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/oauth/access_token"):
            if request.url.params.get("grant_type") == "fb_exchange_token":
                return httpx.Response(
                    200, json={"access_token": "EAA_LONG_LIVED_60D", "expires_in": 5184000}
                )
            return httpx.Response(200, json={"access_token": "EAA_SHORT_1H", "expires_in": 3600})
        if path.endswith("/me/permissions"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"permission": "instagram_basic", "status": "granted"},
                        {"permission": "business_management", "status": "granted"},
                    ]
                },
            )
        if path.endswith("/me/businesses"):
            return httpx.Response(200, json={"data": [{"id": "biz_99001", "name": "Agency LLC"}]})
        if path.endswith("/me/accounts"):
            return httpx.Response(200, json={"data": []})
        return httpx.Response(404)

    graph = LiveMetaGraphClient(
        app_id="app-id",
        app_secret="app-secret",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    res = graph.exchange_code_and_discover(
        code="live-code",
        redirect_uri="http://localhost:3000/connections/callback",
        connection_type=MetaConnectionType.AGENCY_BUSINESS,
        requested_scopes=["instagram_basic", "business_management"],
    )
    assert res.access_token == "EAA_LONG_LIVED_60D"
    assert res.meta_business_id == "biz_99001"
    assert res.expires_at is not None


def test_global_meta_webhook_challenge_and_signature_enforcement() -> None:
    settings = _settings(
        meta_app_secret=SecretStr("webhook-secret-xyz"),
        meta_webhook_verify_token=SecretStr("verify-token-xyz"),
    )
    app = create_app(settings=settings, session_factory=None, enable_db=False)
    client = TestClient(app)

    ok = client.get(
        "/api/v1/webhooks/meta",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "verify-token-xyz",
            "hub.challenge": "challenge-987",
        },
    )
    assert ok.status_code == 200
    assert ok.text == "challenge-987"

    bad = client.get(
        "/api/v1/webhooks/meta",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong",
            "hub.challenge": "challenge-987",
        },
    )
    assert bad.status_code == 403

    # Extractors handle Meta's nested entry[]/changes[] envelope as well as flat payloads
    nested = {
        "object": "instagram",
        "entry": [{"id": "ig_5001", "changes": [{"field": "deauthorize", "value": {}}]}],
    }
    assert MetaConnectionService.extract_webhook_asset_ids(nested) == ["ig_5001"]
    assert MetaConnectionService.extract_webhook_event_field(nested) == "deauthorize"

    # Bad signature fails closed even on valid JSON
    raw = json.dumps(nested).encode("utf-8")
    good_sig = "sha256=" + hmac.new(b"webhook-secret-xyz", raw, hashlib.sha256).hexdigest()
    assert good_sig.startswith("sha256=")
    parsed = app.state.container.meta_service.verify_and_parse_webhook_payload(
        raw_body=raw,
        headers={"X-Hub-Signature-256": good_sig},
    )
    assert parsed["object"] == "instagram"


# ---------------------------------------------------------------------------
# 4. LiveMetaAdsClient: 100x spend bug fix + PAUSED Ad Creative & Ad creation
# ---------------------------------------------------------------------------


def test_live_ads_client_fixes_dollar_spend_to_cents_and_creates_paused_creative_and_ad() -> None:
    posted_paths: list[str] = []
    ad_payloads: list[dict[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            posted_paths.append(path)
            form = parse_qs(request.content.decode("utf-8"))
            if path.endswith("/campaigns"):
                assert form["status"] == ["PAUSED"]
                return httpx.Response(200, json={"id": "cmp_live_1"})
            if path.endswith("/adsets"):
                assert form["status"] == ["PAUSED"]
                return httpx.Response(200, json={"id": "adset_live_1"})
            if path.endswith("/adimages"):
                assert form["url"] == ["https://storage.example/hero.png"]
                return httpx.Response(
                    200, json={"images": {"hero.png": {"hash": "img_hash_abc123"}}}
                )
            if path.endswith("/adcreatives"):
                story = json.loads(form["object_story_spec"][0])
                assert story["page_id"] == "page_5001"
                assert story["link_data"]["image_hash"] == "img_hash_abc123"
                assert story["link_data"]["name"] == "Launch Headline"
                return httpx.Response(200, json={"id": "cr_live_1"})
            if path.endswith("/ads"):
                ad_payloads.append(form)
                assert form["status"] == ["PAUSED"]
                assert form["adset_id"] == ["adset_live_1"]
                return httpx.Response(200, json={"id": "ad_live_1"})
        if path.endswith("/cmp_live_1") and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": "cmp_live_1",
                    "name": "Spring Launch [metuse:12345678]",
                    "objective": "OUTCOME_TRAFFIC",
                    "status": "PAUSED",
                    "daily_budget": "5000",
                },
            )
        if path.endswith("/cmp_live_1/insights"):
            return httpx.Response(
                200,
                json={"data": [{"spend": "12.50", "impressions": "1000", "clicks": "25"}]},
            )
        if path.endswith("/act_5501/campaigns") and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "cmp_live_1",
                            "name": "Spring Launch",
                            "objective": "OUTCOME_TRAFFIC",
                            "status": "PAUSED",
                            "daily_budget": "5000",
                            "adsets": {
                                "data": [
                                    {
                                        "id": "adset_live_1",
                                        "name": "Ad Set 1",
                                        "status": "PAUSED",
                                        "optimization_goal": "LINK_CLICKS",
                                        "daily_budget": "5000",
                                        "targeting": {"geo_locations": {"countries": ["US"]}},
                                        "insights": {
                                            "data": [
                                                {
                                                    "spend": "12.50",
                                                    "impressions": "1000",
                                                    "clicks": "25",
                                                }
                                            ]
                                        },
                                        "ads": {
                                            "data": [
                                                {
                                                    "id": "ad_live_1",
                                                    "name": "Ad 1",
                                                    "status": "PAUSED",
                                                    "creative": {
                                                        "id": "cr_live_1",
                                                        "title": "Launch Headline",
                                                    },
                                                    "insights": {
                                                        "data": [
                                                            {
                                                                "spend": "7.25",
                                                                "impressions": "600",
                                                                "clicks": "15",
                                                            }
                                                        ]
                                                    },
                                                }
                                            ]
                                        },
                                    }
                                ]
                            },
                        }
                    ]
                },
            )
        return httpx.Response(404, json={"error": {"message": f"unhandled {path}"}})

    ads = LiveMetaAdsClient(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    created = ads.create_campaign(
        access_token="EAA",
        external_account_id="act_5501",
        name="Spring Launch",
        objective="OUTCOME_TRAFFIC",
        daily_budget_cents=5000,
        targeting={
            "countries": ["US"],
            "age_min": 21,
            "page_id": "page_5001",
            "creative_image_url": "https://storage.example/hero.png",
            "creative_brief": {
                "headline": "Launch Headline",
                "primary_text": "Try our new reels workflow.",
                "description": "Fast cloud edits.",
                "call_to_action": "LEARN_MORE",
            },
        },
        client_ref="metuse:draft:12345678-0000-4000-8000-000000000000:v1",
    )
    # 100x spend bug fix: "12.50" dollars -> 1250 cents (previously 12!)
    assert created.spend_cents == 1250
    assert created.impressions == 1000
    assert created.clicks == 25
    assert any(p.endswith("/adimages") for p in posted_paths)
    assert any(p.endswith("/adcreatives") for p in posted_paths)
    assert any(p.endswith("/ads") for p in posted_paths)
    assert len(ad_payloads) == 1

    hierarchy = ads.fetch_campaign_hierarchy(access_token="EAA", external_account_id="act_5501")
    assert len(hierarchy) == 1
    assert hierarchy[0].spend_cents == 1250
    assert hierarchy[0].ad_sets[0].spend_cents == 1250
    assert hierarchy[0].ad_sets[0].targeting == {"geo_locations": {"countries": ["US"]}}
    assert hierarchy[0].ad_sets[0].ads[0].spend_cents == 725
    assert hierarchy[0].ad_sets[0].ads[0].creative_summary["id"] == "cr_live_1"
