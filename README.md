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
- `riot/` : tags LoL et vérification des missions avec l'API de Riot
- `tests/` : tests pytest

## Pendant une partie

- La partie en cours est sauvegardée dans la base SQLite (`DB_PATH`) : après un redémarrage, le bot la reprend et annonce la reprise dans le salon.
- **Relancer les retardataires** mentionne les absents dans le salon. Si quelqu'un ne revient pas, l'hôte peut afficher les résultats sans lui.
- **Remplacer l'hôte** : si l'hôte est absent, deux joueurs qui cliquent suffisent ; le premier devient hôte.
- Un message privé qui n'arrive pas est renvoyé chaque minute et reste lisible avec **Mon rôle**.

## Salon spectateur

Crée un salon où `@everyone` ne peut pas écrire, puis donne au bot les droits Voir le salon, Envoyer des messages et Intégrer des liens. Renseigne son identifiant dans `SPECTATOR_CHANNEL_ID` du fichier `.env`.

## Vérification des missions (API de Riot)

Chaque joueur enregistre son tag avec `/tag definir Pseudo#TAG`. À la fin de la partie, le bot la cherche chez Riot, indique victoire ou défaite, vérifie les missions qu'il peut prouver et affiche le détail avec les résultats.

1. Connecte-toi sur <https://developer.riotgames.com> et enregistre un projet personnel (« Personal API Key »). La clé de développement affichée à la connexion marche aussi, mais elle expire toutes les 24 heures.
2. Mets la clé dans `RIOT_API_KEY` du fichier `.env`, puis relance le bot. Ne la partage jamais sur Discord.
3. Hors d'Europe, règle `RIOT_REGION` (`americas`, `asia` ou `sea`).

| Rôle | Vérification |
| --- | --- |
| Imposteur, Détective | Résultat de la partie |
| Double-face | Résultat comparé à son camp à la fin de la partie |
| Serpentin, Pacifiste | Résultat et statistiques de l'équipe (une égalité compte) |
| Roméo | Heure des morts de Juliette et de Roméo |
| Droïde | Défaite, ou ordre « kill ou assist » manqué. Les autres ordres restent sur déclaration |
| Voleur, Maudit | Déclaration du joueur |
| Escroc | Votes, comme avant |

Riot ne publie pas les parties personnalisées : jouez en normale ou en flex (le mode ARAM : Chaos est lui aussi absent). Sans clé, sans tag ou sans partie trouvée, le jeu repose sur les déclarations, comme avant. Si l'hôte change le résultat donné par Riot, les déclarations l'emportent.

## Musique

FFmpeg doit être dans le `PATH` ou indiqué avec `FFMPEG_PATH`. Sous Windows, installe-le avec `winget install Gyan.FFmpeg`. Si YouTube cesse de fonctionner, mets yt-dlp à jour avec `pip install -U yt-dlp`. Le délai de déconnexion automatique se règle avec `MUSIC_IDLE_MINUTES` (5 minutes par défaut).

## Licence

MIT, voir [LICENSE](LICENSE).
