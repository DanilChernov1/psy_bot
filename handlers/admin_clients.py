"""
Управление клиентами: просмотр, добавление, редактирование, удаление.
Все хендлеры защищены AdminMiddleware.
"""
import secrets

from aiogram import F, Router
from services.vk import VkService
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from database import async_session_factory
from database.models import NotificationChannel
from database.repository import ClientRepository
from keyboards import (
    get_admin_main_keyboard,
    get_client_actions_keyboard,
    get_clients_list_keyboard,
    get_confirm_delete_keyboard,
    get_edit_client_keyboard,
    get_notification_channel_keyboard,
)
from middlewares import AdminMiddleware
from states import AddClientStates, EditClientStates

router = Router()
router.message.middleware(AdminMiddleware())
router.callback_query.middleware(AdminMiddleware())


# ---------------------------------------------------------------------------
# Утилиты
# ---------------------------------------------------------------------------

CHANNEL_LABELS = {
    NotificationChannel.TELEGRAM: "Telegram",
    NotificationChannel.VK: "ВКонтакте",
    NotificationChannel.BOTH: "Telegram + ВКонтакте",
}


def _client_info_text(client) -> str:
    channel = CHANNEL_LABELS.get(client.notification_channel, "—")
    status = "активен ✅" if client.is_active else "отключён 🔴"
    tg_parts = []
    if client.telegram_username:
        tg_parts.append(f"@{client.telegram_username}")
    if client.telegram_id:
        linked = "привязан ✅" if client.telegram_id else ""
        tg_parts.append(linked)
    else:
        tg_parts.append("не писал боту ⏳")
    tg = " — ".join(tg_parts) if tg_parts else "не указан"
    vk = str(client.vk_id) if client.vk_id else "не указан"
    phone = client.phone or "не указан"
    notes = client.notes or "—"
    return (
        f"👤 <b>{client.name}</b>  [#{client.id}]\n\n"
        f"📱 Телефон: {phone}\n"
        f"🔔 Канал: {channel}\n"
        f"💬 Telegram: {tg}\n"
        f"💙 VK ID: {vk}\n"
        f"📝 Заметки: {notes}\n"
        f"⚙️ Статус: {status}"
    )


# ---------------------------------------------------------------------------
# Список клиентов
# ---------------------------------------------------------------------------

@router.message(Command("clients"))
async def cmd_clients(message: Message) -> None:
    async with async_session_factory() as db:
        repo = ClientRepository(db)
        clients = await repo.get_all()
    if not clients:
        await message.answer(
            "Список клиентов пуст.\nДобавьте первого клиента через /add_client",
            reply_markup=get_admin_main_keyboard(),
        )
        return
    await message.answer(
        f"👥 <b>Клиенты ({len(clients)})</b>",
        parse_mode="HTML",
        reply_markup=get_clients_list_keyboard(clients),
    )


@router.callback_query(F.data == "admin:clients")
async def cb_clients_list(query: CallbackQuery) -> None:
    async with async_session_factory() as db:
        repo = ClientRepository(db)
        clients = await repo.get_all()
    text = f"👥 <b>Клиенты ({len(clients)})</b>" if clients else "Список клиентов пуст."
    await query.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=get_clients_list_keyboard(clients),
    )
    await query.answer()


@router.callback_query(F.data == "admin:menu")
async def cb_admin_menu(query: CallbackQuery) -> None:
    await query.message.edit_text(
        "🏠 Главное меню", reply_markup=get_admin_main_keyboard()
    )
    await query.answer()


# ---------------------------------------------------------------------------
# Просмотр клиента
# ---------------------------------------------------------------------------

@router.callback_query(F.data.startswith("client:view:"))
async def cb_view_client(query: CallbackQuery) -> None:
    client_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        repo = ClientRepository(db)
        client = await repo.get_by_id(client_id)
    if not client:
        await query.answer("Клиент не найден.", show_alert=True)
        return
    await query.message.edit_text(
        _client_info_text(client),
        parse_mode="HTML",
        reply_markup=get_client_actions_keyboard(client_id),
    )
    await query.answer()


