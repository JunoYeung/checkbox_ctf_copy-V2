from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    # Redis configuration with defaults
    redis_host: str = Field(default="localhost", env="REDIS_HOST")
    redis_port: int = Field(default=6379, env="REDIS_PORT")
    redis_db: int = Field(default=0, env="REDIS_DB")
    redis_password: str | None = Field(default=None, env="REDIS_PASSWORD")
    redis_pool_size: int = Field(default=20, env="REDIS_POOL_SIZE")
    redis_timeout: int = Field(default=120, env="REDIS_TIMEOUT")
    redis_ttl_days: int = Field(default=60, env="REDIS_TTL_DAYS")

    # Google Cloud Storage configuration
    gcs_bucket_name: str | None = Field(default=None, env="GCS_BUCKET_NAME")
    gcs_project_id: str | None = Field(default=None, env="GCS_PROJECT_ID")

    # Document AI configuration
    documentai_project_id: str = Field(default="", env="DOCUMENTAI_PROJECT_ID")
    documentai_location: str = Field(default="us", env="DOCUMENTAI_LOCATION")
    documentai_processor_id: str = Field(default="", env="DOCUMENTAI_PROCESSOR_ID")
    documentai_processor_version: str = Field(default="", env="DOCUMENTAI_PROCESSOR_VERSION")

    # Gemini configuration
    gemini_project_id: str | None = Field(default=None, env="GOOGLE_CLOUD_PROJECT")
    gemini_location: str = Field(default="us-central1", env="GOOGLE_CLOUD_LOCATION")

    # Service configuration
    service_host: str = Field(default="0.0.0.0", env="SERVICE_HOST")
    service_port: int = Field(default=8000, env="SERVICE_PORT")

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    @property
    def redis_url(self) -> str:
        auth = f":{self.redis_password}@" if self.redis_password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/{self.redis_db}"

    @property
    def redis_ttl_seconds(self) -> int:
        """Convert TTL days to seconds."""
        return self.redis_ttl_days * 24 * 60 * 60


settings = Config()

