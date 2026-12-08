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
