"""
Управление расписаниями еженедельных сеансов.
Все хендлеры защищены AdminMiddleware.
"""
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from database import async_session_factory
from database.models import DAYS_RU, DAYS_SHORT_RU
from database.repository import ClientRepository, ScheduleRepository, SessionRepository
from keyboards import (
    get_admin_main_keyboard,
    get_client_actions_keyboard,
    get_confirm_delete_keyboard,
    get_day_of_week_keyboard,
    get_schedule_actions_keyboard,
    get_schedules_list_keyboard,
    get_sessions_list_keyboard,
)
from middlewares import AdminMiddleware
from services.session_generator import generate_for_schedule
from states import AddScheduleStates

router = Router()
router.message.middleware(AdminMiddleware())
router.callback_query.middleware(AdminMiddleware())


def _schedule_info_text(schedule) -> str:
    status = "активно 🟢" if schedule.is_active else "приостановлено 🔴"
    day = DAYS_RU[schedule.day_of_week]
    notes = schedule.notes or "—"
    return (
        f"🔁 <b>Расписание #{schedule.id}</b>\n\n"
        f"👤 Клиент: <b>{schedule.client.name}</b>\n"
        f"📅 День: {day}\n"
        f"🕐 Время: {schedule.session_time}\n"
        f"⏱ Длительность: {schedule.duration_minutes} мин.\n"
        f"📝 Заметки: {notes}\n"
        f"⚙️ Статус: {status}"
    )


# ---------------------------------------------------------------------------
# Список расписаний
# ---------------------------------------------------------------------------

@router.message(Command("schedules"))
async def cmd_schedules(message: Message) -> None:
    async with async_session_factory() as db:
        repo = ScheduleRepository(db)
        schedules = await repo.get_all()
    if not schedules:
        await message.answer(
            "Расписаний нет. Создайте через карточку клиента → 🔁 Расписание",
            reply_markup=get_admin_main_keyboard(),
        )
        return
    await message.answer(
        f"🔁 <b>Расписания ({len(schedules)})</b>",
        parse_mode="HTML",
        reply_markup=get_schedules_list_keyboard(schedules, "admin:menu"),
    )


@router.callback_query(F.data.startswith("client:schedules:"))
async def cb_client_schedules(query: CallbackQuery) -> None:
    client_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        schedule_repo = ScheduleRepository(db)
        client_repo = ClientRepository(db)
        client = await client_repo.get_by_id(client_id)
        schedules = await schedule_repo.get_for_client(client_id)
    if not schedules:
        await query.answer("У клиента нет расписаний.", show_alert=True)
        return
    await query.message.edit_text(
        f"🔁 Расписания клиента <b>{client.name}</b>:",
        parse_mode="HTML",
        reply_markup=get_schedules_list_keyboard(schedules, f"client:view:{client_id}"),
    )
    await query.answer()


@router.callback_query(F.data.startswith("schedule:view:"))
async def cb_view_schedule(query: CallbackQuery) -> None:
    schedule_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        repo = ScheduleRepository(db)
        schedule = await repo.get_by_id(schedule_id)
    if not schedule:
        await query.answer("Расписание не найдено.", show_alert=True)
        return
    await query.message.edit_text(
        _schedule_info_text(schedule),
        parse_mode="HTML",
        reply_markup=get_schedule_actions_keyboard(schedule),
    )
    await query.answer()


@router.callback_query(F.data.startswith("schedule:sessions:"))
async def cb_schedule_sessions(query: CallbackQuery) -> None:
    schedule_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        schedule_repo = ScheduleRepository(db)
        session_repo = SessionRepository(db)
        schedule = await schedule_repo.get_by_id(schedule_id)
        sessions = await session_repo.get_upcoming_for_client(schedule.client_id)
        # Фильтруем только сеансы этого расписания
        sessions = [s for s in sessions if s.schedule_id == schedule_id]
    if not sessions:
        await query.answer("Нет предстоящих сеансов по этому расписанию.", show_alert=True)
        return
    await query.message.edit_text(
        f"📋 Сеансы расписания #{schedule_id}:",
        parse_mode="HTML",
        reply_markup=get_sessions_list_keyboard(sessions, f"schedule:view:{schedule_id}"),
    )
    await query.answer()


# ---------------------------------------------------------------------------
# Создание расписания (FSM)
# ---------------------------------------------------------------------------