# ---------------------------------------------------------------------------
# Добавление клиента (FSM)
# ---------------------------------------------------------------------------

@router.message(Command("add_client"))
async def cmd_add_client(message: Message, state: FSMContext) -> None:
    await state.set_state(AddClientStates.name)
    await message.answer(
        "➕ <b>Новый клиент</b>\n\nВведите имя клиента:\n"
        "<i>Для отмены нажмите /cancel</i>",
        parse_mode="HTML",
    )


@router.callback_query(F.data == "admin:add_client")
async def cb_add_client(query: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AddClientStates.name)
    await query.message.edit_text(
        "➕ <b>Новый клиент</b>\n\nВведите имя клиента:\n"
        "<i>Для отмены — /cancel</i>",
        parse_mode="HTML",
    )
    await query.answer()


@router.message(AddClientStates.name)
async def fsm_client_name(message: Message, state: FSMContext) -> None:
    name = message.text.strip()
    if len(name) < 2:
        await message.answer("Имя слишком короткое. Попробуйте ещё раз:")
        return
    await state.update_data(name=name)
    await state.set_state(AddClientStates.phone)
    await message.answer(
        f"📱 Введите телефон <b>{name}</b> (или /skip):", parse_mode="HTML"
    )


@router.message(AddClientStates.phone)
async def fsm_client_phone(message: Message, state: FSMContext) -> None:
    phone = None if message.text.strip() == "/skip" else message.text.strip()
    await state.update_data(phone=phone)
    await state.set_state(AddClientStates.notification_channel)
    await message.answer(
        "🔔 Выберите канал уведомлений:",
        reply_markup=get_notification_channel_keyboard(),
    )


@router.callback_query(AddClientStates.notification_channel, F.data.startswith("channel:"))
async def fsm_client_channel(query: CallbackQuery, state: FSMContext) -> None:
    channel_str = query.data.split(":")[1]
    channel = NotificationChannel(channel_str)
    await state.update_data(notification_channel=channel)

    if channel in (NotificationChannel.TELEGRAM, NotificationChannel.BOTH):
        await state.set_state(AddClientStates.telegram_id)
        await query.message.edit_text(
            "💬 Введите Telegram-ник клиента:\n\n"
            "Например: <code>@ivan_petrov</code>\n\n"
            "Бот автоматически привяжет аккаунт, когда клиент напишет /start.\n"
            "Или /skip — добавить позже.",
            parse_mode="HTML",
        )
    elif channel == NotificationChannel.VK:
        await state.set_state(AddClientStates.vk_id)
        await query.message.edit_text(
            "💙 Введите ВКонтакте-ник клиента:\n\n"
            "Например: <code>@ivan_petrov</code> или <code>ivan_petrov</code>\n\n"
            "Или /skip — добавить позже.",
            parse_mode="HTML",
        )
    await query.answer()


@router.message(AddClientStates.telegram_id)
async def fsm_client_tg_username(message: Message, state: FSMContext) -> None:
    text = message.text.strip()
    telegram_username = None
    if text != "/skip":
        # Принимаем как @username так и просто username
        username = text.lstrip("@").lower()
        if not username or " " in username:
            await message.answer(
                "Неверный формат. Введите ник в виде <code>@username</code> (или /skip):",
                parse_mode="HTML",
            )
            return
        telegram_username = username
    await state.update_data(telegram_username=telegram_username)

    data = await state.get_data()
    if data.get("notification_channel") == NotificationChannel.BOTH:
        await state.set_state(AddClientStates.vk_id)
        await message.answer(
            "💙 Введите ВКонтакте-ник клиента:\n\n"
            "Например: <code>@ivan_petrov</code>\n\nИли /skip:",
            parse_mode="HTML",
        )
    else:
        await state.set_state(AddClientStates.notes)
        await message.answer("📝 Добавьте заметки о клиенте (или /skip):")


