from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]

class Settings(BaseSettings):

    DATABASE_URL: str
    SECRET_KEY: str = Field(min_length=32, repr=False)
    WS_ALLOWED_ORIGINS: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    ASR_PROVIDER: Literal["whisper", "gigaam"] = "whisper"
    ASR_GIGAAM_PORT: int = Field(default=8766, ge=1024, le=65535)
    ASR_MODEL_PATH: Path | None = None
    ASR_WINDOW_MS: int = Field(default=8000, ge=1000, le=10000)
    ASR_END_SILENCE_MS: int = Field(default=650, ge=300, le=1500)
    ASR_TIMEOUT_SECONDS: int = Field(default=45, ge=5, le=120)
    ASR_DEVICE: str = "cpu"
    ASR_COMPUTE_TYPE: str = "int8"
    ASR_BEAM_SIZE: int = Field(default=5, ge=1, le=10)
    ASR_PREVIEW_ENABLED: bool | None = None
    ASR_QUEUE_CAPACITY: int = Field(default=240, ge=32, le=480)
    ASR_HOTWORDS: str | None = Field(default=None, max_length=500)
    AI_E5_MODEL_PATH: Path | None = None
    AI_OLLAMA_URL: str = "http://127.0.0.1:11434"
    AI_OLLAMA_MODEL: str = "qwen2.5:3b-instruct"
    AI_ANALYSIS_TIMEOUT_SECONDS: int = Field(default=30, ge=5, le=120)
    AI_APPROVED_PRIORITY_VERSIONS: dict[str, str] = Field(default_factory=dict)
    DASHBOARD_AGGREGATION_ENABLED: bool = False
    DEMO_STRESS_DISPATCHER_IDS: list[UUID] = Field(default_factory=list, max_length=32)
    DEMO_STRESS_INTERVAL_SECONDS: int = Field(default=60, ge=15, le=300)
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60, gt=0, le=60)

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret(cls, value: str) -> str:
        if value == "dev-only-change-this-secret-before-shared-use":
            raise ValueError("Generate your own random JWT secret")
        return value

    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        hide_input_in_errors=True,
        extra="ignore",  # .env also contains local PostgreSQL settings
    )

settings = Settings()
