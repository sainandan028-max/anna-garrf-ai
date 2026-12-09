"""Milestone 1A tests: Preserved classroom UI, two-mode AI contract, and Hugging Face readiness."""

import httpx
from fastapi.testclient import TestClient

from backend.main import app
from backend.providers.base import extract_json_object, map_http_error
from backend.schemas.ai import ProviderConnectionConfig


client = TestClient(app)


def test_preserved_classroom_ui_and_assets_served():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["local_profile"] == "Anna GARRF 9B"

    ui = client.get("/")
    assert ui.status_code == 200
    assert "ocBoardWrap" in ui.text
    assert "ocTeacherStage" in ui.text
    assert "ocLaserDot" in ui.text
    assert "ngModeSelect" in ui.text
    assert "pointer-engine.js" in ui.text
    assert "teaching-controller.js" in ui.text
    assert "nextgen-bridge.js" in ui.text

    assert client.get("/js/pointer-engine.js").status_code == 200
    assert client.get("/js/teaching-controller.js").status_code == 200
    assert client.get("/js/nextgen-bridge.js").status_code == 200
    assert client.get("/assets/anna.png").status_code == 200
    assert client.get("/assets/logo.jpeg").status_code == 200


def test_garrf_anna_9b_readiness_and_no_auto_download():
    r = client.get("/api/garrf-anna/status")
    assert r.status_code == 200
    data = r.json()
    assert data["product_name"] == "Anna GARRF AI"
    assert data["model_profile"].startswith("Anna GARRF")
    assert data["base_model_id"].startswith("Qwen/Qwen3.5")
    assert "recommended_profile_id" in data
    assert isinstance(data.get("profiles"), list) and len(data["profiles"]) >= 5
    assert data["anna_assets_available"] is True
    assert data["pdfplumber_available"] is True
    assert data["python_pptx_available"] is True

    # Test connection reports setup status cleanly without downloading 18GB weights
    t = client.post(
        "/api/providers/test",
        json={"mode": "garrf_anna_ai", "provider": "huggingface_qwen35_9b"},
    )
    assert t.status_code == 200
    assert t.json()["selected_model_capabilities"]["vision"] is True

    # Attempting inference when weights aren't downloaded returns clear 503 setup error (never falls back to online!)
    if not data["ready"]:
        c = client.post(
            "/api/chat",
            json={
                "config": {"mode": "garrf_anna_ai", "provider": "huggingface_qwen35_9b"},
                "messages": [{"role": "user", "content": "Hello"}],
            },
        )
        assert c.status_code == 503
        assert c.json()["code"] == "local_model_not_ready"


def test_strict_two_modes_and_online_consent():
    # Old runtime names like 'ollama' are no longer exposed in the two-mode user schema
    r_old = client.post(
        "/api/providers/test",
        json={"mode": "offline_local", "provider": "ollama"},
    )
    assert r_old.status_code == 422

    # Online provider rejected under garrf_anna_ai mode
    r1 = client.post(
        "/api/providers/test",
        json={"mode": "garrf_anna_ai", "provider": "gemini"},
    )
    assert r1.status_code == 400
    assert r1.json()["code"] == "mode_provider_mismatch"

    # Online API requires explicit consent
    r2 = client.post(
        "/api/providers/test",
        json={
            "mode": "online_api",
            "provider": "gemini",
            "api_key": "dummy-key",
            "explicit_online_consent": False,
        },
    )
    assert r2.status_code == 403
    assert r2.json()["code"] == "online_consent_required"

    # Online API requires non-empty key
    r3 = client.post(
        "/api/providers/test",
        json={"mode": "online_api", "provider": "openai", "explicit_online_consent": True},
    )
    assert r3.status_code == 401
    assert r3.json()["code"] == "missing_api_key"


def test_secret_str_and_vision_capability_guard():
    cfg = ProviderConnectionConfig(
        mode="online_api",
        provider="openai",
        model="gpt-3.5-turbo",
        api_key="secret-token-xyz",
        explicit_online_consent=True,
    )
    assert "secret-token-xyz" not in repr(cfg)

    r = client.post(
        "/api/chat",
        json={
            "config": {
                "mode": "online_api",
                "provider": "openai",
                "model": "gpt-3.5-turbo",
                "api_key": "mock-key",
                "explicit_online_consent": True,
            },
            "messages": [{"role": "user", "content": "Describe diagram", "image_base64": "AAAA"}],
        },
    )
    assert r.status_code == 400
    assert r.json()["code"] == "vision_not_supported"


def test_mocked_online_gemini_and_error_mapping(monkeypatch):
    parsed = extract_json_object('```json\n{"title":"EMI","points":["PZT"]}\n```')
    assert parsed["title"] == "EMI"
    assert map_http_error(401, "Bad key", "Gemini").code == "auth_failed"
    assert map_http_error(429, "Rate limit", "OpenAI").code == "rate_limited"

    async def mock_post(self, url, **kwargs):
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "Mocked Prof. Anna Online reply"}]}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    r = client.post(
        "/api/chat",
        json={
            "config": {
                "mode": "online_api",
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "api_key": "mock-key",
                "explicit_online_consent": True,
            },
            "messages": [{"role": "user", "content": "Explain Hooke's law"}],
        },
    )
    assert r.status_code == 200
    assert r.json()["content"] == "Mocked Prof. Anna Online reply"
