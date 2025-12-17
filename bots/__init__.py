"""Bot registry for the Cloud Run service."""

from __future__ import annotations

from typing import Dict

from .base import BotError
from . import redaktion


class BotDescriptor:
    """Meta-information for routing & documentation."""

    def __init__(self, slug: str, module):
        self.slug = slug
        self.module = module
        self.description = getattr(module, "DESCRIPTION", slug)

    def run(self):
        return self.module.run()


BOT_REGISTRY: Dict[str, BotDescriptor] = {
    "redaktion": BotDescriptor("redaktion", redaktion),
}


def get_bot(slug: str) -> BotDescriptor | None:
    return BOT_REGISTRY.get(slug)


def list_bots() -> Dict[str, str]:
    return {slug: desc.description for slug, desc in BOT_REGISTRY.items()}


__all__ = ["BotError", "get_bot", "list_bots", "BOT_REGISTRY"]
