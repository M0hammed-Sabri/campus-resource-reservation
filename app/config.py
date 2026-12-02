from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables or defaults."""

    app_name: str = "Campus Resource Reservation & Check-In API"
    database_url: str = "sqlite:///./campus_reserve.db"

    jwt_secret_key: str = "change-me-in-production-campus-reserve-secret"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24

    check_in_early_minutes: int = 15
    no_show_grace_minutes: int = 15
    strike_threshold: int = 3
    restriction_days: int = 7
    enable_dev_tools: bool = True

    cors_origins: list[str] = ["*"]

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
