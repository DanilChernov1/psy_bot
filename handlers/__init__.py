from aiogram import Router

from .admin_clients import router as clients_router
from .admin_schedules import router as schedules_router
from .admin_sessions import router as sessions_router
from .client_callbacks import router as client_callbacks_router
from .common import router as common_router

__all__ = [
    "common_router",
    "clients_router",
    "sessions_router",
    "schedules_router",
    "client_callbacks_router",
]
