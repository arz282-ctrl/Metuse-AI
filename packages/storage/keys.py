"""Strict UUID-bound tenant object key builder and path-traversal guards."""

from __future__ import annotations

import re
from urllib.parse import unquote
from uuid import UUID

from packages.shared.errors import BadRequestError, ValidationDomainError

_ALLOWED_CLIENT_CATEGORIES = frozenset(
    {
        "brand",
        "uploads/originals",
        "uploads/proxies",
        "generated/images",
        "generated/video-scenes",
        "reports",
    }
)
_ALLOWED_PROJECT_SUBDIRS = frozenset({"editing-plans", "previews", "exports"})
_SAFE_FILENAME_CHAR_RE = re.compile(r"[^A-Za-z0-9._-]")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_ENCODED_TRAVERSAL_RE = re.compile(r"%(?:2e|2f|5c|00)", re.IGNORECASE)
_UUID_SEGMENT_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_MAX_FILENAME_LEN = 120


def sanitize_filename(filename: str) -> str:
    """Sanitize a user-supplied filename while rejecting path traversal or control chars."""
    if not filename or not filename.strip():
        raise ValidationDomainError("Filename must not be empty")
    raw = filename.strip()
    if (
        _CONTROL_CHAR_RE.search(raw)
        or "/" in raw
        or "\\" in raw
        or ".." in raw
        or _ENCODED_TRAVERSAL_RE.search(raw)
    ):
        raise ValidationDomainError("Filename contains prohibited path or control characters")

    decoded = unquote(raw)
    if "/" in decoded or "\\" in decoded or ".." in decoded or _CONTROL_CHAR_RE.search(decoded):
        raise ValidationDomainError("Filename contains encoded path traversal characters")

    cleaned = _SAFE_FILENAME_CHAR_RE.sub("_", raw).lstrip(".")
    if not cleaned or cleaned in {".", ".."}:
        raise ValidationDomainError("Filename does not contain valid characters")

    if len(cleaned) > _MAX_FILENAME_LEN:
        if "." in cleaned:
            stem, ext = cleaned.rsplit(".", 1)
            ext_part = f".{ext[:16]}"
            cleaned = f"{stem[: _MAX_FILENAME_LEN - len(ext_part)]}{ext_part}"
        else:
            cleaned = cleaned[:_MAX_FILENAME_LEN]
    return cleaned


def validate_storage_key(
    key: str,
    *,
    expected_workspace_id: UUID,
    expected_client_id: UUID | None = None,
) -> str:
    """Validate an object key against path traversal and enforce strict UUID tenant prefix."""
    if not key or not key.strip():
        raise BadRequestError("Storage key must not be empty")
    if key != key.strip():
        raise BadRequestError("Storage key must not have leading or trailing whitespace")
    if (
        key.startswith("/")
        or key.endswith("/")
        or "//" in key
        or "\\" in key
        or _CONTROL_CHAR_RE.search(key)
        or _ENCODED_TRAVERSAL_RE.search(key)
    ):
        raise BadRequestError("Storage key contains prohibited path characters")

    decoded = unquote(key)
    if "\\" in decoded or "//" in decoded or _CONTROL_CHAR_RE.search(decoded):
        raise BadRequestError("Storage key contains prohibited encoded characters")

    segments = key.split("/")
    for seg in segments:
        if not seg or seg in {".", ".."} or ".." in seg:
            raise BadRequestError("Storage key contains path traversal segments")

    decoded_segments = decoded.split("/")
    for seg in decoded_segments:
        if not seg or seg in {".", ".."} or ".." in seg:
            raise BadRequestError("Storage key contains encoded path traversal segments")

    expected_ws = str(expected_workspace_id).lower()
    if len(segments) < 4 or segments[0] != "workspaces":
        raise BadRequestError("Storage key does not match tenant workspace layout")
    if not _UUID_SEGMENT_RE.fullmatch(segments[1]) or segments[1] != expected_ws:
        raise BadRequestError("Storage key does not belong to the active workspace")

    if expected_client_id is not None:
        expected_client = str(expected_client_id).lower()
        if len(segments) < 6 or segments[2] != "clients":
            raise BadRequestError("Storage key does not match tenant client layout")
        if not _UUID_SEGMENT_RE.fullmatch(segments[3]) or segments[3] != expected_client:
            raise BadRequestError("Storage key does not belong to the requested client")

    return key


