"""Commandes publiques de statistiques et de saisons."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from game.texts import Texts, achievements_spec, history_spec, leaderboard_spec, profile_spec, season_spec
from game.achievements import load_achievements

ROOT = Path(__file__).resolve().parents[1]


class StatsCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.texts = Texts.load(ROOT / "config" / "mj.yaml")
        role_config = __import__("game.engine", fromlist=["load_config"]).load_config(ROOT / "config" / "roles.yaml")
        self.roles = {k: v.name for k, v in role_config.roles.items()}
        self.roles["vole"] = role_config.timers.voleur.victim_role_name
        self.roles["maudit"] = role_config.timers.voleur.cursed_role_name
        self.roles.setdefault("super_heros", "Super-héros")  # rôle retiré, présent dans l'historique
        self.achievements = load_achievements(ROOT / "config" / "achievements.yaml")

    def send(self, spec):
        embed = discord.Embed(title=spec.title[:256], description=spec.description[:4096], color=0x2ECC71)
        for name, value, inline in spec.fields[:25]: embed.add_field(name=name[:256], value=value[:1024] or "—", inline=inline)
        return embed

    async def fail(self, interaction):
        await interaction.response.send_message("Aucune donnée disponible.", ephemeral=True)

    @app_commands.command(name="classement", description="Classement de la saison")
    async def classement(self, interaction: discord.Interaction, saison: int | None = None):
        season = await self.bot.storage.current_season(dt.datetime.now(dt.timezone.utc)) if saison is None else await self.bot.storage.season(saison)
        if season is None: return await self.fail(interaction)
        rows = await self.bot.storage.leaderboard(season.id)
        await interaction.response.send_message(embed=self.send(leaderboard_spec(season, rows, self.texts)))

    @app_commands.command(name="profil", description="Statistiques d'un joueur")
    async def profil(self, interaction: discord.Interaction, joueur: discord.Member | None = None, toutes_saisons: bool = False):
        member = joueur or interaction.user
        season = None if toutes_saisons else (await self.bot.storage.current_season(dt.datetime.now(dt.timezone.utc))).id
        profile = await self.bot.storage.profile(member.id, season)
        if profile is None: return await self.fail(interaction)
        unlocked = await self.bot.storage.achievements_of(member.id)
        await interaction.response.send_message(embed=self.send(profile_spec(profile, self.roles, len(unlocked), self.texts, toutes_saisons)))

    @app_commands.command(name="historique", description="Dernières parties")
    async def historique(self, interaction: discord.Interaction, joueur: discord.Member | None = None):
        games = await self.bot.storage.history(10, (joueur or interaction.user).id)
        await interaction.response.send_message(embed=self.send(history_spec(games, self.roles, self.texts)))

    @app_commands.command(name="succes", description="Succès d'un joueur")
    async def succes(self, interaction: discord.Interaction, joueur: discord.Member | None = None):
        unlocked = await self.bot.storage.achievements_of((joueur or interaction.user).id)
        await interaction.response.send_message(embed=self.send(achievements_spec(self.achievements, unlocked, self.texts)))

    @app_commands.command(name="saison", description="Saison en cours")
    async def saison(self, interaction: discord.Interaction):
        current = await self.bot.storage.current_season(dt.datetime.now(dt.timezone.utc))
        await interaction.response.send_message(embed=self.send(season_spec(current, self.texts)))

    @app_commands.command(name="nouvelle-saison", description="Démarre une nouvelle saison")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def nouvelle_saison(self, interaction: discord.Interaction, nom: str):
        season, podium = await self.bot.storage.start_new_season(nom, dt.datetime.now(dt.timezone.utc))
        summary = "\n".join(f"{i}. {p.name} — {p.points} pts" for i, p in enumerate(podium, 1)) or self.texts.get("stats_none")
        await interaction.response.send_message(embed=discord.Embed(title="Podium de la saison close", description=summary, color=0xF1C40F))
        await interaction.followup.send(embed=self.send(season_spec(season, self.texts)))


async def setup(bot):
    await bot.add_cog(StatsCog(bot))
