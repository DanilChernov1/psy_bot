"""
Управление сеансами: просмотр, добавление, отмена, удаление.
Все хендлеры защищены AdminMiddleware.
"""
from datetime import datetime

import pytz
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import config
from database import async_session_factory
from database.models import SessionStatus
from database.repository import ClientRepository, SessionRepository
from keyboards import (
    get_admin_main_keyboard,
    get_client_actions_keyboard,
    get_confirm_delete_keyboard,
    get_session_actions_keyboard,
    get_sessions_list_keyboard,
)
from middlewares import AdminMiddleware
from services.notification import NotificationService
from states import AddSessionStates

router = Router()
router.message.middleware(AdminMiddleware())
router.callback_query.middleware(AdminMiddleware())

TZ = pytz.timezone(config.TIMEZONE)


def _utc_to_local(dt: datetime) -> datetime:
    return pytz.utc.localize(dt).astimezone(TZ)


def _local_to_utc(dt: datetime) -> datetime:
    return TZ.localize(dt).astimezone(pytz.utc).replace(tzinfo=None)


STATUS_LABELS = {
    SessionStatus.PENDING: "⏳ Ожидает подтверждения",
    SessionStatus.CONFIRMED: "✅ Подтверждён",
    SessionStatus.CANCELLED: "❌ Отменён",
    SessionStatus.COMPLETED: "✔️ Завершён",
}


def _session_info_text(session) -> str:
    local_dt = _utc_to_local(session.scheduled_at)
    status = STATUS_LABELS.get(session.status, "—")
    notes = session.notes or "—"
    return (
        f"📅 <b>Сеанс #{session.id}</b>\n\n"
        f"👤 Клиент: <b>{session.client.name}</b>\n"
        f"🕐 Дата: {local_dt.strftime('%d.%m.%Y %H:%M')}\n"
        f"⏱ Длительность: {session.duration_minutes} мин.\n"
        f"📊 Статус: {status}\n"
        f"📝 Заметки: {notes}"
    )


# ---------------------------------------------------------------------------
# Список сеансов
# ---------------------------------------------------------------------------

@router.message(Command("sessions"))
async def cmd_sessions(message: Message) -> None:
    async with async_session_factory() as db:
        repo = SessionRepository(db)
        sessions = await repo.get_all_upcoming()
    if not sessions:
        await message.answer(
            "📅 Предстоящих сеансов нет.\nДобавьте через /add_session",
            reply_markup=get_admin_main_keyboard(),
        )
        return
    await message.answer(
        f"📅 <b>Ближайшие сеансы ({len(sessions)})</b>",
        parse_mode="HTML",
        reply_markup=get_sessions_list_keyboard(sessions, "admin:menu"),
    )


@router.callback_query(F.data == "admin:sessions")
async def cb_sessions_list(query: CallbackQuery) -> None:
    async with async_session_factory() as db:
        repo = SessionRepository(db)
        sessions = await repo.get_all_upcoming()
    text = (
        f"📅 <b>Ближайшие сеансы ({len(sessions)})</b>"
        if sessions
        else "📅 Предстоящих сеансов нет."
    )
    await query.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=get_sessions_list_keyboard(sessions, "admin:menu"),
    )
    await query.answer()


@router.callback_query(F.data.startswith("client:sessions:"))
async def cb_client_sessions(query: CallbackQuery) -> None:
    client_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        session_repo = SessionRepository(db)
        client_repo = ClientRepository(db)
        client = await client_repo.get_by_id(client_id)
        sessions = await session_repo.get_upcoming_for_client(client_id)
    if not sessions:
        await query.answer("Нет предстоящих сеансов у этого клиента.", show_alert=True)
        return
    await query.message.edit_text(
        f"📅 Сеансы клиента <b>{client.name}</b>:",
        parse_mode="HTML",
        reply_markup=get_sessions_list_keyboard(sessions, f"client:view:{client_id}"),
    )
    await query.answer()


# ---------------------------------------------------------------------------
# Просмотр сеанса
# ---------------------------------------------------------------------------

@router.callback_query(F.data.startswith("session:view:"))
async def cb_view_session(query: CallbackQuery) -> None:
    session_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)
    if not session:
        await query.answer("Сеанс не найден.", show_alert=True)
        return
    await query.message.edit_text(
        _session_info_text(session),
        parse_mode="HTML",
        reply_markup=get_session_actions_keyboard(
            session_id, session.status, session.client_id
        ),
    )
    await query.answer()


# ---------------------------------------------------------------------------
# Добавление сеанса (FSM)
# ---------------------------------------------------------------------------

@router.message(Command("add_session"))
async def cmd_add_session(message: Message, state: FSMContext) -> None:
    async with async_session_factory() as db:
        repo = ClientRepository(db)
        clients = await repo.get_all_active()

    if not clients:
        await message.answer(
            "Нет активных клиентов. Сначала добавьте клиента через /add_client"
        )
        return

    await state.set_state(AddSessionStates.select_client)
    # Формируем нумерованный список для выбора
    text = "📆 <b>Новый сеанс</b>\n\nВыберите клиента (введите номер):\n\n"
    for i, c in enumerate(clients, 1):
        text += f"{i}. {c.name}\n"
    text += "\n<i>Для отмены — /cancel</i>"

    await state.update_data(clients=[{"id": c.id, "name": c.name} for c in clients])
    await message.answer(text, parse_mode="HTML")


