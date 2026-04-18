import pytz

import config
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database.models import Client, DAYS_SHORT_RU, Schedule, Session, SessionStatus

_TZ = pytz.timezone(config.TIMEZONE)


def _local_time(utc_dt) -> str:
    return pytz.utc.localize(utc_dt).astimezone(_TZ).strftime("%d.%m %H:%M")


def get_session_confirmation_keyboard(session_id: int) -> InlineKeyboardMarkup:
    """Клавиатура для клиента: подтвердить / отменить сеанс."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Подтверждаю",
            callback_data=f"session_reply:confirm:{session_id}",
        ),
        InlineKeyboardButton(
            text="❌ Отменяю",
            callback_data=f"session_reply:cancel:{session_id}",
        ),
    )
    return builder.as_markup()


def get_admin_main_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="👥 Клиенты", callback_data="admin:clients"),
        InlineKeyboardButton(text="📅 Сеансы", callback_data="admin:sessions"),
    )
    builder.row(
        InlineKeyboardButton(
            text="➕ Новый клиент", callback_data="admin:add_client"
        ),
        InlineKeyboardButton(
            text="📆 Новый сеанс", callback_data="admin:add_session"
        ),
    )
    return builder.as_markup()


def get_clients_list_keyboard(clients: list[Client]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for client in clients:
        status = "🟢" if client.is_active else "🔴"
        builder.row(
            InlineKeyboardButton(
                text=f"{status} {client.name}",
                callback_data=f"client:view:{client.id}",
            )
        )
    builder.row(
        InlineKeyboardButton(text="➕ Добавить клиента", callback_data="admin:add_client")
    )
    builder.row(InlineKeyboardButton(text="🔙 Меню", callback_data="admin:menu"))
    return builder.as_markup()


def get_client_actions_keyboard(client_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="📆 Разовый сеанс",
            callback_data=f"client:add_session:{client_id}",
        ),
        InlineKeyboardButton(
            text="🔁 Расписание",
            callback_data=f"client:add_schedule:{client_id}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="📋 Сеансы",
            callback_data=f"client:sessions:{client_id}",
        ),
        InlineKeyboardButton(
            text="📅 Расписания",
            callback_data=f"client:schedules:{client_id}",
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="✏️ Редактировать",
            callback_data=f"client:edit:{client_id}",
        ),
        InlineKeyboardButton(
            text="🗑 Удалить",
            callback_data=f"client:delete:{client_id}",
        ),
    )
    builder.row(
        InlineKeyboardButton(text="🔙 К списку", callback_data="admin:clients")
    )
    return builder.as_markup()


def get_confirm_delete_keyboard(
    entity: str, entity_id: int, back_callback: str
) -> InlineKeyboardMarkup:
    """Универсальная клавиатура подтверждения удаления."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="⚠️ Да, удалить",
            callback_data=f"{entity}:confirm_delete:{entity_id}",
        ),
        InlineKeyboardButton(text="🔙 Отмена", callback_data=back_callback),
    )
    return builder.as_markup()


def get_notification_channel_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📱 Telegram", callback_data="channel:telegram"),
        InlineKeyboardButton(text="💙 ВКонтакте", callback_data="channel:vk"),
    )
    builder.row(
        InlineKeyboardButton(text="📲 Оба канала", callback_data="channel:both")
    )
    return builder.as_markup()


def get_edit_client_keyboard(client_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    fields = [
        ("Имя", "name"),
        ("Телефон", "phone"),
        ("Telegram @ник", "telegram_username"),
        ("VK @ник", "vk_username"),
        ("Канал уведомлений", "channel"),
        ("Заметки", "notes"),
    ]
    for label, field in fields:
        builder.row(
            InlineKeyboardButton(
                text=f"✏️ {label}",
                callback_data=f"edit_client:{client_id}:{field}",
            )
        )
    builder.row(
        InlineKeyboardButton(
            text="🔙 Назад", callback_data=f"client:view:{client_id}"
        )
    )
    return builder.as_markup()


def get_sessions_list_keyboard(
    sessions: list[Session], back_callback: str
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    status_emoji = {
        SessionStatus.PENDING: "⏳",
        SessionStatus.CONFIRMED: "✅",
        SessionStatus.CANCELLED: "❌",
        SessionStatus.COMPLETED: "✔️",
    }
    for s in sessions:
        emoji = status_emoji.get(s.status, "❓")
        builder.row(
            InlineKeyboardButton(
                text=f"{emoji} {_local_time(s.scheduled_at)} — {s.client.name}",
                callback_data=f"session:view:{s.id}",
            )
        )
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data=back_callback))
    return builder.as_markup()


def get_day_of_week_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора дня недели."""
    builder = InlineKeyboardBuilder()
    # Первые 5 дней (Пн-Пт) в одну строку, выходные отдельно
    row1 = [
        InlineKeyboardButton(text=DAYS_SHORT_RU[i], callback_data=f"dow:{i}")
        for i in range(5)
    ]
    row2 = [
        InlineKeyboardButton(text=DAYS_SHORT_RU[i], callback_data=f"dow:{i}")
        for i in range(5, 7)
    ]
    builder.row(*row1)
    builder.row(*row2)
    return builder.as_markup()


def get_schedules_list_keyboard(
    schedules: list[Schedule], back_callback: str
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for s in schedules:
        status = "🟢" if s.is_active else "🔴"
        day = DAYS_SHORT_RU[s.day_of_week]
        builder.row(
            InlineKeyboardButton(
                text=f"{status} {s.client.name} — {day} {s.session_time}",
                callback_data=f"schedule:view:{s.id}",
            )
        )
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data=back_callback))
    return builder.as_markup()


def get_schedule_actions_keyboard(schedule: Schedule) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="📋 Сеансы расписания",
            callback_data=f"schedule:sessions:{schedule.id}",
        )
    )
    toggle_text = "⏸ Приостановить" if schedule.is_active else "▶️ Возобновить"
    builder.row(
        InlineKeyboardButton(
            text=toggle_text,
            callback_data=f"schedule:toggle:{schedule.id}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Отменить все будущие сеансы",
            callback_data=f"schedule:cancel_all:{schedule.id}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🗑 Удалить расписание",
            callback_data=f"schedule:delete:{schedule.id}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 К клиенту",
            callback_data=f"client:view:{schedule.client_id}",
        )
    )
    return builder.as_markup()


def get_session_actions_keyboard(
    session_id: int, status: SessionStatus, client_id: int
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if status == SessionStatus.PENDING:
        builder.row(
            InlineKeyboardButton(
                text="❌ Отменить сеанс",
                callback_data=f"session:admin_cancel:{session_id}",
            ),
        )
    builder.row(
        InlineKeyboardButton(
            text="🗑 Удалить сеанс",
            callback_data=f"session:delete:{session_id}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🔙 К клиенту",
            callback_data=f"client:view:{client_id}",
        )
    )
    return builder.as_markup()
