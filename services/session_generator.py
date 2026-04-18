"""
Генерация сеансов из расписаний.
Создаёт сеансы на N недель вперёд для каждого активного расписания.
"""
import logging
from datetime import date, datetime, time as dt_time, timedelta

import pytz

import config
from database.models import Schedule
from database.repository import ScheduleRepository, SessionRepository

logger = logging.getLogger(__name__)
TZ = pytz.timezone(config.TIMEZONE)

# Горизонт планирования: создаём сеансы на столько недель вперёд
WEEKS_AHEAD = 8


def _next_weekday(from_date: date, day_of_week: int) -> date:
    """Ближайшая дата с нужным днём недели, начиная с from_date (включительно)."""
    days_ahead = (day_of_week - from_date.weekday()) % 7
    return from_date + timedelta(days=days_ahead)


def _local_to_utc(local_dt: datetime) -> datetime:
    return TZ.localize(local_dt).astimezone(pytz.utc).replace(tzinfo=None)


async def generate_for_schedule(
    schedule: Schedule,
    session_repo: SessionRepository,
) -> int:
    """
    Создаёт сеансы по расписанию на WEEKS_AHEAD недель вперёд.
    Пропускает уже существующие. Возвращает количество созданных.
    """
    h, m = map(int, schedule.session_time.split(":"))
    today_local = datetime.now(TZ).date()
    first_date = _next_weekday(today_local, schedule.day_of_week)

    created = 0
    for week in range(WEEKS_AHEAD):
        session_date = first_date + timedelta(weeks=week)
        local_dt = datetime.combine(session_date, dt_time(h, m))

        # Пропускаем прошедшие слоты
        if TZ.localize(local_dt) <= datetime.now(TZ):
            continue

        utc_dt = _local_to_utc(local_dt)

        existing = await session_repo.get_by_schedule_and_date(schedule.id, utc_dt)
        if existing:
            continue

        await session_repo.create(
            client_id=schedule.client_id,
            schedule_id=schedule.id,
            scheduled_at=utc_dt,
            duration_minutes=schedule.duration_minutes,
            notes=schedule.notes,
        )
        created += 1

    if created:
        logger.info(
            "Расписание #%d (%s): создано %d новых сеансов",
            schedule.id, schedule.client.name, created,
        )
    return created


async def generate_all_active(
    schedule_repo: ScheduleRepository,
    session_repo: SessionRepository,
) -> int:
    """Обновляет сеансы для всех активных расписаний. Возвращает суммарно созданных."""
    schedules = await schedule_repo.get_all_active()
    total = 0
    for schedule in schedules:
        total += await generate_for_schedule(schedule, session_repo)
    return total
