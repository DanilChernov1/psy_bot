"""
Точка входа приложения.

Запуск:
    python main.py
"""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

import config
from database import init_db
from handlers import (
    client_callbacks_router,
    clients_router,
    common_router,
    schedules_router,
    sessions_router,
)
from services import NotificationScheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


async def main() -> None:
    # Инициализация БД (создание таблиц при первом запуске)
    await init_db()
    logger.info("База данных инициализирована")

    bot = Bot(
        token=config.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    # FSM-хранилище в памяти (для продакшена можно заменить на Redis)
    dp = Dispatcher(storage=MemoryStorage())

    # Подключение роутеров.
    # Порядок важен: client_callbacks идёт первым, чтобы клиентские
    # callback-кнопки не перехватывались AdminMiddleware.
    dp.include_router(common_router)
    dp.include_router(client_callbacks_router)
    dp.include_router(clients_router)
    dp.include_router(sessions_router)
    dp.include_router(schedules_router)

    # Запуск планировщика уведомлений
    scheduler = NotificationScheduler(bot)
    scheduler.start()

    logger.info(
        "Бот запущен. Администраторы: %s",
        ", ".join(f"@{u}" for u in config.ADMIN_USERNAMES),
    )

    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.stop()
        await bot.session.close()
        logger.info("Бот остановлен")


if __name__ == "__main__":
    asyncio.run(main())
