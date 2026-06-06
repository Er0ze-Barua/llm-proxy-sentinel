from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    API_BEARER_TOKEN: str = "fallback-token"
    LLM_API_BASE_URL: str = "https://api.github.com"
    LLM_API_KEY: str = "mock-key"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

settings = Settings()