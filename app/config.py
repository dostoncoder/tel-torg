from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    database_url: str = "sqlite:///./teltorg.db"
    secret_key: str = "change-me"
    admin_username: str = "admin"
    admin_password: str = "ChangeMe123!"
    telegram_bot_token: str = ""
    app_name: str = "Tel Torg"
    devsms_enabled: bool = False
    devsms_api_token: str = ""
    devsms_sender: str = ""
    devsms_message: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
