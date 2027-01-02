"""Account-scoped export webhook validation, signing, and delivery."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import socket
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ALLOWED_EVENTS = ("export.completed", "export.failed")
_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "ip6-localhost"}


class WebhookValidationError(ValueError):
    """Raised when a webhook configuration or target URL is invalid."""


def _is_disallowed_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_webhook_url(url: str, *, allow_local_http: bool = False) -> str:
    """Validate webhook URL scheme and block private/loopback/link-local targets."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise WebhookValidationError("Webhook URL is required.")
    if len(cleaned) > 2048:
        raise WebhookValidationError("Webhook URL is too long.")

    parts = urlsplit(cleaned)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").strip().lower()
    if not host:
        raise WebhookValidationError("Webhook URL must include a valid host.")

    is_local_host = host in _BLOCKED_HOSTNAMES or host.endswith(".local")
    if scheme == "https":
        pass
    elif scheme == "http" and allow_local_http and is_local_host:
        return cleaned
    else:
        raise WebhookValidationError("Webhook URL must use https://.")

    if is_local_host or _is_disallowed_ip(host):
        raise WebhookValidationError("Webhook URL cannot target a private or loopback address.")

    try:
        infos = socket.getaddrinfo(host, parts.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        infos = []
    for info in infos:
        addr = info[4][0]
        if _is_disallowed_ip(addr):
            raise WebhookValidationError(
                "Webhook URL resolves to a disallowed private or loopback address."
            )

    return cleaned


def sign_payload(secret: str, body: bytes) -> str:
    """Compute HMAC-SHA256 signature header value for a webhook payload."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def build_export_payload(
    event: str,
    *,
    export_id: str,
    filename: str,
    accepted_rows: int,
    rejected_rows: int,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Build a metadata-only export event payload (never includes row or CSV content)."""
    if event not in ALLOWED_EVENTS:
        raise WebhookValidationError(f"Unsupported webhook event: {event}")
    return {
        "event": event,
        "export_id": export_id,
        "filename": filename,
        "accepted_rows": accepted_rows,
        "rejected_rows": rejected_rows,
        "timestamp": timestamp or datetime.now(UTC).isoformat(),
    }


def _default_http_post(url: str, body: bytes, headers: dict[str, str], timeout: float) -> int:
    req = Request(url, data=body, headers=headers, method="POST")
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL validated by validate_webhook_url
        return int(getattr(resp, "status", 200))


def deliver_webhook(
    url: str,
    payload: dict[str, Any],
    *,
    secret: str | None = None,
    timeout: float = 5.0,
    max_retries: int = 2,
    backoff_base: float = 0.25,
    allow_local_http: bool = False,
    http_client: Callable[[str, bytes, dict[str, str], float], int] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Deliver a signed JSON webhook with bounded retries and exponential backoff."""
    try:
        validated_url = validate_webhook_url(url, allow_local_http=allow_local_http)
    except WebhookValidationError as exc:
        return {"ok": False, "status_code": None, "error": str(exc), "attempts": 0}

    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "X-ImportGuard-Event": str(payload.get("event", "")),
    }
    if secret:
        headers["X-ImportGuard-Signature"] = sign_payload(secret, body)

    post_fn = http_client or _default_http_post
    sleeper = sleep_fn or time.sleep
    last_status: int | None = None
    last_error: str | None = None

    for attempt in range(max_retries + 1):
        try:
            status = int(post_fn(validated_url, body, headers, timeout))
            last_status = status
            if 200 <= status < 300:
                return {"ok": True, "status_code": status, "error": None, "attempts": attempt + 1}
            last_error = f"HTTP {status}"
            if status < 500 and status != 429:
                return {
                    "ok": False,
                    "status_code": status,
                    "error": last_error,
                    "attempts": attempt + 1,
                }
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc) or type(exc).__name__

        if attempt < max_retries and backoff_base > 0:
            sleeper(backoff_base * (2**attempt))

    return {
        "ok": False,
        "status_code": last_status,
        "error": last_error,
        "attempts": max_retries + 1,
    }


def dispatch_webhook_async(
    url: str,
    payload: dict[str, Any],
    *,
    user_id: int,
    on_complete: Callable[[int, dict[str, Any]], None],
    secret: str | None = None,
    timeout: float = 5.0,
    max_retries: int = 2,
    backoff_base: float = 0.25,
    allow_local_http: bool = False,
    http_client: Callable[[str, bytes, dict[str, str], float], int] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> threading.Thread:
    """Deliver a webhook in a background daemon thread so request handlers are not blocked."""

    def _run() -> None:
        res = deliver_webhook(
            url,
            payload,
            secret=secret,
            timeout=timeout,
            max_retries=max_retries,
            backoff_base=backoff_base,
            allow_local_http=allow_local_http,
            http_client=http_client,
            sleep_fn=sleep_fn,
        )
        on_complete(user_id, res)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return thread
