from decimal import Decimal
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str = (
        "postgresql+asyncpg://sim_researcher:sim_local_only_password"
        "@localhost:5432/behavioral_sandbox"
    )
    REDIS_URL: str = "redis://localhost:6379/0"
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    DEFAULT_RNG_MODE: str = "CSPRNG"
    DEFAULT_RAKE_RATE: Decimal = Decimal("0.02")
    ROUND_DURATION_SEC: int = 60
    OPEN_PHASE_END_SEC: int = 50
    LOCKED_PHASE_END_SEC: int = 55
    STARTING_SIM_TOKENS: Decimal = Decimal("10000.000000")

    LAYA_BASE_URL: str = "http://laya-serve:8000"
    MIROFISH_API_URL: str = "http://mirofish:5001"
    LLM_BASE_URL: str = ""
    LLM_MODEL_NAME: str = "Qwen/Qwen2.5-3B-Instruct"
    LLM_API_KEY: str = "local-no-key-needed"

    @property
    def async_database_url(self) -> str:
        url = self.DATABASE_URL
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+asyncpg://", 1)
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


settings = Settings()
