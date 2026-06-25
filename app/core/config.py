from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = Field(default="memory-wiki", alias="APP_NAME")
    app_env: str = Field(default="local", alias="APP_ENV")
    app_host: str = Field(default="0.0.0.0", alias="APP_HOST")
    app_port: int = Field(default=8000, alias="APP_PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    database_url: str = Field(alias="DATABASE_URL")
    redis_url: str = Field(alias="REDIS_URL")
    minio_endpoint: str = Field(alias="MINIO_ENDPOINT")
    minio_access_key: str = Field(alias="MINIO_ACCESS_KEY")
    minio_secret_key: str = Field(alias="MINIO_SECRET_KEY")
    minio_secure: bool = Field(default=False, alias="MINIO_SECURE")
    minio_bucket: str = Field(alias="MINIO_BUCKET")
    openai_api_key: str = Field(alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-5.5", alias="OPENAI_MODEL")
    openai_reasoning_effort: str = Field(default="medium", alias="OPENAI_REASONING_EFFORT")
    openai_timeout_seconds: int = Field(default=60, alias="OPENAI_TIMEOUT_SECONDS")
    openai_max_tool_rounds: int = Field(default=6, alias="OPENAI_MAX_TOOL_ROUNDS")
    openai_max_tool_calls: int = Field(default=8, alias="OPENAI_MAX_TOOL_CALLS")
    worker_max_retries: int = Field(default=5, alias="WORKER_MAX_RETRIES")
    worker_retry_backoff_seconds: int = Field(default=5, alias="WORKER_RETRY_BACKOFF_SECONDS")
    worker_lock_timeout_seconds: int = Field(default=30, alias="WORKER_LOCK_TIMEOUT_SECONDS")
    grep_max_concurrency: int = Field(default=10, alias="GREP_MAX_CONCURRENCY")
    api_request_timeout_seconds: int = Field(default=30, alias="API_REQUEST_TIMEOUT_SECONDS")

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
