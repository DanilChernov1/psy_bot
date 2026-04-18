import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import config
from .models import Base

logger = logging.getLogger(__name__)

engine = create_async_engine(config.DATABASE_URL, echo=False)
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)

# Список миграций: (описание, SQL)
# Каждый ALTER TABLE безопасен — обёрнут в try/except на случай если колонка уже есть
_MIGRATIONS = [
    (
        "clients: добавить telegram_username",
        "ALTER TABLE clients ADD COLUMN telegram_username VARCHAR(64) UNIQUE",
    ),
    (
        "admin_users: создать таблицу",
        """CREATE TABLE IF NOT EXISTS admin_users (
            username VARCHAR(64) PRIMARY KEY,
            chat_id INTEGER NOT NULL UNIQUE,
            registered_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
    ),
    (
        "sessions: раздельные флаги 24h по каналам",
        "ALTER TABLE sessions ADD COLUMN notified_24h_tg BOOLEAN NOT NULL DEFAULT 0",
    ),
    (
        "sessions: раздельные флаги 24h по каналам (vk)",
        "ALTER TABLE sessions ADD COLUMN notified_24h_vk BOOLEAN NOT NULL DEFAULT 0",
    ),
    (
        "sessions: перенести notified_24h в новые флаги",
        "UPDATE sessions SET notified_24h_tg = notified_24h, notified_24h_vk = notified_24h WHERE notified_24h = 1",
    ),
    (
        "schedules: создать таблицу расписаний",
        """CREATE TABLE IF NOT EXISTS schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
            day_of_week INTEGER NOT NULL,
            session_time VARCHAR(5) NOT NULL,
            duration_minutes INTEGER NOT NULL DEFAULT 50,
            is_active BOOLEAN NOT NULL DEFAULT 1,
            notes TEXT,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
    ),
    (
        "sessions: добавить schedule_id",
        "ALTER TABLE sessions ADD COLUMN schedule_id INTEGER REFERENCES schedules(id) ON DELETE SET NULL",
    ),
]


async def init_db() -> None:
    async with engine.begin() as conn:
        # Создаём все таблицы (новые установки)
        await conn.run_sync(Base.metadata.create_all)

        # Применяем миграции для существующих БД
        for description, sql in _MIGRATIONS:
            try:
                await conn.execute(text(sql))
                logger.info("Миграция применена: %s", description)
            except Exception:
                # Колонка/таблица уже существует — пропускаем
                pass


async def get_session() -> AsyncSession:
    async with async_session_factory() as session:
        yield session
