from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import Boolean, Column, DateTime, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


class NotificationChannel(str, PyEnum):
    TELEGRAM = "telegram"
    VK = "vk"
    BOTH = "both"


class SessionStatus(str, PyEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


# Названия дней недели (0=Пн, 6=Вс) — используются в нескольких местах
DAYS_RU = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
DAYS_SHORT_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


class Client(Base):
    __tablename__ = "clients"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False)
    phone = Column(String(20), nullable=True)
    telegram_username = Column(String(64), nullable=True, unique=True)
    telegram_id = Column(Integer, nullable=True, unique=True)
    vk_id = Column(Integer, nullable=True)
    notification_channel = Column(
        Enum(NotificationChannel),
        nullable=False,
        default=NotificationChannel.TELEGRAM,
    )
    notes = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    link_code = Column(String(16), nullable=True, unique=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    sessions = relationship(
        "Session",
        back_populates="client",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    schedules = relationship(
        "Schedule",
        back_populates="client",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Client id={self.id} name={self.name!r}>"


class AdminUser(Base):
    __tablename__ = "admin_users"

    username = Column(String(64), primary_key=True)
    chat_id = Column(Integer, nullable=False, unique=True)
    registered_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Schedule(Base):
    """Еженедельное расписание сеансов для клиента."""

    __tablename__ = "schedules"

    id = Column(Integer, primary_key=True, autoincrement=True)
    client_id = Column(
        Integer, ForeignKey("clients.id", ondelete="CASCADE"), nullable=False
    )
    day_of_week = Column(Integer, nullable=False)   # 0=Пн … 6=Вс
    session_time = Column(String(5), nullable=False) # "HH:MM" в локальном времени
    duration_minutes = Column(Integer, default=50, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    client = relationship("Client", back_populates="schedules", lazy="selectin")
    sessions = relationship(
        "Session",
        back_populates="schedule",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Schedule id={self.id} client_id={self.client_id} dow={self.day_of_week}>"


class Session(Base):
    __tablename__ = "sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    client_id = Column(
        Integer, ForeignKey("clients.id", ondelete="CASCADE"), nullable=False
    )
    # Ссылка на расписание (NULL для разовых сеансов)
    schedule_id = Column(
        Integer, ForeignKey("schedules.id", ondelete="SET NULL"), nullable=True
    )
    scheduled_at = Column(DateTime, nullable=False)
    duration_minutes = Column(Integer, default=50, nullable=False)
    status = Column(
        Enum(SessionStatus), default=SessionStatus.PENDING, nullable=False
    )
    notified_24h_tg = Column(Boolean, default=False, nullable=False)
    notified_24h_vk = Column(Boolean, default=False, nullable=False)
    notified_15min = Column(Boolean, default=False, nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    client = relationship("Client", back_populates="sessions", lazy="selectin")
    schedule = relationship("Schedule", back_populates="sessions", lazy="selectin")

    def __repr__(self) -> str:
        return f"<Session id={self.id} client_id={self.client_id} at={self.scheduled_at}>"
