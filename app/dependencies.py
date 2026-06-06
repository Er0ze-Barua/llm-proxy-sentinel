import httpx
from app.config import settings
from fastapi import Security, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

class HTTPXClientManager:
    def __init__(self):
        self.client: httpx.AsyncClient = None

    async def start(self):
        self.client = httpx.AsyncClient(
            base_url = settings.LLM_API_BASE_URL,
            timeout = 30.0
        )

    async def stop(self):
        if self.client:
            await self.client.aclose()

client_manager = HTTPXClientManager()

def get_http_client() -> httpx.AsyncClient:
    return client_manager.client

security = HTTPBearer()

def verify_token(credentials: HTTPAuthorizationCredentials = Security(security)):
    if credentials.credentials != settings.API_BEARER_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or mising Gateway Token"
        )
    return credentials.credentials