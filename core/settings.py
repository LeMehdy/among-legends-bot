"""Lecture de la configuration depuis l'environnement (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping


class SettingsError(ValueError):
    """Configuration manquante ou invalide."""


@dataclass(frozen=True)
class Settings:
    token: str
    guild_id: int | None
    db_path: str = "data/among_legends.db"
    spectator_channel_id: int | None = None


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    token = env.get("DISCORD_TOKEN", "").strip()
    if not token:
        raise SettingsError("DISCORD_TOKEN manquant dans le .env")
    raw_guild = env.get("GUILD_ID", "").strip()
    if raw_guild and not raw_guild.isdigit():
        raise SettingsError(f"GUILD_ID invalide : {raw_guild!r}")
    db_path = env.get("DB_PATH", "data/among_legends.db").strip() or "data/among_legends.db"
    raw_spectator = env.get("SPECTATOR_CHANNEL_ID", "").strip()
    if raw_spectator and not raw_spectator.isdigit():
        raise SettingsError(f"SPECTATOR_CHANNEL_ID invalide : {raw_spectator!r}")
    return Settings(token=token, guild_id=int(raw_guild) if raw_guild else None, db_path=db_path, spectator_channel_id=int(raw_spectator) if raw_spectator else None)
