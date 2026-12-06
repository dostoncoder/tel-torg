from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./teltorg.db"
    secret_key: str = "development-only-secret-key-change-before-deploy"
    admin_username: str = "admin"
    admin_password: str = "ChangeMe123!"
    telegram_bot_token: str = ""
    admin_telegram_ids: str = ""
    app_name: str = "Tel Torg"
    environment: str = "development"
    web_app_url: str = ""
    webhook_secret: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_production_settings(self):
        if self.environment.lower() == "production":
            if len(self.secret_key) < 32 or self.secret_key.startswith("development-only"):
                raise ValueError("Production uchun SECRET_KEY kamida 32 belgili maxfiy qiymat bo‘lishi kerak.")
            if self.admin_password == "ChangeMe123!" or len(self.admin_password) < 12:
                raise ValueError("Production uchun ADMIN_PASSWORD kamida 12 belgili va demo paroldan farqli bo‘lishi kerak.")
            if not self.database_url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
                raise ValueError("Production muhitida PostgreSQL DATABASE_URL talab qilinadi.")
        return self


settings = Settings()