@router.message(AddClientStates.vk_id)
async def fsm_client_vk_username(message: Message, state: FSMContext) -> None:
    text = message.text.strip()
    vk_id = None
    if text != "/skip":
        screen_name = text.lstrip("@")
        wait_msg = await message.answer("🔍 Ищу пользователя ВКонтакте...")
        vk = VkService()
        vk_id = await vk.resolve_username(screen_name)
        await wait_msg.delete()
        if vk_id is None:
            await message.answer(
                f"❌ Пользователь <code>@{screen_name}</code> не найден в ВКонтакте.\n\n"
                "Проверьте ник и попробуйте снова (или /skip):",
                parse_mode="HTML",
            )
            return
        await message.answer(f"✅ Найден VK ID: <code>{vk_id}</code>", parse_mode="HTML")

    await state.update_data(vk_id=vk_id)
    await state.set_state(AddClientStates.notes)
    await message.answer("📝 Добавьте заметки о клиенте (или /skip):")


@router.message(AddClientStates.notes)
async def fsm_client_notes(message: Message, state: FSMContext) -> None:
    notes = None if message.text.strip() == "/skip" else message.text.strip()
    data = await state.get_data()

    # Генерируем уникальный код-приглашение для привязки Telegram
    link_code = secrets.token_urlsafe(8)

    async with async_session_factory() as db:
        repo = ClientRepository(db)
        client = await repo.create(
            name=data["name"],
            phone=data.get("phone"),
            telegram_username=data.get("telegram_username"),
            vk_id=data.get("vk_id"),
            notification_channel=data["notification_channel"],
            notes=notes,
            link_code=link_code,
        )

    await state.clear()

    extra = ""
    if client.telegram_username:
        bot_info = await message.bot.get_me()
        extra = (
            f"\n\n💡 Когда <b>@{client.telegram_username}</b> напишет "
            f"<code>/start</code> боту @{bot_info.username} — "
            f"аккаунт привяжется автоматически."
        )

    await message.answer(
        f"✅ <b>Клиент добавлен!</b>\n\n{_client_info_text(client)}{extra}",
        parse_mode="HTML",
        reply_markup=get_client_actions_keyboard(client.id),
    )


# ---------------------------------------------------------------------------
# Редактирование клиента (FSM)
# ---------------------------------------------------------------------------

@router.callback_query(F.data.startswith("client:edit:"))
async def cb_edit_client(query: CallbackQuery) -> None:
    client_id = int(query.data.split(":")[2])
    await query.message.edit_text(
        "✏️ Что хотите изменить?",
        reply_markup=get_edit_client_keyboard(client_id),
    )
    await query.answer()


@router.callback_query(F.data.startswith("edit_client:"))
async def cb_edit_client_field(query: CallbackQuery, state: FSMContext) -> None:
    _, client_id_str, field = query.data.split(":")
    client_id = int(client_id_str)

    if field == "channel":
        await state.set_state(EditClientStates.new_channel)
        await state.update_data(editing_client_id=client_id, editing_field=field)
        await query.message.edit_text(
            "🔔 Выберите новый канал уведомлений:",
            reply_markup=get_notification_channel_keyboard(),
        )
    else:
        prompts = {
            "name": "Введите новое имя:",
            "phone": "Введите новый телефон (или /skip для удаления):",
            "telegram_username": "Введите новый Telegram-ник (@username) или /skip для удаления:",
            "vk_username": "Введите новый ВКонтакте-ник (@username) или /skip для удаления:",
            "notes": "Введите новые заметки (или /skip для удаления):",
        }
        await state.set_state(EditClientStates.new_value)
        await state.update_data(editing_client_id=client_id, editing_field=field)
        await query.message.edit_text(prompts.get(field, "Введите новое значение:"))
    await query.answer()


