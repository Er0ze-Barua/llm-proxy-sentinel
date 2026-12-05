from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from redis.exceptions import RedisError

from app.config import settings
from app.dependencies import client_manager, redis_manager
from app.exceptions import ExternalAPIException, external_api_exception_handler
from app.routers import proxy


@asynccontextmanager
async def lifespan(app: FastAPI):
    await client_manager.start()
    await redis_manager.start()
    yield
    await redis_manager.stop()
    await client_manager.stop()


app = FastAPI(title="LLM Proxy Sentinel", lifespan=lifespan)


@app.middleware("http")
async def inject_rate_limit_headers(request: Request, call_next):
    response = await call_next(request)
    for header, value in getattr(request.state, "rate_limit_headers", {}).items():
        response.headers[header] = value
    return response


app.add_exception_handler(ExternalAPIException, external_api_exception_handler)
app.include_router(proxy.router)


@app.get("/health")
async def health_check():
    redis_status = "disconnected"
    if redis_manager.client is not None:
        try:
            await redis_manager.client.ping()
            redis_status = "connected"
        except RedisError:
            redis_status = "degraded"

    return {
        "status": "operational",
        "target_upstream": settings.LLM_API_BASE_URL,
        "redis": redis_status,
    }