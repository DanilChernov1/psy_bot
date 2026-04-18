"""
Отправка и получение сообщений через VK API.

Требования:
  - Сообщество ВКонтакте с включёнными сообщениями.
  - Токен сообщества с правом «Сообщения» (messages).
  - Клиент должен написать сообществу первым (иначе ВКонтакте блокирует исходящие).

Документация: https://dev.vk.com/ru/method/messages.send
"""
import logging
import random
from typing import Optional

import aiohttp

import config

logger = logging.getLogger(__name__)

VK_API_BASE = "https://api.vk.com/method"
VK_API_VERSION = "5.131"

_CONFIRM_WORDS = {"+", "да", "ДА", "Да", "yes", "YES", "Yes"}
_CANCEL_WORDS = {"-", "нет", "НЕТ", "Нет", "no", "NO", "No"}


class VkService:
    def __init__(self, token: str = "") -> None:
        self._token = token or config.VK_TOKEN

    @property
    def is_configured(self) -> bool:
        return bool(self._token)

    async def resolve_username(self, screen_name: str) -> Optional[int]:
        """
        Резолвит @ник ВКонтакте в числовой user_id.
        Возвращает None если пользователь не найден или токен не настроен.
        """
        if not self.is_configured:
            return None

        params = {
            "screen_name": screen_name.lstrip("@"),
            "access_token": self._token,
            "v": VK_API_VERSION,
        }
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{VK_API_BASE}/utils.resolveScreenName", params=params
                ) as resp:
                    data = await resp.json()

            if "error" in data:
                logger.error("VK resolve ошибка: %s", data["error"].get("error_msg"))
                return None

            obj = data.get("response", {})
            if obj.get("type") == "user":
                return int(obj["object_id"])

            logger.warning("VK: @%s не является пользователем (type=%s)", screen_name, obj.get("type"))
            return None

        except Exception as e:
            logger.exception("Исключение при резолве VK username @%s: %s", screen_name, e)
            return None

    async def send_message(self, vk_user_id: int, text: str) -> bool:
        """
        Отправить текстовое сообщение VK-пользователю от имени сообщества.
        Возвращает True при успехе.
        """
        if not self.is_configured:
            logger.warning(
                "VK_TOKEN не настроен — сообщение для vk_id=%d не отправлено",
                vk_user_id,
            )
            return False

        params = {
            "user_id": vk_user_id,
            "message": text,
            "random_id": random.randint(1, 2**31),
            "access_token": self._token,
            "v": VK_API_VERSION,
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{VK_API_BASE}/messages.send", data=params
                ) as resp:
                    data = await resp.json()

            if "error" in data:
                err = data["error"]
                logger.error(
                    "VK API ошибка при отправке vk_id=%d: [%d] %s",
                    vk_user_id,
                    err.get("error_code"),
                    err.get("error_msg"),
                )
                return False

            logger.info("VK сообщение отправлено vk_id=%d", vk_user_id)
            return True

        except Exception as e:
            logger.exception("Исключение при отправке VK сообщения vk_id=%d: %s", vk_user_id, e)
            return False


class VkLongpoll:
    """
    Получение входящих сообщений сообщества через VK Community Longpoll API.
    Документация: https://dev.vk.com/api/bots-long-poll/getting-started
    """

    def __init__(self, token: str, group_id: int) -> None:
        self._token = token
        self._group_id = group_id
        self._server: str = ""
        self._key: str = ""
        self._ts: str = ""

    async def _get_server(self) -> None:
        params = {
            "group_id": self._group_id,
            "access_token": self._token,
            "v": VK_API_VERSION,
        }
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{VK_API_BASE}/groups.getLongPollServer", params=params
            ) as resp:
                data = await resp.json()
        if "error" in data:
            raise RuntimeError(f"VK getLongPollServer: {data['error'].get('error_msg')}")
        r = data["response"]
        self._server = r["server"]
        self._key = r["key"]
        self._ts = str(r["ts"])
        logger.info("VK Longpoll сервер получен: ts=%s", self._ts)

    async def poll(self) -> list[dict]:
        """Один long-poll запрос (wait=25 сек). Возвращает список событий."""
        if not self._server:
            await self._get_server()

        params = {"act": "a_check", "key": self._key, "ts": self._ts, "wait": 25}
        try:
            timeout = aiohttp.ClientTimeout(total=35)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(self._server, params=params) as resp:
                    data = await resp.json()
        except Exception as e:
            logger.warning("VK Longpoll poll ошибка: %s — переподключение", e)
            self._server = ""
            return []

        failed = data.get("failed")
        if failed == 1:
            self._ts = str(data["ts"])
            return []
        if failed in (2, 3):
            logger.warning("VK Longpoll failed=%d — переподключение", failed)
            self._server = ""
            return []

        self._ts = str(data["ts"])
        return data.get("updates", [])
