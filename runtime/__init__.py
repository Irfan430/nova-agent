from runtime.settings import SettingsManager
from runtime.telegram import TelegramBridge
from runtime.types import ChatMessage, RuntimeSettings, TaskRun, ToolEvent


def __getattr__(name):
    if name == "NovaAppController":
        from runtime.controller import NovaAppController
        return NovaAppController
    raise AttributeError(name)

__all__ = [
    "ChatMessage",
    "NovaAppController",
    "RuntimeSettings",
    "SettingsManager",
    "TaskRun",
    "TelegramBridge",
    "ToolEvent",
]
