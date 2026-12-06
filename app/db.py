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
    """PostgreSQL bot_users.telegram_id ustunini har ishga tushishda BIGINT ekanini ta'minlaydi."""
    if engine.dialect.name != "postgresql":
        return

    inspector = inspect(engine)
    if not inspector.has_table("bot_users"):
        return

    columns = {c["name"]: c for c in inspector.get_columns("bot_users")}
    column = columns.get("telegram_id")
    if column is None:
        raise RuntimeError("bot_users.telegram_id ustuni topilmadi")

    # Eski bazalarda ustun INTEGER bo'lib qolgan bo'lishi mumkin.
    # ALTER TYPE BIGINT idempotent: ustun allaqachon BIGINT bo'lsa ham xavfsiz.
    with engine.begin() as connection:
        connection.execute(text(
            "ALTER TABLE bot_users ALTER COLUMN telegram_id TYPE BIGINT "
            "USING telegram_id::BIGINT"
        ))

    verified = {c["name"]: c for c in inspect(engine).get_columns("bot_users")}
    actual_type = str(verified["telegram_id"]["type"]).upper()
    if "BIGINT" not in actual_type:
        raise RuntimeError(
            f"telegram_id ustuni BIGINT ga o'tmadi; hozirgi turi: {actual_type}"
        )
    print("DB migration OK: bot_users.telegram_id = BIGINT", flush=True)


def migrate_partner_notification_column():
    if engine.dialect.name != "postgresql":
        return
    inspector = inspect(engine)
    if not inspector.has_table("partners"):
        return
    columns = {c["name"] for c in inspector.get_columns("partners")}
    if "notification_chat_id" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE partners ADD COLUMN notification_chat_id VARCHAR(80) NOT NULL DEFAULT ''"))
    print("DB migration OK: partners.notification_chat_id", flush=True)
