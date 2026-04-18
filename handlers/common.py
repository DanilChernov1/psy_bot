"""
Общие команды: /start, /help, /myid.
/start <code> — клиент привязывает свой Telegram-аккаунт к записи в базе.
При первом /start администратора его chat_id сохраняется в БД для рассылки уведомлений.
"""
import logging

from aiogram import Router
from aiogram.filters import Command, CommandStart
from aiogram.types import Message

import config
from database import async_session_factory
from database.repository import AdminUserRepository, ClientRepository
from keyboards import get_admin_main_keyboard

logger = logging.getLogger(__name__)
router = Router()


def _is_admin(user) -> bool:
    return (user.username or "").lower() in config.ADMIN_USERNAMES


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    user = message.from_user
    args = message.text.split(maxsplit=1)[1] if " " in message.text else ""

    # Автопривязка по @username: если психолог добавил клиента по нику —
    # при первом /start chat_id проставляется автоматически, без кода
    if user.username:
        async with async_session_factory() as db:
            repo = ClientRepository(db)
            client = await repo.get_by_telegram_username(user.username)
            if client and client.telegram_id is None:
                await repo.update(client.id, telegram_id=user.id)
                logger.info(
                    "Автопривязка: @%s → клиент #%d %s",
                    user.username, client.id, client.name,
                )
                if not _is_admin(user):
                    await message.answer(
                        f"✅ Ваш Telegram привязан к записи клиента <b>{client.name}</b>.\n"
                        "Теперь вы будете получать напоминания о сеансах.",
                        parse_mode="HTML",
                    )
                    return

    # Администратор — сохраняем chat_id для последующей отправки уведомлений
    if _is_admin(user):
        async with async_session_factory() as db:
            admin_repo = AdminUserRepository(db)
            await admin_repo.upsert(user.username, user.id)

        await message.answer(
            f"👋 Добро пожаловать, @{user.username}!\n\n"
            "Команды:\n"
            "/clients — список клиентов\n"
            "/sessions — ближайшие сеансы\n"
            "/add_client — добавить клиента\n"
            "/add_session — добавить сеанс\n"
            "/help — помощь",
            reply_markup=get_admin_main_keyboard(),
        )
        return

    # Обычный пользователь
    await message.answer(
        "👋 Привет!\n\n"
        "Этот бот отправляет напоминания о сеансах психолога.\n"
        "Если вы клиент — попросите психолога выслать вам ссылку для привязки аккаунта.",
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    if not _is_admin(message.from_user):
        await message.answer(
            "ℹ️ Этот бот отправляет напоминания о сеансах.\n"
            "Если вы клиент — попросите психолога выслать ссылку-приглашение."
        )
        return

    await message.answer(
        "<b>Команды администратора:</b>\n\n"
        "👥 <b>Клиенты</b>\n"
        "/clients — список всех клиентов\n"
        "/add_client — добавить нового клиента\n\n"
        "📅 <b>Сеансы</b>\n"
        "/sessions — ближайшие сеансы\n"
        "/add_session — запланировать сеанс\n\n"
        "<i>Уведомления отправляются автоматически:\n"
        "• За 24 часа — клиенту (с кнопками подтверждения)\n"
        "• За 15 минут — вам (по каждому сеансу)</i>",
        parse_mode="HTML",
        reply_markup=get_admin_main_keyboard(),
    )


@router.message(Command("myid"))
async def cmd_myid(message: Message) -> None:
    user = message.from_user
    username = f"@{user.username}" if user.username else "не задан"
    await message.answer(
        f"🆔 Ваш Telegram ID: <code>{user.id}</code>\n"
        f"👤 Username: {username}",
        parse_mode="HTML",
    )