@router.message(Command("add_schedule"))
async def cmd_add_schedule(message: Message, state: FSMContext) -> None:
    async with async_session_factory() as db:
        clients = await ClientRepository(db).get_all_active()
    if not clients:
        await message.answer("Нет активных клиентов.")
        return
    await state.set_state(AddScheduleStates.select_client)
    text = "🔁 <b>Новое расписание</b>\n\nВыберите клиента (введите номер):\n\n"
    for i, c in enumerate(clients, 1):
        text += f"{i}. {c.name}\n"
    text += "\n<i>/cancel — отмена</i>"
    await state.update_data(clients=[{"id": c.id, "name": c.name} for c in clients])
    await message.answer(text, parse_mode="HTML")


@router.callback_query(F.data.startswith("client:add_schedule:"))
async def cb_client_add_schedule(query: CallbackQuery, state: FSMContext) -> None:
    client_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        client = await ClientRepository(db).get_by_id(client_id)
    if not client:
        await query.answer("Клиент не найден.", show_alert=True)
        return
    await state.set_state(AddScheduleStates.day_of_week)
    await state.update_data(selected_client_id=client_id, selected_client_name=client.name)
    await query.message.edit_text(
        f"🔁 Расписание для <b>{client.name}</b>\n\nВыберите день недели:",
        parse_mode="HTML",
        reply_markup=get_day_of_week_keyboard(),
    )
    await query.answer()


