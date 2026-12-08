"""Cog core : commandes utilitaires."""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands


class Core(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="ping", description="Vérifie que le maître du jeu est réveillé")
    async def ping(self, interaction: discord.Interaction) -> None:
        latency_ms = round(self.bot.latency * 1000)
        await interaction.response.send_message(
            f"🏓 Pong. {latency_ms} ms de latence, skibidi le serveur est vivant."
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Core(bot))
