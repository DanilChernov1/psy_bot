"""
Сервис отправки уведомлений клиентам и администраторам.

Логика:
  - За 24 часа: клиент получает напоминание с кнопками «Подтвердить» / «Отменить».
    Для Telegram — inline-кнопки. Для VK — текстовое сообщение (кнопки VK требуют
    отдельного Callback-сервера, поэтому в VK просим ответить сообщением).
  - За 15 минут: администратор получает сводку по каждому сеансу.
"""
import logging
from datetime import datetime

import pytz
from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramBadRequest

import config
from database import async_session_factory
from database.models import NotificationChannel, Session
from database.repository import AdminUserRepository
from keyboards import get_session_confirmation_keyboard
from .vk import VkService

logger = logging.getLogger(__name__)
TZ = pytz.timezone(config.TIMEZONE)


def _local_str(utc_dt: datetime) -> str:
    return pytz.utc.localize(utc_dt).astimezone(TZ).strftime("%d.%m.%Y %H:%M")


class NotificationService:
    def __init__(self, bot: Bot) -> None:
        self._bot = bot
        self._vk = VkService()

    # ------------------------------------------------------------------
    # 24-часовое уведомление клиенту
    # ------------------------------------------------------------------

    async def send_24h_reminder(self, session: Session, force: bool = False) -> dict[str, bool]:
        """
        Отправить клиенту напоминание за 24 часа.
        Возвращает словарь {"tg": bool, "vk": bool} — успех по каждому каналу.
        Пропускает канал если он уже был успешно отправлен ранее (если force=False).
        """
        client = session.client
        dt_str = _local_str(session.scheduled_at)
        result = {"tg": session.notified_24h_tg, "vk": session.notified_24h_vk}

        tg_text = (
            f"🔔 <b>Напоминание о сеансе</b>\n\n"
            f"Завтра у вас запланирован сеанс:\n"
            f"📅 <b>{dt_str}</b>\n"
            f"⏱ Длительность: {session.duration_minutes} мин.\n\n"
            f"Пожалуйста, подтвердите или отмените запись:"
        )

        vk_text = (
            f"🔔 Напоминание о сеансе\n\n"
            f"Завтра у вас запланирован сеанс:\n"
            f"📅 {dt_str}\n"
            f"⏱ Длительность: {session.duration_minutes} мин.\n\n"
            f"Ответьте «+» для подтверждения или «-» для отмены, "
            f"либо свяжитесь с психологом напрямую."
        )

        channel = client.notification_channel

        if channel in (NotificationChannel.TELEGRAM, NotificationChannel.BOTH):
            if force or not session.notified_24h_tg:
                if client.telegram_id:
                    result["tg"] = await self._send_telegram(
                        client.telegram_id,
                        tg_text,
                        reply_markup=get_session_confirmation_keyboard(session.id),
                    )
                else:
                    logger.warning(
                        "Клиент #%d (%s): Telegram не привязан — пропускаю, повторю позже",
                        client.id, client.name,
                    )

        if channel in (NotificationChannel.VK, NotificationChannel.BOTH):
            if force or not session.notified_24h_vk:
                if client.vk_id:
                    result["vk"] = await self._vk.send_message(client.vk_id, vk_text)
                else:
                    logger.warning(
                        "Клиент #%d (%s): vk_id не задан — пропускаю",
                        client.id, client.name,
                    )

        return result

    # ------------------------------------------------------------------
    # 15-минутное уведомление администраторам
    # ------------------------------------------------------------------

    async def send_15min_reminder_to_admin(self, session: Session) -> None:
        """Уведомить всех администраторов о сеансе через 15 минут."""
        dt_str = _local_str(session.scheduled_at)
        status_labels = {
            "pending": "⏳ не подтверждён",
            "confirmed": "✅ подтверждён",
            "cancelled": "❌ отменён",
        }
        status = status_labels.get(session.status, session.status)

        text = (
            f"⏰ <b>Через 15 минут сеанс!</b>\n\n"
            f"👤 Клиент: <b>{session.client.name}</b>\n"
            f"🕐 Время: {dt_str}\n"
            f"⏱ Длительность: {session.duration_minutes} мин.\n"
            f"📊 Статус: {status}"
        )
        if session.client.phone:
            text += f"\n📱 Телефон: {session.client.phone}"

        async with async_session_factory() as db:
            admin_ids = await AdminUserRepository(db).get_all_chat_ids()

        if not admin_ids:
            logger.warning(
                "Нет зарегистрированных администраторов — отправьте /start боту"
            )

        for admin_id in admin_ids:
            await self._send_telegram(admin_id, text)

    # ------------------------------------------------------------------
    # Вспомогательный метод отправки Telegram-сообщения
    # ------------------------------------------------------------------

    async def _send_telegram(
        self,
        chat_id: int,
        text: str,
        reply_markup=None,
    ) -> bool:
        try:
            await self._bot.send_message(
                chat_id,
                text,
                parse_mode="HTML",
                reply_markup=reply_markup,
            )
            return True
        except TelegramForbiddenError:
            logger.warning(
                "Пользователь %d заблокировал бота — уведомление не доставлено", chat_id
            )
        except TelegramBadRequest as e:
            logger.error("Ошибка отправки сообщения %d: %s", chat_id, e)
        except Exception as e:
            logger.exception("Неожиданная ошибка отправки %d: %s", chat_id, e)
        return False