def build_tenant_object_key(
    *,
    workspace_id: UUID,
    client_id: UUID,
    category: str,
    asset_id: UUID,
    filename: str,
    project_id: UUID | None = None,
) -> str:
    """Build and validate a canonical Section 7.4 tenant-scoped object storage key."""
    safe_name = sanitize_filename(filename)
    ws_part = str(workspace_id).lower()
    client_part = str(client_id).lower()
    asset_part = str(asset_id).lower()

    if project_id is not None:
        if category not in _ALLOWED_PROJECT_SUBDIRS:
            raise ValidationDomainError(f"Unsupported project storage category '{category}'")
        project_part = str(project_id).lower()
        key = (
            f"workspaces/{ws_part}/clients/{client_part}/projects/"
            f"{project_part}/{category}/{asset_part}/{safe_name}"
        )
    else:
        if category not in _ALLOWED_CLIENT_CATEGORIES:
            raise ValidationDomainError(f"Unsupported client storage category '{category}'")
        key = f"workspaces/{ws_part}/clients/{client_part}/{category}/{asset_part}/{safe_name}"

    return validate_storage_key(
        key,
        expected_workspace_id=workspace_id,
        expected_client_id=client_id,
    )


def build_brand_asset_key(
    *,
    workspace_id: UUID,
    client_id: UUID,
    asset_id: UUID,
    filename: str,
) -> str:
    """Build a canonical private storage key for a client brand asset."""
    return build_tenant_object_key(
        workspace_id=workspace_id,
        client_id=client_id,
        category="brand",
        asset_id=asset_id,
        filename=filename,
    )


