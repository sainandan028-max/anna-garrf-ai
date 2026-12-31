"""Milestone 7 readiness tests: Hosted deployment profile, CORS, SSRF guard, rate limit, auth gate & TTL eviction."""
from __future__ import annotations

from pathlib import Path
import time
from fastapi.testclient import TestClient

from backend.config import NEXTGEN_DIR, settings, validate_external_base_url
from backend.documents.session_store import document_store
from backend.main import _rate_buckets, app
from backend.schemas.documents import DocumentChunk, DocumentIR


client = TestClient(app)


def test_deployment_info_and_cloud_requirements():
    res = client.get("/api/deployment-info")
    assert res.status_code == 200
    data = res.json()
    assert data["deployment_profile"] in ("local_offline", "cloud_hosted")
    assert "max_upload_mb" in data

    cloud_reqs = (NEXTGEN_DIR / "requirements-cloud.txt").read_text(encoding="utf-8").lower()
    assert "fastapi" in cloud_reqs
    assert "pdfplumber" in cloud_reqs
    assert "python-pptx" in cloud_reqs
    assert "torch==" not in cloud_reqs and "\ntorch" not in cloud_reqs
    assert "\ntransformers" not in cloud_reqs


def test_cors_and_security_headers():
    res = client.get("/api/health", headers={"Origin": "https://garrf.in"})
    assert res.status_code == 200
    assert res.headers.get("access-control-allow-origin") == "https://garrf.in"
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "SAMEORIGIN"

    render_ok = client.get("/api/health", headers={"Origin": "https://teacher-ai.onrender.com"})
    assert render_ok.status_code == 200
    assert render_ok.headers.get("access-control-allow-origin") == "https://teacher-ai.onrender.com"

    disallowed = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in disallowed.headers


def test_ssrf_guard_blocks_private_targets_in_cloud_mode():
    ok, _ = validate_external_base_url("https://api.openai.com/v1", is_cloud=True)
    assert ok is True

    for bad_url in (
        "http://api.openai.com/v1",
        "https://127.0.0.1:8080/v1",
        "https://169.254.169.254/latest/meta-data",
        "https://192.168.1.10/v1",
        "ftp://example.com/v1",
    ):
        ok_bad, _ = validate_external_base_url(bad_url, is_cloud=True)
        assert ok_bad is False


def test_optional_token_gate_and_rate_limit():
    orig_token = settings.backend_access_token
    orig_rpm = settings.rate_limit_rpm
    try:
        settings.backend_access_token = "staging-secret-123"
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/documents/s1").status_code == 401
        assert (
            client.get("/api/documents/s1", headers={"Authorization": "Bearer staging-secret-123"}).status_code == 200
        )

        settings.backend_access_token = ""
        settings.rate_limit_rpm = 3
        _rate_buckets.clear()
        for _ in range(3):
            assert client.get("/api/deployment-info").status_code == 200
        assert client.get("/api/deployment-info").status_code == 429
    finally:
        settings.backend_access_token = orig_token
        settings.rate_limit_rpm = orig_rpm
        _rate_buckets.clear()


def test_session_ttl_eviction():
    doc = DocumentIR(doc_id="ttl-doc", filename="a.txt", file_type="txt", title="A", total_pages=1, pages=[])
    chunk = DocumentChunk(chunk_id="c1", doc_id="ttl-doc", doc_title="A", page_or_slide=1, text="hello world")
    document_store.add_document("ttl-sess", doc, [chunk])
    with document_store._lock:
        document_store._sessions["ttl-sess"].last_accessed = time.time() - (settings.session_ttl_seconds + 120)
    evicted = document_store.cleanup_expired()
    assert evicted >= 1
    assert document_store.list_documents("ttl-sess") == []
