"""
Планировщик задач на базе APScheduler.

Задачи:
  1. Каждую минуту — проверка и отправка уведомлений (24h клиенту, 15min админу)
  2. Каждые 12 часов — генерация сеансов из активных расписаний на 8 недель вперёд
  3. Постоянный фоновый цикл — VK Longpoll для приёма ответов клиентов
"""
import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from aiogram import Bot

import config
from database import async_session_factory
from database.models import SessionStatus
from database.repository import AdminUserRepository, ClientRepository, ScheduleRepository, SessionRepository
from .notification import NotificationService
from .session_generator import generate_all_active
from .vk import VkLongpoll, VkService, _CONFIRM_WORDS, _CANCEL_WORDS

logger = logging.getLogger(__name__)


class NotificationScheduler:
    def __init__(self, bot: Bot) -> None:
        self._bot = bot
        self._scheduler = AsyncIOScheduler()
        self._vk_task: asyncio.Task | None = None

    def start(self) -> None:
        self._scheduler.add_job(
            self._check_and_send,
            trigger=IntervalTrigger(minutes=1),
            id="notification_check",
            name="Проверка и отправка уведомлений",
            replace_existing=True,
            misfire_grace_time=30,
        )
        self._scheduler.add_job(
            self._generate_schedule_sessions,
            trigger=IntervalTrigger(hours=12),
            id="schedule_generation",
            name="Генерация сеансов из расписаний",
            replace_existing=True,
            misfire_grace_time=300,
        )
        self._scheduler.start()

        if config.VK_TOKEN and config.VK_GROUP_ID:
            self._vk_task = asyncio.get_event_loop().create_task(
                self._vk_longpoll_loop(), name="vk_longpoll"
            )
            logger.info("VK Longpoll задача запущена")
        else:
            logger.info("VK Longpoll не запущен: VK_TOKEN или VK_GROUP_ID не настроены")

        logger.info("Планировщик запущен")

    def stop(self) -> None:
        if self._vk_task and not self._vk_task.done():
            self._vk_task.cancel()
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("Планировщик остановлен")

    async def _check_and_send(self) -> None:
        """Вызывается каждую минуту: отправка уведомлений."""
        notification_svc = NotificationService(self._bot)

        async with async_session_factory() as db:
            repo = SessionRepository(db)

            # 24h уведомления клиентам
            sessions_24h = await repo.get_sessions_needing_24h_notification()
            logger.info("Планировщик: найдено %d сеансов для 24h уведомления", len(sessions_24h))
            for session in sessions_24h:
                logger.info(
                    "24h уведомление: сеанс #%d, клиент %s",
                    session.id, session.client.name,
                )
                sent = await notification_svc.send_24h_reminder(session)
                update_kwargs = {}
                if sent["tg"]:
                    update_kwargs["notified_24h_tg"] = True
                if sent["vk"]:
                    update_kwargs["notified_24h_vk"] = True
                if update_kwargs:
                    await repo.update(session.id, **update_kwargs)

            # 15min уведомления администратору
            sessions_15min = await repo.get_sessions_needing_15min_notification()
            logger.info("Планировщик: найдено %d сеансов для 15min уведомления", len(sessions_15min))
            for session in sessions_15min:
                logger.info(
                    "15min уведомление: сеанс #%d, клиент %s",
                    session.id, session.client.name,
                )
                await notification_svc.send_15min_reminder_to_admin(session)
                await repo.update(session.id, notified_15min=True)

    async def _generate_schedule_sessions(self) -> None:
        """Вызывается каждые 12 часов: создаёт сеансы из активных расписаний."""
        async with async_session_factory() as db:
            total = await generate_all_active(
                ScheduleRepository(db), SessionRepository(db)
            )
        if total:
            logger.info("Генерация расписаний: создано %d новых сеансов", total)

    async def _vk_longpoll_loop(self) -> None:
        """Бесконечный цикл получения входящих VK-сообщений."""
        longpoll = VkLongpoll(config.VK_TOKEN, config.VK_GROUP_ID)
        while True:
            try:
                events = await longpoll.poll()
                if events:
                    logger.info("VK Longpoll: получено %d событий", len(events))
                for event in events:
                    logger.info("VK событие: type=%s, data=%s", event.get("type"), event)
                    if event.get("type") == "message_new":
                        msg = event.get("object", {}).get("message", {})
                        await self._process_vk_reply(msg)
            except asyncio.CancelledError:
                logger.info("VK Longpoll остановлен")
                break
            except Exception as e:
                logger.exception("Ошибка VK Longpoll: %s — повтор через 10 сек", e)
                await asyncio.sleep(10)

    async def _process_vk_reply(self, message: dict) -> None:
        """Обрабатывает входящее VK-сообщение — ищет +/- и обновляет статус сеанса."""
        from_id: int = message.get("from_id", 0)
        text: str = (message.get("text") or "").strip()

        logger.info("VK входящее сообщение: from_id=%d, text=%r, message=%s", from_id, text, message)

        # Игнорируем сообщения от сообществ (from_id < 0) и пустые
        if from_id <= 0 or not text:
            logger.info("VK: пропускаем from_id=%d text=%r", from_id, text)
            return

        if text in _CONFIRM_WORDS:
            action = "confirm"
        elif text in _CANCEL_WORDS:
            action = "cancel"
        else:
            logger.info("VK: текст %r не распознан как команда (+/-/да/нет)", text)
            return

        async with async_session_factory() as db:
            client_repo = ClientRepository(db)
            session_repo = SessionRepository(db)
            admin_repo = AdminUserRepository(db)

            client = await client_repo.get_by_vk_id(from_id)
            if not client:
                logger.warning("VK reply: vk_id=%d не найден среди клиентов в базе", from_id)
                return

            logger.info("VK reply: клиент найден — %s (id=%d)", client.name, client.id)

            session = await session_repo.get_pending_vk_notified_for_client(client.id)
            if not session:
                logger.warning(
                    "VK reply: у клиента %s (id=%d) нет ожидающих сеансов с VK-уведомлением",
                    client.name, client.id,
                )
                return

            logger.info("VK reply: найден сеанс #%d, действие=%s", session.id, action)

            new_status = SessionStatus.CONFIRMED if action == "confirm" else SessionStatus.CANCELLED
            await session_repo.update(session.id, status=new_status)
            admin_ids = await admin_repo.get_all_chat_ids()

        vk_svc = VkService()
        dt_str = session.scheduled_at.strftime("%d.%m.%Y %H:%M")

        if action == "confirm":
            vk_reply = f"✅ Сеанс подтверждён! Ждём вас {session.scheduled_at.strftime('%d.%m.%Y')}."
            admin_text = f"✅ Клиент <b>{client.name}</b> подтвердил сеанс {dt_str} (через VK)"
        else:
            vk_reply = "❌ Сеанс отменён. Если хотите перенести — свяжитесь с психологом."
            admin_text = f"❌ Клиент <b>{client.name}</b> отменил сеанс {dt_str} (через VK)"

        await vk_svc.send_message(from_id, vk_reply)
        logger.info("VK reply от %s (vk_id=%d): %s → %s", client.name, from_id, text, action)

        for admin_id in admin_ids:
            try:
                await self._bot.send_message(admin_id, admin_text, parse_mode="HTML")
            except Exception as e:
                logger.error("Не удалось уведомить администратора %d: %s", admin_id, e)