_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_SHA256_JSON_SEGMENT_RE = re.compile(r"^[0-9a-f]{64}\.json$")
_AI_EVENT_SEGMENT_RE = re.compile(
    r"^[1-9][0-9]*-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
_ALLOWED_AI_PAYLOAD_KINDS = frozenset(
    {
        "turn_input",
        "turn_output",
        "checkpoint",
        "event",
        "artifact",
        "attachment",
    }
)


def validate_ai_storage_key(
    key: str,
    *,
    expected_workspace_id: UUID,
    expected_session_id: UUID | None = None,
) -> str:
    """Validate a canonical AI payload storage key against traversal and tenant mismatch."""
    if not key or not key.strip():
        raise BadRequestError("Storage key must not be empty")
    if key != key.strip():
        raise BadRequestError("Storage key must not have leading or trailing whitespace")
    if (
        key.startswith("/")
        or key.endswith("/")
        or "//" in key
        or "\\" in key
        or _CONTROL_CHAR_RE.search(key)
        or _ENCODED_TRAVERSAL_RE.search(key)
    ):
        raise BadRequestError("Storage key contains prohibited path characters")

    decoded = unquote(key)
    if (
        "\\" in decoded
        or "//" in decoded
        or _CONTROL_CHAR_RE.search(decoded)
        or _ENCODED_TRAVERSAL_RE.search(decoded)
    ):
        raise BadRequestError("Storage key contains prohibited encoded characters")

    segments = key.split("/")
    for seg in segments:
        if not seg or seg in {".", ".."} or ".." in seg:
            raise BadRequestError("Storage key contains path traversal segments")

    decoded_segments = decoded.split("/")
    for seg in decoded_segments:
        if not seg or seg in {".", ".."} or ".." in seg:
            raise BadRequestError("Storage key contains encoded path traversal segments")

    expected_ws = str(expected_workspace_id).lower()
    if len(segments) < 8 or segments[0] != "workspaces":
        raise BadRequestError("AI storage key does not match tenant workspace layout")
    if not _UUID_SEGMENT_RE.fullmatch(segments[1]) or segments[1] != expected_ws:
        raise BadRequestError("AI storage key does not belong to the active workspace")
    if segments[2] != "ai" or segments[3] != "sessions":
        raise BadRequestError("AI storage key does not match tenant AI session layout")
    if not _UUID_SEGMENT_RE.fullmatch(segments[4]):
        raise BadRequestError("AI storage key contains an invalid session identifier")

    if expected_session_id is not None:
        expected_sess = str(expected_session_id).lower()
        if segments[4] != expected_sess:
            raise BadRequestError("AI storage key does not belong to the requested session")

    category = segments[5]
    if category == "turns":
        if (
            len(segments) != 9
            or not _UUID_SEGMENT_RE.fullmatch(segments[6])
            or segments[7] not in {"inputs", "outputs"}
            or not _SHA256_JSON_SEGMENT_RE.fullmatch(segments[8])
        ):
            raise BadRequestError("AI storage key does not match canonical turn payload layout")
    elif category == "checkpoints":
        if (
            len(segments) != 8
            or not _UUID_SEGMENT_RE.fullmatch(segments[6])
            or not _SHA256_JSON_SEGMENT_RE.fullmatch(segments[7])
        ):
            raise BadRequestError("AI storage key does not match canonical checkpoint layout")
    elif category == "events":
        if (
            len(segments) != 8
            or not _AI_EVENT_SEGMENT_RE.fullmatch(segments[6])
            or not _SHA256_JSON_SEGMENT_RE.fullmatch(segments[7])
        ):
            raise BadRequestError("AI storage key does not match canonical event payload layout")
    elif category == "artifacts":
        if (
            len(segments) != 8
            or not _UUID_SEGMENT_RE.fullmatch(segments[6])
            or not _SHA256_JSON_SEGMENT_RE.fullmatch(segments[7])
        ):
            raise BadRequestError("AI storage key does not match canonical artifact layout")
    elif category == "attachments":
        if (
            len(segments) != 8
            or not _UUID_SEGMENT_RE.fullmatch(segments[6])
            or segments[7] != "original"
        ):
            raise BadRequestError("AI storage key does not match canonical attachment layout")
    else:
        raise BadRequestError("AI storage key does not match canonical AI session layout")

    return key


def build_ai_payload_key(
    *,
    workspace_id: UUID,
    session_id: UUID,
    kind: str,
    sha256: str | None = None,
    turn_id: UUID | None = None,
    checkpoint_id: UUID | None = None,
    event_id: UUID | None = None,
    sequence: int | None = None,
    artifact_id: UUID | None = None,
    asset_id: UUID | None = None,
) -> str:
    """Build and validate a canonical tenant-scoped AI runtime object storage key."""
    normalized_kind = kind.strip().lower()
    if normalized_kind not in _ALLOWED_AI_PAYLOAD_KINDS:
        raise ValidationDomainError(f"Unsupported AI storage payload kind '{kind}'")

    ws_part = str(workspace_id).lower()
    session_part = str(session_id).lower()
    prefix = f"workspaces/{ws_part}/ai/sessions/{session_part}"

    if normalized_kind == "attachment":
        if asset_id is None:
            raise ValidationDomainError("asset_id is required for AI attachment keys")
        key = f"{prefix}/attachments/{str(asset_id).lower()}/original"
        return validate_ai_storage_key(
            key,
            expected_workspace_id=workspace_id,
            expected_session_id=session_id,
        )

    if sha256 is None:
        raise ValidationDomainError(f"sha256 is required for AI '{normalized_kind}' keys")
    digest = sha256.strip().lower()
    if not _SHA256_HEX_RE.fullmatch(digest):
        raise ValidationDomainError("sha256 must be a 64-character lowercase hex digest")

    if normalized_kind == "turn_input":
        if turn_id is None:
            raise ValidationDomainError("turn_id is required for AI turn_input keys")
        key = f"{prefix}/turns/{str(turn_id).lower()}/inputs/{digest}.json"
    elif normalized_kind == "turn_output":
        if turn_id is None:
            raise ValidationDomainError("turn_id is required for AI turn_output keys")
        key = f"{prefix}/turns/{str(turn_id).lower()}/outputs/{digest}.json"
    elif normalized_kind == "checkpoint":
        if checkpoint_id is None:
            raise ValidationDomainError("checkpoint_id is required for AI checkpoint keys")
        key = f"{prefix}/checkpoints/{str(checkpoint_id).lower()}/{digest}.json"
    elif normalized_kind == "event":
        if event_id is None:
            raise ValidationDomainError("event_id is required for AI event keys")
        if sequence is None or isinstance(sequence, bool) or sequence < 1:
            raise ValidationDomainError("sequence must be a positive integer for AI event keys")
        key = f"{prefix}/events/{sequence}-{str(event_id).lower()}/{digest}.json"
    else:  # artifact
        if artifact_id is None:
            raise ValidationDomainError("artifact_id is required for AI artifact keys")
        key = f"{prefix}/artifacts/{str(artifact_id).lower()}/{digest}.json"

    return validate_ai_storage_key(
        key,
        expected_workspace_id=workspace_id,
        expected_session_id=session_id,
    )