@router.callback_query(F.data == "admin:add_session")
async def cb_add_session(query: CallbackQuery, state: FSMContext) -> None:
    async with async_session_factory() as db:
        repo = ClientRepository(db)
        clients = await repo.get_all_active()

    if not clients:
        await query.answer("Нет активных клиентов.", show_alert=True)
        return

    await state.set_state(AddSessionStates.select_client)
    text = "📆 <b>Новый сеанс</b>\n\nВыберите клиента (введите номер):\n\n"
    for i, c in enumerate(clients, 1):
        text += f"{i}. {c.name}\n"
    text += "\n<i>Для отмены — /cancel</i>"
    await state.update_data(clients=[{"id": c.id, "name": c.name} for c in clients])
    await query.message.edit_text(text, parse_mode="HTML")
    await query.answer()


@router.callback_query(F.data.startswith("client:add_session:"))
async def cb_client_add_session(query: CallbackQuery, state: FSMContext) -> None:
    client_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        repo = ClientRepository(db)
        client = await repo.get_by_id(client_id)
    if not client:
        await query.answer("Клиент не найден.", show_alert=True)
        return
    await state.set_state(AddSessionStates.date)
    await state.update_data(selected_client_id=client_id, selected_client_name=client.name)
    await query.message.edit_text(
        f"📆 Новый сеанс для <b>{client.name}</b>\n\n"
        f"Введите дату в формате <code>ДД.ММ.ГГГГ</code>\n"
        f"Например: <code>{datetime.now(TZ).strftime('%d.%m.%Y')}</code>",
        parse_mode="HTML",
    )
    await query.answer()


@router.message(AddSessionStates.select_client)
async def fsm_session_select_client(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    clients: list[dict] = data["clients"]
    text = message.text.strip()
    if not text.isdigit() or not (1 <= int(text) <= len(clients)):
        await message.answer(f"Введите число от 1 до {len(clients)}:")
        return
    chosen = clients[int(text) - 1]
    await state.update_data(
        selected_client_id=chosen["id"], selected_client_name=chosen["name"]
    )
    await state.set_state(AddSessionStates.date)
    await message.answer(
        f"Клиент: <b>{chosen['name']}</b>\n\n"
        f"Введите дату в формате <code>ДД.ММ.ГГГГ</code>:",
        parse_mode="HTML",
    )


@router.message(AddSessionStates.date)
async def fsm_session_date(message: Message, state: FSMContext) -> None:
    raw = message.text.strip()
    try:
        date = datetime.strptime(raw, "%d.%m.%Y").date()
    except ValueError:
        await message.answer("Неверный формат. Введите дату как <code>ДД.ММ.ГГГГ</code>:", parse_mode="HTML")
        return
    await state.update_data(session_date=date.isoformat())
    await state.set_state(AddSessionStates.time)
    await message.answer("Введите время в формате <code>ЧЧ:ММ</code>:", parse_mode="HTML")


@router.message(AddSessionStates.time)
async def fsm_session_time(message: Message, state: FSMContext) -> None:
    raw = message.text.strip()
    try:
        t = datetime.strptime(raw, "%H:%M").time()
    except ValueError:
        await message.answer("Неверный формат. Введите время как <code>ЧЧ:ММ</code>:", parse_mode="HTML")
        return
    await state.update_data(session_time=t.strftime("%H:%M"))
    await state.set_state(AddSessionStates.duration)
    await message.answer(
        "Длительность сеанса в минутах (или /skip для стандартных 50 мин):"
    )


@router.message(AddSessionStates.duration)
async def fsm_session_duration(message: Message, state: FSMContext) -> None:
    raw = message.text.strip()
    duration = 50
    if raw != "/skip":
        if not raw.isdigit() or int(raw) < 10 or int(raw) > 240:
            await message.answer("Введите число минут от 10 до 240 (или /skip):")
            return
        duration = int(raw)
    await state.update_data(duration=duration)
    await state.set_state(AddSessionStates.notes)
    await message.answer("📝 Заметки к сеансу (или /skip):")


@router.message(AddSessionStates.notes)
async def fsm_session_notes(message: Message, state: FSMContext) -> None:
    notes = None if message.text.strip() == "/skip" else message.text.strip()
    data = await state.get_data()

    date_str: str = data["session_date"]
    time_str: str = data["session_time"]
    local_dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
    utc_dt = _local_to_utc(local_dt)

    async with async_session_factory() as db:
        repo = SessionRepository(db)
        session = await repo.create(
            client_id=data["selected_client_id"],
            scheduled_at=utc_dt,
            duration_minutes=data["duration"],
            notes=notes,
        )

    await state.clear()
    await message.answer(
        f"✅ <b>Сеанс запланирован!</b>\n\n{_session_info_text(session)}",
        parse_mode="HTML",
        reply_markup=get_session_actions_keyboard(
            session.id, session.status, session.client_id
        ),
    )


# ---------------------------------------------------------------------------
# Действия администратора над сеансом
# ---------------------------------------------------------------------------

@router.callback_query(F.data.startswith("session:admin_cancel:"))
async def cb_admin_cancel_session(query: CallbackQuery) -> None:
    session_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        repo = SessionRepository(db)
        session = await repo.update(session_id, status=SessionStatus.CANCELLED)
    if not session:
        await query.answer("Сеанс не найден.", show_alert=True)
        return
    await query.message.edit_text(
        _session_info_text(session),
        parse_mode="HTML",
        reply_markup=get_session_actions_keyboard(
            session_id, session.status, session.client_id
        ),
    )
    await query.answer("❌ Сеанс отменён")


@router.callback_query(F.data.startswith("session:delete:"))
async def cb_delete_session(query: CallbackQuery) -> None:
    session_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)
    if not session:
        await query.answer("Сеанс не найден.", show_alert=True)
        return
    local_dt = _utc_to_local(session.scheduled_at)
    await query.message.edit_text(
        f"⚠️ Удалить сеанс <b>{local_dt.strftime('%d.%m.%Y %H:%M')}</b> "
        f"клиента <b>{session.client.name}</b>?",
        parse_mode="HTML",
        reply_markup=get_confirm_delete_keyboard(
            "session", session_id, f"session:view:{session_id}"
        ),
    )
    await query.answer()


