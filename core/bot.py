"""Bot principal : charge un cog par module et synchronise les slash commands."""

from __future__ import annotations

import logging

import discord
from discord.ext import commands

from core.settings import Settings
from game.storage import Storage

log = logging.getLogger(__name__)

EXTENSIONS: tuple[str, ...] = (
    "core.cog",
    "game.cog",
    "game.stats_cog",
    "music.cog",
    "riot.cog",
)


class AmongLegendsBot(commands.Bot):
    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.default()
        intents.members = True
        super().__init__(command_prefix=commands.when_mentioned, intents=intents)
        self.settings = settings

    async def setup_hook(self) -> None:
        self.storage = await Storage.open(self.settings.db_path)
        for ext in EXTENSIONS:
            await self.load_extension(ext)
        if self.settings.guild_id:
            guild = discord.Object(id=self.settings.guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
        else:
            synced = await self.tree.sync()
        log.info("%d slash commands synchronisées", len(synced))

    async def on_ready(self) -> None:
        log.info("Connecté en tant que %s", self.user)

    async def close(self) -> None:
        storage = getattr(self, "storage", None)
        if storage is not None:
            await storage.close()
        await super().close()
