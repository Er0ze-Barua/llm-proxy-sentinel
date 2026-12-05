import asyncio
import json
import statistics
import time

import httpx
import redis.asyncio as redis
from fakeredis import FakeAsyncRedis
from redis.exceptions import RedisError

from app.config import settings
from app.dependencies import get_http_client, get_redis_client
from app.main import app

AUTH_HEADERS = {"Authorization": "Bearer bench-gateway-token"}
SIMULATED_UPSTREAM_DELAY_SEC = 0.150  # 150ms upstream LLM response time


def percentile(sorted_values: list[float], pct: float) -> float:
    idx = min(len(sorted_values) - 1, int(len(sorted_values) * pct))
    return sorted_values[idx]


async def get_benchmark_redis():
    try:
        client = redis.from_url(settings.REDIS_URL, encoding="utf-8", decode_responses=True)
        await client.ping()
        return client, "Redis (live)"
    except RedisError:
        return FakeAsyncRedis(decode_responses=True), "Redis (in-memory)"


async def run_benchmarks():
    settings.API_BEARER_TOKEN = "bench-gateway-token"
    cache, backend_label = await get_benchmark_redis()

    async def mock_upstream(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(SIMULATED_UPSTREAM_DELAY_SEC)
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            status_code=200,
            json={
                "id": "chatcmpl-bench",
                "model": body["model"],
                "choices": [{"message": {"role": "assistant", "content": "Benchmark response"}}],
            },
        )

    mock_http = httpx.AsyncClient(
        base_url="https://mock-llm.local/v1",
        transport=httpx.MockTransport(mock_upstream),
    )

    app.dependency_overrides[get_http_client] = lambda: mock_http
    app.dependency_overrides[get_redis_client] = lambda: cache

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://benchmark") as client:
        await cache.flushall()
        settings.RATE_LIMIT_REQUESTS = 10_000
        payload = {"model": "meta-llama/Llama-3-8b-chat-hf", "prompt": "Benchmark prompt", "temperature": 0.2}

        t0 = time.perf_counter()
        miss_resp = await client.post("/v1/proxy/completions", headers=AUTH_HEADERS, json=payload)
        miss_ms = (time.perf_counter() - t0) * 1000
        assert miss_resp.headers["X-Cache"] == "MISS"

        hit_latencies: list[float] = []
        for _ in range(50):
            t0 = time.perf_counter()
            hit_resp = await client.post("/v1/proxy/completions", headers=AUTH_HEADERS, json=payload)
            hit_latencies.append((time.perf_counter() - t0) * 1000)
            assert hit_resp.headers["X-Cache"] == "HIT"

        hit_latencies.sort()
        hit_p50 = statistics.median(hit_latencies)
        hit_p95 = percentile(hit_latencies, 0.95)
        speedup = miss_ms / hit_p50

        total_reqs = 500
        concurrency = 50
        sem = asyncio.Semaphore(concurrency)
        concurrent_latencies: list[float] = []

        async def worker():
            async with sem:
                start = time.perf_counter()
                r = await client.post("/v1/proxy/completions", headers=AUTH_HEADERS, json=payload)
                concurrent_latencies.append((time.perf_counter() - start) * 1000)
                return r.status_code

        t_start = time.perf_counter()
        statuses = await asyncio.gather(*(worker() for _ in range(total_reqs)))
        elapsed = time.perf_counter() - t_start

        concurrent_latencies.sort()
        rps = total_reqs / elapsed
        ok_count = sum(1 for s in statuses if s == 200)
        conc_p50 = statistics.median(concurrent_latencies)
        conc_p95 = percentile(concurrent_latencies, 0.95)
        conc_p99 = percentile(concurrent_latencies, 0.99)

        await cache.flushall()
        settings.RATE_LIMIT_REQUESTS = 60
        burst_statuses = await asyncio.gather(
            *(
                client.post("/v1/proxy/completions", headers=AUTH_HEADERS, json=payload)
                for _ in range(100)
            )
        )
        allowed = sum(1 for s in burst_statuses if s.status_code == 200)
        throttled = sum(1 for s in burst_statuses if s.status_code == 429)

    app.dependency_overrides.clear()
    await mock_http.aclose()
    await cache.aclose()

    print(f"\nBackend: {backend_label}")
    print(f"1. Cache MISS latency:       {miss_ms:.2f} ms (simulated 150ms upstream)")
    print(f"   Cache HIT latency:        p50={hit_p50:.2f} ms | p95={hit_p95:.2f} ms ({speedup:.1f}x faster)")
    print(f"2. Concurrent Throughput:    {rps:.1f} RPS ({ok_count}/{total_reqs} 200 OK @ {concurrency} concurrency)")
    print(f"   Concurrent Latency:       p50={conc_p50:.2f} ms | p95={conc_p95:.2f} ms | p99={conc_p99:.2f} ms")
    print(f"3. Rate-Limit Burst (100x):  {allowed} allowed (200) | {throttled} blocked (429) [quota=60]\n")


if __name__ == "__main__":
    asyncio.run(run_benchmarks())