@router.message(EditClientStates.new_value)
async def fsm_edit_client_value(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    client_id: int = data["editing_client_id"]
    field: str = data["editing_field"]
    raw = message.text.strip()

    update_kwargs: dict = {}

    if field == "telegram_username":
        if raw == "/skip":
            # Сбрасываем и username и привязанный id
            update_kwargs = {"telegram_username": None, "telegram_id": None}
        else:
            update_kwargs["telegram_username"] = raw.lstrip("@").lower()
            update_kwargs["telegram_id"] = None  # сбрасываем старую привязку

    elif field == "vk_username":
        if raw == "/skip":
            update_kwargs["vk_id"] = None
        else:
            wait_msg = await message.answer("🔍 Ищу пользователя ВКонтакте...")
            vk_id = await VkService().resolve_username(raw.lstrip("@"))
            await wait_msg.delete()
            if vk_id is None:
                await message.answer(
                    f"❌ Пользователь <code>@{raw.lstrip('@')}</code> не найден. Попробуйте снова:",
                    parse_mode="HTML",
                )
                return
            update_kwargs["vk_id"] = vk_id

    elif raw == "/skip":
        update_kwargs[field] = None
    else:
        update_kwargs[field] = raw

    async with async_session_factory() as db:
        repo = ClientRepository(db)
        client = await repo.update(client_id, **update_kwargs)

    await state.clear()
    await message.answer(
        f"✅ Данные обновлены.\n\n{_client_info_text(client)}",
        parse_mode="HTML",
        reply_markup=get_client_actions_keyboard(client_id),
    )


@router.callback_query(EditClientStates.new_channel, F.data.startswith("channel:"))
async def fsm_edit_client_channel(query: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    client_id: int = data["editing_client_id"]
    channel = NotificationChannel(query.data.split(":")[1])

    async with async_session_factory() as db:
        repo = ClientRepository(db)
        client = await repo.update(client_id, notification_channel=channel)

    await state.clear()
    await query.message.edit_text(
        f"✅ Канал уведомлений обновлён.\n\n{_client_info_text(client)}",
        parse_mode="HTML",
        reply_markup=get_client_actions_keyboard(client_id),
    )
    await query.answer()


# ---------------------------------------------------------------------------
# Удаление клиента
# ---------------------------------------------------------------------------

@router.callback_query(F.data.startswith("client:delete:"))
async def cb_delete_client(query: CallbackQuery) -> None:
    client_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        repo = ClientRepository(db)
        client = await repo.get_by_id(client_id)
    if not client:
        await query.answer("Клиент не найден.", show_alert=True)
        return
    await query.message.edit_text(
        f"⚠️ Удалить клиента <b>{client.name}</b>?\n\n"
        "Все его сеансы также будут удалены. Это действие необратимо.",
        parse_mode="HTML",
        reply_markup=get_confirm_delete_keyboard(
            "client", client_id, f"client:view:{client_id}"
        ),
    )
    await query.answer()


@router.callback_query(F.data.startswith("client:confirm_delete:"))
async def cb_confirm_delete_client(query: CallbackQuery) -> None:
    client_id = int(query.data.split(":")[2])
    async with async_session_factory() as db:
        repo = ClientRepository(db)
        client = await repo.get_by_id(client_id)
        name = client.name if client else "Неизвестный"
        deleted = await repo.delete(client_id)

    if deleted:
        await query.message.edit_text(
            f"🗑 Клиент <b>{name}</b> удалён.",
            parse_mode="HTML",
            reply_markup=get_admin_main_keyboard(),
        )
    else:
        await query.answer("Не удалось удалить клиента.", show_alert=True)
    await query.answer()


# ---------------------------------------------------------------------------
# Отмена любого FSM
# ---------------------------------------------------------------------------

@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    current = await state.get_state()
    if current:
        await state.clear()
        await message.answer("❌ Действие отменено.", reply_markup=get_admin_main_keyboard())
    else:
        await message.answer("Нечего отменять.", reply_markup=get_admin_main_keyboard())
