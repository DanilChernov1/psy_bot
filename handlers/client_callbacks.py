"""
Обработка ответов клиентов на уведомления о сеансах.
Доступно всем пользователям (не требует AdminMiddleware).
"""
import logging

from aiogram import F, Router
from aiogram.types import CallbackQuery

from database import async_session_factory
from database.models import SessionStatus
from database.repository import AdminUserRepository, SessionRepository

logger = logging.getLogger(__name__)
router = Router()


@router.callback_query(F.data.startswith("session_reply:"))
async def cb_session_reply(query: CallbackQuery) -> None:
    """
    Клиент нажал кнопку «Подтвердить» или «Отменить» в уведомлении за 24 часа.
    Формат callback_data: session_reply:<action>:<session_id>
    """
    _, action, session_id_str = query.data.split(":")
    session_id = int(session_id_str)
    user_id = query.from_user.id

    async with async_session_factory() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)

        if not session:
            await query.answer("Сеанс не найден.", show_alert=True)
            return

        # Проверяем, что именно этот клиент отвечает
        if session.client.telegram_id != user_id:
            await query.answer(
                "Это уведомление предназначено другому пользователю.",
                show_alert=True,
            )
            return

        if session.status != SessionStatus.PENDING:
            status_text = {
                SessionStatus.CONFIRMED: "уже подтверждён ✅",
                SessionStatus.CANCELLED: "уже отменён ❌",
                SessionStatus.COMPLETED: "уже завершён ✔️",
            }.get(session.status, "обновлён")
            await query.answer(f"Сеанс {status_text}", show_alert=True)
            return

        if action == "confirm":
            new_status = SessionStatus.CONFIRMED
            client_reply = (
                "✅ <b>Сеанс подтверждён!</b>\n\n"
                f"Ждём вас {session.scheduled_at.strftime('%d.%m.%Y')} "
                f"в {session.scheduled_at.strftime('%H:%M')}.\n"
                "До встречи! 🙂"
            )
            admin_notify = (
                f"✅ Клиент <b>{session.client.name}</b> "
                f"<b>подтвердил</b> сеанс "
                f"{session.scheduled_at.strftime('%d.%m.%Y %H:%M')}"
            )
        else:
            new_status = SessionStatus.CANCELLED
            client_reply = (
                "❌ <b>Сеанс отменён.</b>\n\n"
                "Если вы хотите перенести запись — свяжитесь с психологом."
            )
            admin_notify = (
                f"❌ Клиент <b>{session.client.name}</b> "
                f"<b>отменил</b> сеанс "
                f"{session.scheduled_at.strftime('%d.%m.%Y %H:%M')}"
            )

        await repo.update(session_id, status=new_status)

        async with async_session_factory() as db2:
            admin_ids = await AdminUserRepository(db2).get_all_chat_ids()

    # Обновляем сообщение клиента (убираем кнопки)
    await query.message.edit_text(client_reply, parse_mode="HTML")
    await query.answer()

    # Уведомляем всех администраторов
    for admin_id in admin_ids:
        try:
            await query.bot.send_message(admin_id, admin_notify, parse_mode="HTML")
        except Exception as e:
            logger.error("Не удалось уведомить администратора %d: %s", admin_id, e)
