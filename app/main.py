from fastapi import FastAPI
from app.config import settings
from redis.exceptions import RedisError
from contextlib import asynccontextmanager
from app.dependencies import client_manager,redis_manager
from app.exceptions import ExternalAPIException, external_api_exception_handler
from app.routers import proxy

@asynccontextmanager
async def lifespan(app: FastAPI):
    await client_manager.start()
    await redis_manager.start()
    print("Application startup:HTTP client pool initialized")
    yield
    await redis_manager.stop()
    await client_manager.stop()
    print("Application shutdown:Http client pool closed")

app = FastAPI(title="LLM proxy sentinel", lifespan = lifespan)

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