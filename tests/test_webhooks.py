"""Tests for account-scoped export webhooks, SSRF guard, HMAC signing, and retries."""

from __future__ import annotations

import json

import pytest

from app.services import store, webhooks


def test_validate_webhook_url_blocks_http_and_private_targets() -> None:
    with pytest.raises(webhooks.WebhookValidationError):
        webhooks.validate_webhook_url("")
    with pytest.raises(webhooks.WebhookValidationError):
        webhooks.validate_webhook_url("http://example.com/hook")
    with pytest.raises(webhooks.WebhookValidationError):
        webhooks.validate_webhook_url("https://127.0.0.1/hook")
    with pytest.raises(webhooks.WebhookValidationError):
        webhooks.validate_webhook_url("https://169.254.169.254/latest/meta-data/")
    with pytest.raises(webhooks.WebhookValidationError):
        webhooks.validate_webhook_url("https://localhost/hook")

    assert (
        webhooks.validate_webhook_url("https://hooks.example.com/importguard")
        == "https://hooks.example.com/importguard"
    )
    assert (
        webhooks.validate_webhook_url("http://localhost:9000/hook", allow_local_http=True)
        == "http://localhost:9000/hook"
    )


def test_sign_payload_and_metadata_only_payload() -> None:
    payload = webhooks.build_export_payload(
        "export.completed",
        export_id="exp_123",
        filename="orders.csv",
        accepted_rows=42,
        rejected_rows=3,
        timestamp="2026-12-31T00:00:00+00:00",
    )
    assert payload["event"] == "export.completed"
    assert payload["export_id"] == "exp_123"
    assert "rows" not in payload
    assert "csv" not in payload

    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    sig = webhooks.sign_payload("my-secret", body)
    assert sig.startswith("sha256=")
    assert len(sig) == len("sha256=") + 64


def test_deliver_webhook_retries_and_handles_timeouts() -> None:
    attempts: list[tuple[str, dict[str, str], float]] = []
    sleeps: list[float] = []

    def flaky_client(url: str, body: bytes, headers: dict[str, str], timeout: float) -> int:
        attempts.append((url, headers, timeout))
        if len(attempts) == 1:
            raise TimeoutError("timed out")
        if len(attempts) == 2:
            return 503
        return 204

    payload = webhooks.build_export_payload(
        "export.completed",
        export_id="exp_1",
        filename="data.csv",
        accepted_rows=5,
        rejected_rows=0,
    )
    res = webhooks.deliver_webhook(
        "https://hooks.example.com/ig",
        payload,
        secret="s3cr3t",
        timeout=3.5,
        max_retries=2,
        backoff_base=0.1,
        http_client=flaky_client,
        sleep_fn=sleeps.append,
    )
    assert res == {"ok": True, "status_code": 204, "error": None, "attempts": 3}
    assert sleeps == [0.1, 0.2]
    assert attempts[0][1]["X-ImportGuard-Signature"].startswith("sha256=")
    assert attempts[0][1]["X-ImportGuard-Event"] == "export.completed"
    assert attempts[0][2] == 3.5


def test_store_webhook_redacts_secret(tmp_path) -> None:
    db = str(tmp_path / "test.db")
    user = store.create_user("hook@example.com", "supersecurepass1", db_path=db)

    saved = store.upsert_webhook(
        user["id"],
        url="https://hooks.example.com/ig",
        events=["export.completed"],
        enabled=True,
        secret="top-secret-value",
        db_path=db,
    )
    assert saved["url"] == "https://hooks.example.com/ig"
    assert saved["has_secret"] is True
    assert "top-secret-value" not in json.dumps(saved)

    store.record_webhook_delivery(user["id"], status="ok (200)", error=None, db_path=db)
    loaded = store.get_webhook(user["id"], db_path=db)
    assert loaded is not None
    assert loaded["last_status"] == "ok (200)"


def test_dispatch_webhook_async_does_not_block_caller() -> None:
    import threading
    import time

    started = threading.Event()
    release = threading.Event()
    completed: list[tuple[int, dict]] = []

    def slow_client(url: str, body: bytes, headers: dict[str, str], timeout: float) -> int:
        started.set()
        release.wait(timeout=2.0)
        return 202

    payload = webhooks.build_export_payload(
        "export.completed",
        export_id="exp_async",
        filename="async.csv",
        accepted_rows=1,
        rejected_rows=0,
    )
    t0 = time.monotonic()
    thread = webhooks.dispatch_webhook_async(
        "https://hooks.example.com/slow",
        payload,
        user_id=7,
        on_complete=lambda uid, res: completed.append((uid, res)),
        http_client=slow_client,
    )
    elapsed = time.monotonic() - t0
    assert elapsed < 0.2
    assert started.wait(timeout=1.0)
    release.set()
    thread.join(timeout=2.0)
    assert completed == [(7, {"ok": True, "status_code": 202, "error": None, "attempts": 1})]
