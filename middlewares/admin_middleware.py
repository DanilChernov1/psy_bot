from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

import config


def _is_admin(user) -> bool:
    if user is None:
        return False
    username = (user.username or "").lower()
    return username in config.ADMIN_USERNAMES


class AdminMiddleware(BaseMiddleware):
    """
    Пропускает обработчики только для администраторов.
    Проверка ведётся по @username из config.ADMIN_USERNAMES.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = None

        if isinstance(event, Message):
            user = event.from_user
        elif isinstance(event, CallbackQuery):
            user = event.from_user

        if not _is_admin(user):
            if isinstance(event, Message):
                await event.answer(
                    "⛔️ У вас нет доступа к этой команде.\n\n"
                    "Если вы клиент — воспользуйтесь ссылкой-приглашением от психолога."
                )
            elif isinstance(event, CallbackQuery):
                await event.answer("⛔️ Нет доступа.", show_alert=True)
            return

        return await handler(event, data)
