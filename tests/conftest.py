from collections.abc import AsyncGenerator
import json

import httpx
import pytest
import pytest_asyncio
from fakeredis import FakeAsyncRedis

from app.config import settings
from app.dependencies import get_http_client, get_redis_client
from app.main import app


@pytest.fixture(autouse=True)
def test_settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "API_BEARER_TOKEN", "test-gateway-token")
    monkeypatch.setattr(settings, "LLM_API_KEY", "test-upstream-key")
    monkeypatch.setattr(settings, "LLM_API_BASE_URL", "https://mock-llm.local/v1")
    monkeypatch.setattr(settings, "RATE_LIMIT_REQUESTS", 3)
    monkeypatch.setattr(settings, "RATE_LIMIT_WINDOW_SECONDS", 60)
    monkeypatch.setattr(settings, "CACHE_TTL_SECONDS", 300)


@pytest_asyncio.fixture
async def fake_redis() -> AsyncGenerator[FakeAsyncRedis, None]:
    client = FakeAsyncRedis(decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def upstream_state():
    return {
        "calls": 0,
        "status_code": 200,
        "raise_transport_error": False,
        "stream_lines": [
            'data: {"choices":[{"delta":{"content":"Hello"}}]}',
            'data: {"choices":[{"delta":{"content":" world"}}]}',
            "data: [DONE]",
        ],
    }


@pytest_asyncio.fixture
async def async_client(
    fake_redis: FakeAsyncRedis,
    upstream_state: dict,
) -> AsyncGenerator[httpx.AsyncClient, None]:
    def handler(request: httpx.Request) -> httpx.Response:
        upstream_state["calls"] += 1

        if upstream_state["raise_transport_error"]:
            raise httpx.ConnectError("Simulated upstream connection drop", request=request)

        if upstream_state["status_code"] != 200:
            return httpx.Response(
                status_code=upstream_state["status_code"],
                json={"error": "Upstream failure"},
            )

        body = json.loads(request.content.decode("utf-8"))
        if body.get("stream"):
            sse_payload = "\n".join(upstream_state["stream_lines"]) + "\n"
            return httpx.Response(
                status_code=200,
                content=sse_payload.encode("utf-8"),
                headers={"Content-Type": "text/event-stream"},
            )

        return httpx.Response(
            status_code=200,
            json={
                "id": "chatcmpl-test-123",
                "model": body["model"],
                "choices": [{"message": {"role": "assistant", "content": "Cached test reply"}}],
            },
        )

    mock_http = httpx.AsyncClient(
        base_url="https://mock-llm.local/v1",
        headers={"Authorization": f"Bearer {settings.LLM_API_KEY}"},
        transport=httpx.MockTransport(handler),
    )

    app.dependency_overrides[get_http_client] = lambda: mock_http
    app.dependency_overrides[get_redis_client] = lambda: fake_redis

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    app.dependency_overrides.clear()
    await mock_http.aclose()