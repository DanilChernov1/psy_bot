from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy import or_
from .models import AdminUser, Client, NotificationChannel, Schedule, Session, SessionStatus


class AdminUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert(self, username: str, chat_id: int) -> AdminUser:
        """Создать или обновить запись администратора."""
        existing = await self.get_by_username(username)
        if existing:
            existing.chat_id = chat_id
            await self.session.commit()
            return existing
        admin = AdminUser(username=username.lstrip("@").lower(), chat_id=chat_id)
        self.session.add(admin)
        await self.session.commit()
        return admin

    async def get_by_username(self, username: str) -> Optional[AdminUser]:
        result = await self.session.execute(
            select(AdminUser).where(
                AdminUser.username == username.lstrip("@").lower()
            )
        )
        return result.scalar_one_or_none()

    async def get_all_chat_ids(self) -> list[int]:
        """Вернуть chat_id всех зарегистрированных администраторов."""
        result = await self.session.execute(select(AdminUser.chat_id))
        return list(result.scalars().all())


class ClientRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, **kwargs) -> Client:
        client = Client(**kwargs)
        self.session.add(client)
        await self.session.commit()
        await self.session.refresh(client)
        return client

    async def get_by_id(self, client_id: int) -> Optional[Client]:
        result = await self.session.execute(
            select(Client).where(Client.id == client_id)
        )
        return result.scalar_one_or_none()

    async def get_by_telegram_id(self, telegram_id: int) -> Optional[Client]:
        result = await self.session.execute(
            select(Client).where(Client.telegram_id == telegram_id)
        )
        return result.scalar_one_or_none()

    async def get_by_vk_id(self, vk_id: int) -> Optional[Client]:
        result = await self.session.execute(
            select(Client).where(Client.vk_id == vk_id)
        )
        return result.scalar_one_or_none()

    async def get_by_telegram_username(self, username: str) -> Optional[Client]:
        result = await self.session.execute(
            select(Client).where(
                Client.telegram_username == username.lstrip("@").lower()
            )
        )
        return result.scalar_one_or_none()

    async def get_by_link_code(self, code: str) -> Optional[Client]:
        result = await self.session.execute(
            select(Client).where(Client.link_code == code)
        )
        return result.scalar_one_or_none()

    async def get_all_active(self) -> list[Client]:
        result = await self.session.execute(
            select(Client).where(Client.is_active == True).order_by(Client.name)
        )
        return list(result.scalars().all())

    async def get_all(self) -> list[Client]:
        result = await self.session.execute(
            select(Client).order_by(Client.is_active.desc(), Client.name)
        )
        return list(result.scalars().all())

    async def update(self, client_id: int, **kwargs) -> Optional[Client]:
        await self.session.execute(
            update(Client).where(Client.id == client_id).values(**kwargs)
        )
        await self.session.commit()
        return await self.get_by_id(client_id)

    async def delete(self, client_id: int) -> bool:
        client = await self.get_by_id(client_id)
        if not client:
            return False
        await self.session.delete(client)
        await self.session.commit()
        return True


class SessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, **kwargs) -> Session:
        session_obj = Session(**kwargs)
        self.session.add(session_obj)
        await self.session.commit()
        await self.session.refresh(session_obj)
        return session_obj

    async def get_by_id(self, session_id: int) -> Optional[Session]:
        result = await self.session.execute(
            select(Session).where(Session.id == session_id)
        )
        return result.scalar_one_or_none()

    async def get_upcoming_for_client(self, client_id: int) -> list[Session]:
        now = datetime.utcnow()
        result = await self.session.execute(
            select(Session)
            .where(
                and_(
                    Session.client_id == client_id,
                    Session.scheduled_at > now,
                    Session.status.in_(
                        [SessionStatus.PENDING, SessionStatus.CONFIRMED]
                    ),
                )
            )
            .order_by(Session.scheduled_at)
        )
        return list(result.scalars().all())

    async def get_all_upcoming(self, limit: int = 30) -> list[Session]:
        now = datetime.utcnow()
        result = await self.session.execute(
            select(Session)
            .where(Session.scheduled_at > now)
            .order_by(Session.scheduled_at)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_sessions_needing_24h_notification(self) -> list[Session]:
        """
        Сеансы которым нужно 24h-уведомление.

        Нет нижней границы: если бот перезапустился и пропустил точный момент —
        уведомление всё равно отправится при первом же тике планировщика.
        Верхняя граница 24ч15м — чтобы не слать за двое суток.
        Флаги notified_24h_tg / notified_24h_vk защищают от дублей.
        """
        now = datetime.utcnow()
        window_end = now + timedelta(hours=24, minutes=15)
        result = await self.session.execute(
            select(Session).where(
                and_(
                    Session.scheduled_at > now,          # сеанс ещё не прошёл
                    Session.scheduled_at <= window_end,  # ближе 24ч15м
                    Session.status == SessionStatus.PENDING,
                    or_(
                        Session.notified_24h_tg == False,
                        Session.notified_24h_vk == False,
                    ),
                )
            )
        )
        return list(result.scalars().all())

    async def get_sessions_needing_15min_notification(self) -> list[Session]:
        """Сеансы через ~15 минут, ещё не уведомлённые."""
        now = datetime.utcnow()
        window_start = now + timedelta(minutes=10)
        window_end = now + timedelta(minutes=20)
        result = await self.session.execute(
            select(Session).where(
                and_(
                    Session.scheduled_at >= window_start,
                    Session.scheduled_at <= window_end,
                    Session.notified_15min == False,
                    Session.status.in_(
                        [SessionStatus.PENDING, SessionStatus.CONFIRMED]
                    ),
                )
            )
        )
        return list(result.scalars().all())

    async def update(self, session_id: int, **kwargs) -> Optional[Session]:
        await self.session.execute(
            update(Session).where(Session.id == session_id).values(**kwargs)
        )
        await self.session.commit()
        return await self.get_by_id(session_id)

    async def delete(self, session_id: int) -> bool:
        session_obj = await self.get_by_id(session_id)
        if not session_obj:
            return False
        await self.session.delete(session_obj)
        await self.session.commit()
        return True

    async def get_pending_vk_notified_for_client(self, client_id: int) -> Optional[Session]:
        """Ближайший ожидающий сеанс, по которому отправлено VK-уведомление."""
        now = datetime.utcnow()
        result = await self.session.execute(
            select(Session)
            .where(
                and_(
                    Session.client_id == client_id,
                    Session.scheduled_at > now,
                    Session.status == SessionStatus.PENDING,
                    Session.notified_24h_vk == True,
                )
            )
            .order_by(Session.scheduled_at)
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_by_schedule_and_date(
        self, schedule_id: int, scheduled_at: datetime
    ) -> Optional[Session]:
        """Проверяет, существует ли сеанс по расписанию на конкретную дату."""
        window = timedelta(minutes=30)
        result = await self.session.execute(
            select(Session).where(
                and_(
                    Session.schedule_id == schedule_id,
                    Session.scheduled_at >= scheduled_at - window,
                    Session.scheduled_at <= scheduled_at + window,
                )
            )
        )
        return result.scalar_one_or_none()

    async def cancel_future_by_schedule(self, schedule_id: int) -> int:
        """Отменяет все будущие сеансы расписания. Возвращает количество."""
        now = datetime.utcnow()
        result = await self.session.execute(
            update(Session)
            .where(
                and_(
                    Session.schedule_id == schedule_id,
                    Session.scheduled_at > now,
                    Session.status == SessionStatus.PENDING,
                )
            )
            .values(status=SessionStatus.CANCELLED)
        )
        await self.session.commit()
        return result.rowcount


class ScheduleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, **kwargs) -> Schedule:
        schedule = Schedule(**kwargs)
        self.session.add(schedule)
        await self.session.commit()
        await self.session.refresh(schedule)
        return schedule

    async def get_by_id(self, schedule_id: int) -> Optional[Schedule]:
        result = await self.session.execute(
            select(Schedule).where(Schedule.id == schedule_id)
        )
        return result.scalar_one_or_none()

    async def get_all_active(self) -> list[Schedule]:
        result = await self.session.execute(
            select(Schedule).where(Schedule.is_active == True)
        )
        return list(result.scalars().all())

    async def get_all(self) -> list[Schedule]:
        result = await self.session.execute(
            select(Schedule).order_by(Schedule.is_active.desc(), Schedule.created_at)
        )
        return list(result.scalars().all())

    async def get_for_client(self, client_id: int) -> list[Schedule]:
        result = await self.session.execute(
            select(Schedule)
            .where(Schedule.client_id == client_id)
            .order_by(Schedule.day_of_week, Schedule.session_time)
        )
        return list(result.scalars().all())

    async def update(self, schedule_id: int, **kwargs) -> Optional[Schedule]:
        await self.session.execute(
            update(Schedule).where(Schedule.id == schedule_id).values(**kwargs)
        )
        await self.session.commit()
        return await self.get_by_id(schedule_id)

    async def delete(self, schedule_id: int) -> bool:
        schedule = await self.get_by_id(schedule_id)
        if not schedule:
            return False
        await self.session.delete(schedule)
        await self.session.commit()
        return True
