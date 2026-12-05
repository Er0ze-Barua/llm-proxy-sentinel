from starlette.status import HTTP_417_EXPECTATION_FAILED
import hashlib
import math
import time
from uuid import uuid4

import httpx
import redis.asyncio as redis
from fastapi import Depends , HTTPException , Response,Security ,status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.exceptions import RedisError

from app.config import settings

class HTTPXClientManager:
    def __init__(self):
        self.client:httpx.AsyncClient | None = None

    async def start(self):
        self.client = httpx.AsyncClient(
            base_url=settings.LLM_API_BASE_URL,
            headers={"Authorization":f"Bearer {settings.LLM_API_KEY}"},
            timeout=30.0,
        )

    async def stop(self):
        if self.client:
            await self.client.aclose()

class RedisClientManager:
    def __init__(self):
        self.client: redis.Redis | None = None

    async def start(self):
        self.client = redis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_response = True,
        )
    async def stop(self):
        if self.client:
            await self.client.aclose()

client_manager = HTTPXClientManager()
redis_manager = RedisClientManager()

def get_http_client()-> httpx.AsyncClient:
    return client_manager.client
def get_redis_client()->redis.Redis | None:
    return redis_manager.client

security = HTTPBearer()

def verify_token(credentials: HTTPAuthorizationCredentials = Security(security)) -> str:
    if credentials.credentials != settings.API_BEARER_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing Gateway Token",
        )
    return credentials.credentials


async def rate_limit_guard(
    response: Response,
    token: str = Depends(verify_token),
    cache: redis.Redis | None = Depends(get_redis_client),
) -> None:
    if cache is None:
        return

    limit = settings.RATE_LIMIT_REQUESTS
    window_ms = settings.RATE_LIMIT_WINDOW_SECONDS * 1000
    now_ms = int(time.time() * 1000)
    token_digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
    key = f"ratelimit:{token_digest}"
    member = f"{now_ms}:{uuid4().hex}"

    try:
        async with cache.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(key, 0, now_ms - window_ms)
            pipe.zcard(key)
            pipe.zadd(key, {member: now_ms})
            pipe.pexpire(key, window_ms)
            _, current_count, _, _ = await pipe.execute()

        if current_count >= limit:
            await cache.zrem(key, member)
            oldest = await cache.zrange(key, 0, 0, withscores=True)
            retry_after = (
                max(1, math.ceil(((oldest[0][1] + window_ms) - now_ms) / 1000))
                if oldest
                else settings.RATE_LIMIT_WINDOW_SECONDS
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded",
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                },
            )

        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, limit - current_count - 1))
    except HTTPException:
        raise
    except RedisError:
        return