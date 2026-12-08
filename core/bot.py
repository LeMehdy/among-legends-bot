"""Bot principal : charge un cog par module et synchronise les slash commands."""

from __future__ import annotations

import logging

import discord
from discord.ext import commands

from core.settings import Settings

log = logging.getLogger(__name__)

EXTENSIONS: tuple[str, ...] = (
    "core.cog",
)


class AmongLegendsBot(commands.Bot):
    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.default()
        intents.members = True
        super().__init__(command_prefix=commands.when_mentioned, intents=intents)
        self.settings = settings

    async def setup_hook(self) -> None:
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
