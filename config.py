import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")

# Telegram-ники администраторов (без @), через запятую
# Например: ADMIN_USERNAMES=ivanova_psych,petrov_doctor
ADMIN_USERNAMES: list[str] = [
    x.strip().lstrip("@").lower()
    for x in os.getenv("ADMIN_USERNAMES", "").split(",")
    if x.strip()
]

VK_TOKEN: str = os.getenv("VK_TOKEN", "")
VK_GROUP_ID: int = int(os.getenv("VK_GROUP_ID", "0"))
DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./psy_bot.db")
TIMEZONE: str = os.getenv("TIMEZONE", "Europe/Moscow")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN не задан в .env файле")

if not ADMIN_USERNAMES:
    raise RuntimeError("ADMIN_USERNAMES не задан в .env файле")