@router.callback_query(F.data.startswith("session:confirm_delete:"))
async def cb_confirm_delete_session(query: CallbackQuery) -> None:
    session_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)
        client_id = session.client_id if session else None
        deleted = await repo.delete(session_id)
    if deleted:
        await query.message.edit_text(
            "🗑 Сеанс удалён.",
            reply_markup=get_client_actions_keyboard(client_id) if client_id else get_admin_main_keyboard(),
        )
    else:
        await query.answer("Не удалось удалить сеанс.", show_alert=True)
    await query.answer()


# ---------------------------------------------------------------------------
# Отладка и тестирование
# ---------------------------------------------------------------------------

@router.message(Command("sessions_debug"))
async def cmd_sessions_debug(message: Message) -> None:
    """Показывает ближайшие сеансы с временем в UTC и по местному времени."""
    now_utc = datetime.utcnow()
    now_local = _utc_to_local(now_utc)

    async with async_session_factory() as db:
        repo = SessionRepository(db)
        sessions = await repo.get_all_upcoming(limit=10)

    if not sessions:
        await message.answer("Нет предстоящих сеансов.")
        return

    lines = [
        f"🕐 Сейчас: UTC {now_utc.strftime('%H:%M')} / МСК {now_local.strftime('%H:%M')}\n"
    ]
    for s in sessions:
        local_dt = _utc_to_local(s.scheduled_at)
        delta = s.scheduled_at - now_utc
        total_min = int(delta.total_seconds() / 60)
        lines.append(
            f"<b>#{s.id}</b> {s.client.name}\n"
            f"  UTC: {s.scheduled_at.strftime('%d.%m %H:%M')} | "
            f"МСК: {local_dt.strftime('%d.%m %H:%M')}\n"
            f"  Через: {total_min} мин | "
            f"TG: {'✅' if s.notified_24h_tg else '❌'} VK: {'✅' if s.notified_24h_vk else '❌'} | "
            f"15m✉️: {'✅' if s.notified_15min else '❌'}\n"
        )

    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("test_notify"))
async def cmd_test_notify(message: Message) -> None:
    """
    Принудительно отправить уведомление о сеансе.
    Использование: /test_notify <id_сеанса> <тип>
    Тип: 24h (клиенту) или 15min (администратору)
    Пример: /test_notify 3 24h
    """
    parts = message.text.split()
    if len(parts) != 3 or not parts[1].isdigit() or parts[2] not in ("24h", "15min"):
        await message.answer(
            "Использование: <code>/test_notify &lt;id&gt; &lt;тип&gt;</code>\n\n"
            "Тип: <code>24h</code> — уведомление клиенту\n"
            "     <code>15min</code> — уведомление администратору\n\n"
            "Пример: <code>/test_notify 3 24h</code>",
            parse_mode="HTML",
        )
        return

    session_id = int(parts[1])
    notify_type = parts[2]

    async with async_session_factory() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)

    if not session:
        await message.answer(f"Сеанс #{session_id} не найден.")
        return

    svc = NotificationService(message.bot)
    await message.answer(f"📤 Отправляю тестовое уведомление ({notify_type}) для сеанса #{session_id}...")

    if notify_type == "24h":
        sent = await svc.send_24h_reminder(session, force=True)
        tg = "✅" if sent["tg"] else "❌"
        vk = "✅" if sent["vk"] else "❌"
        result = f"Telegram: {tg} | VK: {vk}"
    else:
        await svc.send_15min_reminder_to_admin(session)
        result = "✅ Отправлено администраторам"

    await message.answer(result)
