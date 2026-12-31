# Bot Among Legends

Bot Discord qui fait maître du jeu pour Among Legends, avec un module musique.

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
- `music/` : cog musique (yt-dlp + FFmpeg)
- `tests/` : tests pytest

## Pendant une partie

- La partie en cours est sauvegardée dans la base SQLite (`DB_PATH`) : après un redémarrage, le bot la reprend et annonce la reprise dans le salon.
- **Relancer les retardataires** mentionne les absents dans le salon. Si quelqu'un ne revient pas, l'hôte peut afficher les résultats sans lui.
- **Remplacer l'hôte** : si l'hôte est absent, deux joueurs qui cliquent suffisent ; le premier devient hôte.
- Un message privé qui n'arrive pas est renvoyé chaque minute et reste lisible avec **Mon rôle**.

## Salon spectateur

Crée un salon où `@everyone` ne peut pas écrire, puis donne au bot les droits Voir le salon, Envoyer des messages et Intégrer des liens. Renseigne son identifiant dans `SPECTATOR_CHANNEL_ID` du fichier `.env`.

## Musique

FFmpeg doit être dans le `PATH` ou indiqué avec `FFMPEG_PATH`. Sous Windows, installe-le avec `winget install Gyan.FFmpeg`. Si YouTube cesse de fonctionner, mets yt-dlp à jour avec `pip install -U yt-dlp`. Le délai de déconnexion automatique se règle avec `MUSIC_IDLE_MINUTES` (5 minutes par défaut).

## Licence

MIT, voir [LICENSE](LICENSE).
