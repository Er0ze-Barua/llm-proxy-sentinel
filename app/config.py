from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    API_BEARER_TOKEN: str = "fallback-token"
    LLM_API_BASE_URL: str = "https://api.github.com"
    LLM_API_KEY: str = "mock-key"
    REDIS_URL:str = "redis://localhost:6379/0"
    RATE_LIMIT_REQUESTS:int = 20
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    CACHE_TTL_SECONDS: int = 300

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
        )

settings = Settings()