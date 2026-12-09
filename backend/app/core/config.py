from functools import lru_cache
from urllib.parse import quote

from pydantic import PositiveInt, SecretStr, computed_field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    # Database connection parameters
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "dorm_laundry"
    DB_ECHO: bool = False

    BOOKING_MIN_DURATION_MINUTES: int = 30
    BOOKING_MAX_DURATION_MINUTES: int = 180
    BOOKING_MAX_FUTURE_DAYS: int = 14
    BOOKING_MAX_FUTURE_PER_USER: int = 3
    WASHER_SENSOR_STALE_AFTER_SECONDS: PositiveInt = 300
    ESP_API_KEY: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def validate_booking_duration_limits(self) -> "Settings":
        if self.BOOKING_MIN_DURATION_MINUTES < 1:
            raise ValueError("BOOKING_MIN_DURATION_MINUTES must be positive")
        if self.BOOKING_MAX_DURATION_MINUTES < self.BOOKING_MIN_DURATION_MINUTES:
            raise ValueError("Maximum booking duration must not be less than the minimum")
        if self.BOOKING_MAX_FUTURE_DAYS < 0:
            raise ValueError("BOOKING_MAX_FUTURE_DAYS must not be negative")
        if self.BOOKING_MAX_FUTURE_PER_USER < 1:
            raise ValueError("BOOKING_MAX_FUTURE_PER_USER must be positive")
        return self

    @computed_field
    @property
    def DATABASE_URL(self) -> str:
        user = quote(self.POSTGRES_USER, safe="")
        password = quote(self.POSTGRES_PASSWORD, safe="")
        return (
            f"postgresql+psycopg://{user}:{password}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    # JWT Authentication
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # Telegram Bot Service Authentication
    BOT_SERVICE_SECRET: str

    @field_validator("JWT_SECRET_KEY", "BOT_SERVICE_SECRET")
    @classmethod
    def validate_secret(cls, value: str) -> str:
        if not value.strip() or value in {
            "generate_random_hex_key_here",
            "generate_strong_bot_secret_here",
        }:
            raise ValueError("Set a generated secret in the environment")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings.model_validate({})
