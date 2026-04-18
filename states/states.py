from aiogram.fsm.state import State, StatesGroup


class AddClientStates(StatesGroup):
    name = State()
    phone = State()
    notification_channel = State()
    telegram_id = State()
    vk_id = State()
    notes = State()


class EditClientStates(StatesGroup):
    select_field = State()
    new_value = State()
    # Промежуточное состояние для смены канала уведомлений
    new_channel = State()


class AddSessionStates(StatesGroup):
    select_client = State()
    date = State()
    time = State()
    duration = State()
    notes = State()


class AddScheduleStates(StatesGroup):
    select_client = State()
    day_of_week = State()
    time = State()
    duration = State()
    notes = State()
