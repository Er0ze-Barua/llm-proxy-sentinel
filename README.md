# LLM Proxy Sentinel

A high-performance FastAPI edge gateway for routing requests to external LLM providers with bearer token authentication, Redis sliding-window rate limiting, SHA-256 prompt caching, persistent HTTPX connection pooling, and real-time SSE token streaming.

## Architecture & Request Flow

```text
Client Request
       │
       ▼
Bearer Token Validation (401 on invalid/missing token)
       │
       ▼
Redis Sliding-Window Rate Limiter (Sorted Set ZSET -> 429 + Retry-After)
       │
       ├──► POST /v1/proxy/completions ──► SHA-256 Redis Cache Lookup (X-Cache: HIT/MISS)
       │                                           │ (on MISS)
       └──► POST /v1/proxy/stream ─────────────────┴──► Shared httpx.AsyncClient Pool
                                                               │
                                                               ▼
                                                 Pre-Stream Status Validation
                                                               │
                                                               ▼
                                                JSON / SSE Stream + Background Metrics
```

## Key Engineering Highlights

* **Sliding-Window Rate Limiting:** Enforces per-token request quotas using Redis sorted sets (`ZREMRANGEBYSCORE`, `ZCARD`, `ZADD`) protected against concurrent burst races, injecting `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `Retry-After` headers across both JSON and streaming responses via HTTP middleware.
* **SHA-256 Prompt Caching:** Canonicalizes `(model, prompt, temperature)` payloads for non-streaming completions and serves repeated queries directly from Redis (`X-Cache: HIT`) with configurable TTL.
* **Persistent Connection Pooling:** Initializes a single shared `httpx.AsyncClient` (with upstream `Authorization` headers) and `redis.asyncio` client during FastAPI's `lifespan` cycle to eliminate per-request TCP/TLS handshake overhead.
* **Pre-Stream Error Validation:** Inspects upstream HTTP status codes before opening an `EventSource` response stream, converting provider failures or transport drops into clean `502`/`5xx` JSON errors rather than broken streams.
* **Fail-Open Auxiliary Resilience:** Catches transient `RedisError` exceptions in rate-limit and cache paths so an auxiliary cache outage never blocks live gateway traffic.

## Benchmarks

Measured via `scripts/benchmark.py` across the full FastAPI ASGI middleware and dependency pipeline against a simulated 150 ms upstream LLM provider:

| Benchmark Scenario | Metric | Result |
| :--- | :--- | :--- |
| **Cold Cache (`X-Cache: MISS`)** | End-to-End Latency | `409.44 ms` |
| **Warm Cache (`X-Cache: HIT`)** | p50 / p95 Latency | `10.11 ms` / `14.79 ms` (**40.5x faster**) |
| **Concurrent Load (500 reqs @ 50 workers)** | Throughput & Reliability | **`128.5 RPS`** (`500/500` `200 OK`, 0% errors) |
| **Sliding-Window Burst (100 simultaneous, quota=60)** | Quota Enforcement | **`60` allowed (`200`) / `40` throttled (`429`)** |

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **API Framework** | FastAPI + Uvicorn (ASGI) |
| **Upstream HTTP Client** | HTTPX (`AsyncClient` connection pool) |
| **Rate Limiting & Cache** | Redis (`redis.asyncio`) |
| **Configuration** | Pydantic Settings |
| **Testing & Benchmarking** | Pytest, `pytest-asyncio`, `httpx.MockTransport`, `fakeredis` |
| **Packaging & Runtime** | `uv`, Python 3.12, Docker Compose |

## Project Structure

```text
llm-proxy-sentinel/
├── app/
│   ├── routers/
│   │   └── proxy.py        # /v1/proxy/completions & /v1/proxy/stream endpoints
│   ├── config.py           # Pydantic BaseSettings environment configuration
│   ├── dependencies.py     # HTTPX/Redis lifespan managers, bearer auth, rate limiter
│   ├── exceptions.py       # Centralized upstream API exception handlers
│   └── main.py             # FastAPI app entrypoint, lifespan hooks, rate-limit middleware
├── scripts/
│   └── benchmark.py        # Async latency, throughput, and rate-limit burst benchmark
├── tests/
│   ├── conftest.py         # MockTransport & FakeAsyncRedis test fixtures
│   └── test_gateway.py     # Offline async tests for auth, cache, rate limits, streaming
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── pyproject.toml
├── uv.lock
└── README.md
```

## API Endpoints

| Method | Path | Description | Key Response Headers |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Reports gateway operational status, upstream target, and Redis connectivity. | — |
| `POST` | `/v1/proxy/completions` | Non-streaming chat completion with SHA-256 Redis response caching. | `X-Cache`, `X-RateLimit-Limit`, `X-RateLimit-Remaining` |
| `POST` | `/v1/proxy/stream` | Real-time Server-Sent Events (`text/event-stream`) token proxy. | `X-RateLimit-Limit`, `X-RateLimit-Remaining` |

## Quickstart

### 1. Run with Docker Compose (Recommended)
```bash
cp .env.example .env
docker compose up --build
```
The gateway runs at `http://localhost:8000` (interactive OpenAPI docs at `http://localhost:8000/docs`).

### 2. Run Locally with `uv`
```bash
uv sync
cp .env.example .env
uv run uvicorn app.main:app --reload
```

### 3. Example Request
```bash
curl -X POST http://localhost:8000/v1/proxy/completions \
  -H "Authorization: Bearer your-secure-gateway-token" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "meta-llama/Llama-3-8b-chat-hf",
    "prompt": "Explain sliding-window rate limiting in two sentences.",
    "temperature": 0.2
  }'
```

### 4. Run Tests & Benchmarks
Uses `httpx.MockTransport` and `fakeredis` when a local Redis instance is unavailable—no external API keys required:
```bash
uv run pytest -v
uv run python -m scripts.benchmark
```

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `API_BEARER_TOKEN` | `fallback-token` | Gateway bearer token required from clients. |
| `LLM_API_BASE_URL` | `https://api.together.xyz/v1` | Upstream OpenAI-compatible provider base URL. |
| `LLM_API_KEY` | `mock-key` | Upstream provider API key injected server-side. |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis connection URI. |
| `RATE_LIMIT_REQUESTS` | `20` | Maximum requests allowed per sliding window. |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Sliding rate-limit window duration in seconds. |
| `CACHE_TTL_SECONDS` | `300` | TTL in seconds for cached completion responses. |
