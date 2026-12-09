# Bot Among Legends

Bot Discord privé qui fait maître du jeu pour Among Legends, avec un module musique.

## Installation

```bash
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
cp .env.example .env   # puis remplis DISCORD_TOKEN et GUILD_ID
```

## Lancer

```bash
.venv/Scripts/python main.py
```

## Tests

```bash
.venv/Scripts/python -m pytest
```

## Structure

- `core/` : bot, réglages, commandes utilitaires
- `game/` : logique du jeu (testée sans Discord) et cog du jeu
- `music/` : cog musique (wavelink + Lavalink)
- `tests/` : tests pytest

## Salon spectateur

Crée un salon où `@everyone` ne peut pas écrire, puis donne au bot les droits Voir le salon, Envoyer des messages et Intégrer des liens. Renseigne son identifiant dans `SPECTATOR_CHANNEL_ID` du fichier `.env`.

## Musique

FFmpeg doit ?tre dans le `PATH` ou indiqu? avec `FFMPEG_PATH`. Sous Windows, installe-le avec `winget install Gyan.FFmpeg`. Si YouTube cesse de fonctionner, mets yt-dlp ? jour avec `pip install -U yt-dlp`. Le d?lai de d?connexion automatique se r?gle avec `MUSIC_IDLE_MINUTES` (5 minutes par d?faut).
