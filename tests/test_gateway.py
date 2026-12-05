import httpx
import pytest


AUTH_HEADERS = {"Authorization": "Bearer test-gateway-token"}


@pytest.mark.asyncio
async def test_health_endpoint(async_client: httpx.AsyncClient):
    resp = await async_client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "operational"


@pytest.mark.asyncio
async def test_auth_blocks_missing_and_invalid_tokens(
    async_client: httpx.AsyncClient,
    upstream_state: dict,
):
    missing_resp = await async_client.post(
        "/v1/proxy/completions",
        json={"prompt": "ping"},
    )
    assert missing_resp.status_code in (401, 403)

    invalid_resp = await async_client.post(
        "/v1/proxy/completions",
        headers={"Authorization": "Bearer wrong-token"},
        json={"prompt": "ping"},
    )
    assert invalid_resp.status_code == 401
    assert upstream_state["calls"] == 0


@pytest.mark.asyncio
async def test_completions_cache_miss_then_hit(
    async_client: httpx.AsyncClient,
    upstream_state: dict,
):
    payload = {"model": "meta-llama/Llama-3-8b-chat-hf", "prompt": "Explain Redis", "temperature": 0.2}

    first = await async_client.post("/v1/proxy/completions", headers=AUTH_HEADERS, json=payload)
    assert first.status_code == 200
    assert first.headers["X-Cache"] == "MISS"
    assert upstream_state["calls"] == 1

    second = await async_client.post("/v1/proxy/completions", headers=AUTH_HEADERS, json=payload)
    assert second.status_code == 200
    assert second.headers["X-Cache"] == "HIT"
    assert second.json() == first.json()
    assert upstream_state["calls"] == 1


@pytest.mark.asyncio
async def test_sliding_window_rate_limit(
    async_client: httpx.AsyncClient,
    upstream_state: dict,
):
    for expected_remaining in ("2", "1", "0"):
        resp = await async_client.post(
            "/v1/proxy/completions",
            headers=AUTH_HEADERS,
            json={"prompt": f"unique-prompt-{expected_remaining}"},
        )
        assert resp.status_code == 200
        assert resp.headers["X-RateLimit-Remaining"] == expected_remaining

    blocked = await async_client.post(
        "/v1/proxy/completions",
        headers=AUTH_HEADERS,
        json={"prompt": "fourth-request-over-quota"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert blocked.headers["X-RateLimit-Remaining"] == "0"
    assert upstream_state["calls"] == 3


@pytest.mark.asyncio
async def test_stream_delivers_sse_events(
    async_client: httpx.AsyncClient,
    upstream_state: dict,
):
    async with async_client.stream(
        "POST",
        "/v1/proxy/stream",
        headers=AUTH_HEADERS,
        json={"prompt": "Stream hello"},
    ) as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        lines = [line async for line in resp.aiter_lines() if line]

    assert lines == upstream_state["stream_lines"]
    assert upstream_state["calls"] == 1


@pytest.mark.asyncio
async def test_pre_stream_error_validation(
    async_client: httpx.AsyncClient,
    upstream_state: dict,
):
    upstream_state["status_code"] = 503
    upstream_fail = await async_client.post(
        "/v1/proxy/stream",
        headers=AUTH_HEADERS,
        json={"prompt": "Trigger 503"},
    )
    assert upstream_fail.status_code == 503

    upstream_state["status_code"] = 200
    upstream_state["raise_transport_error"] = True
    network_fail = await async_client.post(
        "/v1/proxy/stream",
        headers=AUTH_HEADERS,
        json={"prompt": "Trigger network error"},
    )
    assert network_fail.status_code == 502