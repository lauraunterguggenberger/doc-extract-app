from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://docextract:devpassword@postgres:5432/docextract"
    redis_url: str = "redis://redis:6379/0"
    s3_endpoint: str = "http://minio:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket: str = "doc-extract-uploads"
    s3_region: str = "us-east-1"
    api_key_salt: str = "change-me"
    api_log_level: str = "info"
    job_queue_key: str = "doc-extract:jobs"


settings = Settings()
