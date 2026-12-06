from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import settings

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

class Base(DeclarativeBase):
    pass

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def migrate_telegram_id_column():
    """Widen Telegram user IDs to BIGINT on existing PostgreSQL databases."""
    if engine.dialect.name != "postgresql":
        return
    inspector = inspect(engine)
    if not inspector.has_table("bot_users"):
        return
    column = next((c for c in inspector.get_columns("bot_users") if c["name"] == "telegram_id"), None)
    if column is not None and getattr(column["type"], "python_type", None) is int and getattr(column["type"], "precision", None) is None:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE bot_users ALTER COLUMN telegram_id TYPE BIGINT USING telegram_id::BIGINT"))
