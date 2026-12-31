"""Lecture de la configuration depuis l'environnement (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping


class SettingsError(ValueError):
    """Configuration manquante ou invalide."""


RIOT_REGIONS = ("europe", "americas", "asia", "sea")


@dataclass(frozen=True)
class Settings:
    token: str
    guild_id: int | None
    db_path: str = "data/among_legends.db"
    spectator_channel_id: int | None = None
    ffmpeg_path: str = "ffmpeg"
    music_idle_minutes: int = 5
    riot_api_key: str | None = field(default=None, repr=False)
    riot_region: str = "europe"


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
    raw_idle = env.get("MUSIC_IDLE_MINUTES", "5").strip()
    if not raw_idle.isdigit() or int(raw_idle) < 1:
        raise SettingsError("MUSIC_IDLE_MINUTES doit être un entier supérieur à 0")
    ffmpeg_path = env.get("FFMPEG_PATH", "ffmpeg").strip() or "ffmpeg"
    riot_region = env.get("RIOT_REGION", "").strip().lower() or "europe"
    if riot_region not in RIOT_REGIONS:
        raise SettingsError(f"RIOT_REGION doit valoir {', '.join(RIOT_REGIONS)}")
    return Settings(token=token, guild_id=int(raw_guild) if raw_guild else None, db_path=db_path, spectator_channel_id=int(raw_spectator) if raw_spectator else None, ffmpeg_path=ffmpeg_path, music_idle_minutes=int(raw_idle), riot_api_key=env.get("RIOT_API_KEY", "").strip() or None, riot_region=riot_region)