@router.message(AddScheduleStates.select_client)
async def fsm_schedule_client(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    clients = data["clients"]
    text = message.text.strip()
    if not text.isdigit() or not (1 <= int(text) <= len(clients)):
        await message.answer(f"Введите число от 1 до {len(clients)}:")
        return
    chosen = clients[int(text) - 1]
    await state.update_data(
        selected_client_id=chosen["id"], selected_client_name=chosen["name"]
    )
    await state.set_state(AddScheduleStates.day_of_week)
    await message.answer(
        f"Клиент: <b>{chosen['name']}</b>\n\nВыберите день недели:",
        parse_mode="HTML",
        reply_markup=get_day_of_week_keyboard(),
    )


@router.callback_query(AddScheduleStates.day_of_week, F.data.startswith("dow:"))
async def fsm_schedule_dow(query: CallbackQuery, state: FSMContext) -> None:
    dow = int(query.data.split(":")[1])
    await state.update_data(day_of_week=dow)
    await state.set_state(AddScheduleStates.time)
    await query.message.edit_text(
        f"День: <b>{DAYS_RU[dow]}</b>\n\n"
        f"Введите время начала в формате <code>ЧЧ:ММ</code>:",
        parse_mode="HTML",
    )
    await query.answer()


@router.message(AddScheduleStates.time)
async def fsm_schedule_time(message: Message, state: FSMContext) -> None:
    from datetime import datetime
    raw = message.text.strip()
    try:
        datetime.strptime(raw, "%H:%M")
    except ValueError:
        await message.answer("Неверный формат. Введите время как <code>ЧЧ:ММ</code>:", parse_mode="HTML")
        return
    await state.update_data(session_time=raw)
    await state.set_state(AddScheduleStates.duration)
    await message.answer("Длительность в минутах (или /skip — 50 мин):")


@router.message(AddScheduleStates.duration)
async def fsm_schedule_duration(message: Message, state: FSMContext) -> None:
    raw = message.text.strip()
    duration = 50
    if raw != "/skip":
        if not raw.isdigit() or not (10 <= int(raw) <= 240):
            await message.answer("Введите число от 10 до 240 (или /skip):")
            return
        duration = int(raw)
    await state.update_data(duration=duration)
    await state.set_state(AddScheduleStates.notes)
    await message.answer("Заметки к сеансам (или /skip):")


@router.message(AddScheduleStates.notes)
async def fsm_schedule_notes(message: Message, state: FSMContext) -> None:
    notes = None if message.text.strip() == "/skip" else message.text.strip()
    data = await state.get_data()

    async with async_session_factory() as db:
        schedule_repo = ScheduleRepository(db)
        session_repo = SessionRepository(db)

        schedule = await schedule_repo.create(
            client_id=data["selected_client_id"],
            day_of_week=data["day_of_week"],
            session_time=data["session_time"],
            duration_minutes=data["duration"],
            notes=notes,
        )
        # Сразу генерируем сеансы на 8 недель вперёд
        count = await generate_for_schedule(schedule, session_repo)

    await state.clear()
    day = DAYS_RU[schedule.day_of_week]
    await message.answer(
        f"✅ <b>Расписание создано!</b>\n\n"
        f"{_schedule_info_text(schedule)}\n\n"
        f"📆 Создано сеансов: <b>{count}</b> (на 8 недель вперёд)",
        parse_mode="HTML",
        reply_markup=get_schedule_actions_keyboard(schedule),
    )


# ---------------------------------------------------------------------------
# Управление расписанием
# ---------------------------------------------------------------------------

@router.callback_query(F.data.startswith("schedule:toggle:"))
async def cb_toggle_schedule(query: CallbackQuery) -> None:
    schedule_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        repo = ScheduleRepository(db)
        schedule = await repo.get_by_id(schedule_id)
        if not schedule:
            await query.answer("Расписание не найдено.", show_alert=True)
            return
        schedule = await repo.update(schedule_id, is_active=not schedule.is_active)
    status = "возобновлено ▶️" if schedule.is_active else "приостановлено ⏸"
    await query.message.edit_text(
        _schedule_info_text(schedule),
        parse_mode="HTML",
        reply_markup=get_schedule_actions_keyboard(schedule),
    )
    await query.answer(f"Расписание {status}")


@router.callback_query(F.data.startswith("schedule:cancel_all:"))
async def cb_cancel_all_confirm(query: CallbackQuery) -> None:
    schedule_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        schedule = await ScheduleRepository(db).get_by_id(schedule_id)
    if not schedule:
        await query.answer("Не найдено.", show_alert=True)
        return
    day = DAYS_SHORT_RU[schedule.day_of_week]
    await query.message.edit_text(
        f"⚠️ Отменить все будущие сеансы расписания\n"
        f"<b>{schedule.client.name} — {day} {schedule.session_time}</b>?\n\n"
        f"Само расписание останется, новые сеансы создаваться не будут.",
        parse_mode="HTML",
        reply_markup=get_confirm_delete_keyboard(
            "schedule_cancel", schedule_id, f"schedule:view:{schedule_id}"
        ),
    )
    await query.answer()


@router.callback_query(F.data.startswith("schedule_cancel:confirm_delete:"))
async def cb_cancel_all_execute(query: CallbackQuery) -> None:
    schedule_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        session_repo = SessionRepository(db)
        schedule_repo = ScheduleRepository(db)
        cancelled = await session_repo.cancel_future_by_schedule(schedule_id)
        schedule = await schedule_repo.update(schedule_id, is_active=False)
    await query.message.edit_text(
        f"❌ Отменено <b>{cancelled}</b> сеансов. Расписание приостановлено.\n\n"
        f"{_schedule_info_text(schedule)}",
        parse_mode="HTML",
        reply_markup=get_schedule_actions_keyboard(schedule),
    )
    await query.answer()


@router.callback_query(F.data.startswith("schedule:delete:"))
async def cb_delete_schedule_confirm(query: CallbackQuery) -> None:
    schedule_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        schedule = await ScheduleRepository(db).get_by_id(schedule_id)
    if not schedule:
        await query.answer("Не найдено.", show_alert=True)
        return
    day = DAYS_SHORT_RU[schedule.day_of_week]
    await query.message.edit_text(
        f"⚠️ Удалить расписание <b>{schedule.client.name} — {day} {schedule.session_time}</b>?\n\n"
        f"Все будущие сеансы по нему будут отменены.",
        parse_mode="HTML",
        reply_markup=get_confirm_delete_keyboard(
            "schedule", schedule_id, f"schedule:view:{schedule_id}"
        ),
    )
    await query.answer()


@router.callback_query(F.data.startswith("schedule:confirm_delete:"))
async def cb_delete_schedule_execute(query: CallbackQuery) -> None:
    schedule_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        session_repo = SessionRepository(db)
        schedule_repo = ScheduleRepository(db)
        schedule = await schedule_repo.get_by_id(schedule_id)
        client_id = schedule.client_id if schedule else None
        cancelled = await session_repo.cancel_future_by_schedule(schedule_id)
        await schedule_repo.delete(schedule_id)
    await query.message.edit_text(
        f"🗑 Расписание удалено. Отменено сеансов: {cancelled}.",
        reply_markup=get_client_actions_keyboard(client_id) if client_id else get_admin_main_keyboard(),
    )
    await query.answer()
