import hashlib
import json

import httpx
import redis.asyncio as redis
from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

from app.config import settings
from app.dependencies import get_http_client, get_redis_client, rate_limit_guard, verify_token
from app.exceptions import ExternalAPIException

router = APIRouter(
    prefix="/v1/proxy",
    tags=["Proxy Layer"],
    dependencies=[Depends(verify_token), Depends(rate_limit_guard)],
)


class PromptRequest(BaseModel):
    model: str = Field(default="meta-llama/Llama-3-8b-chat-hf")
    prompt: str
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)


def _build_cache_key(payload: PromptRequest) -> str:
    canonical = json.dumps(
        {
            "model": payload.model,
            "prompt": payload.prompt,
            "temperature": payload.temperature,
        },
        sort_keys=True,
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"llm_cache:{digest}"


async def track_metrics(model: str, mode: str, cache_status: str = "BYPASS"):
    print(f"[METRICS LOG] mode={mode} model={model} cache={cache_status}")


@router.post("/completions")
async def proxy_completion_llm(
    payload: PromptRequest,
    background_tasks: BackgroundTasks,
    client: httpx.AsyncClient = Depends(get_http_client),
    cache: redis.Redis | None = Depends(get_redis_client),
):
    cache_key = _build_cache_key(payload)

    if cache is not None:
        try:
            cached_body = await cache.get(cache_key)
            if cached_body is not None:
                background_tasks.add_task(track_metrics, payload.model, "sync", "HIT")
                return JSONResponse(
                    content=json.loads(cached_body),
                    headers={"X-Cache": "HIT"},
                )
        except RedisError:
            pass

    try:
        upstream_resp = await client.post(
            "/chat/completions",
            json={
                "model": payload.model,
                "messages": [{"role": "user", "content": payload.prompt}],
                "temperature": payload.temperature,
                "stream": False,
            },
        )
    except httpx.HTTPError as exc:
        raise ExternalAPIException(
            status_code=502,
            message=f"Network transport failure: {str(exc)}",
        )

    if upstream_resp.status_code != 200:
        raise ExternalAPIException(
            status_code=upstream_resp.status_code,
            message="Upstream API service failure",
        )

    data = upstream_resp.json()

    if cache is not None:
        try:
            await cache.set(cache_key, json.dumps(data), ex=settings.CACHE_TTL_SECONDS)
        except RedisError:
            pass

    background_tasks.add_task(track_metrics, payload.model, "sync", "MISS")
    return JSONResponse(content=data, headers={"X-Cache": "MISS"})


@router.post("/stream")
async def proxy_stream_llm(
    payload: PromptRequest,
    background_tasks: BackgroundTasks,
    client: httpx.AsyncClient = Depends(get_http_client),
):
    background_tasks.add_task(track_metrics, payload.model, "stream", "BYPASS")

    try:
        response_stream = await client.send(
            client.build_request(
                "POST",
                "/chat/completions",
                json={
                    "model": payload.model,
                    "messages": [{"role": "user", "content": payload.prompt}],
                    "temperature": payload.temperature,
                    "stream": True,
                },
            ),
            stream=True,
        )

        if response_stream.status_code != 200:
            await response_stream.aclose()
            raise ExternalAPIException(
                status_code=response_stream.status_code,
                message="Upstream API service failure",
            )

    except httpx.HTTPError as exc:
        raise ExternalAPIException(
            status_code=502,
            message=f"Network transport failure: {str(exc)}",
        )

    async def token_generator():
        try:
            async for line in response_stream.aiter_lines():
                if line:
                    yield f"{line}\n\n"
        finally:
            await response_stream.aclose()

    return StreamingResponse(token_generator(), media_type="text/event-stream")