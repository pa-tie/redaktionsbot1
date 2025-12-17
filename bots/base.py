"""Shared bot utilities."""

from typing import Any, Dict


class BotError(Exception):
    """Raised when a bot cannot finish its task."""

    def __init__(self, message: str, status_code: int = 400, payload: Dict[str, Any] | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload or {"error": message}


class BotResponse(dict):
    """Simple dict subclass for clarity."""

    @classmethod
    def preview(cls, bot: str, text: str) -> "BotResponse":
        return cls({"bot": bot, "preview": text})

    @classmethod
    def ok(cls, bot: str) -> "BotResponse":
        return cls({"bot": bot, "ok": True})
