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

## DOGaming, le site de jeux

Le site se joue sans Discord et sans le bot : comptes, salons, rôles secrets, ordres lus par une voix avec une notification, votes et scores.

```bash
.venv/Scripts/python -m web
```

Ouvre ensuite <http://localhost:8080>. Le code d'invitation demandé à l'inscription s'affiche au démarrage, puis sur l'accueil du site. Chaque joueur clique sur **Activer la voix et les notifications** et garde la page ouverte pendant la partie.

- **Tester seul** : crée ton compte sur le site, puis lance `.venv/Scripts/python -m web --admin TonPseudo`. L'espace Admin propose alors une partie de test avec des robots, où tu joues à la place de chacun, choisis les rôles et déclenches les ordres. Rien n'est compté dans les scores. Les droits d'admin ne se donnent que depuis ce PC et ne montrent rien des vraies parties.
- **Mot de passe oublié** : l'admin crée un lien de secours dans l'espace Admin du site et l'envoie au joueur. Il sert une seule fois, pendant 24 heures. Depuis ce PC, `.venv/Scripts/python -m web --mot-de-passe Pseudo` change le mot de passe de n'importe quel compte, admin compris.
- **Lancer sans terminal** : double-clique sur `DOGaming.cmd`. Il relance le site s'il s'arrête tout seul. Une tâche planifiée Windows nommée `DOGaming` peut l'ouvrir à chaque connexion.
- **Sauvegardes** : une copie de la base par jour dans `data/sauvegardes`, et dans un deuxième dossier si `SITE_BACKUP_DIR` est défini (par exemple dans `data/reglages.cmd`). Les 14 dernières sont gardées. Pour revenir en arrière : arrête le site, puis copie `site-AAAA-MM-JJ.db` à la place de `data/site.db`.
- **Veille** : Windows ne se met pas en veille tant qu'un joueur est dans un salon, et 15 minutes de plus.
- **Hôte absent** : après une minute, un autre joueur devient hôte et peut retirer l'absent entre deux manches.
- **Espace admin** : code d'invitation à changer, comptes à dépanner ou à supprimer, parties de test.
- Par défaut, le site n'est visible que depuis ce PC. Pour y inviter des amis, il faut un tunnel HTTPS (par exemple Tailscale Funnel) vers ce port.
- Les scores du site sont dans `SITE_DB_PATH`, séparés de ceux du bot.
- Windows peut masquer les notifications pendant un jeu en plein écran ; la voix, elle, passe toujours.
- Entre deux parties, l'hôte peut **changer de jeu** sans refaire de salon. Les joueurs le suivent et les victoires de la soirée s'additionnent.
- **Trophées** : la liste est dans `web/trophies.py`, une ligne par trophée, calculée depuis les chiffres du profil.
- **Ajouter un jeu** : écris une classe `RoomGame` (contrat dans `web/rooms.py`) et inscris-la dans `web/games/catalog.py`. La page affiche ce que la classe décrit, sans code à ajouter côté navigateur.
- **Thèmes de L'Imposteur** : une ligne par thème dans `config/imposteur.yaml`, avec des paires « mot / mot proche ». Les thèmes privés, comme les prénoms d'un groupe, vont dans `data/imposteur-prive.yaml`, qui n'est jamais envoyé sur GitHub.
- **Cartes de Wavelength** : une ligne « gauche / droite » par carte dans `config/wavelength.yaml`.
- **Classement à l'aveugle** : les vrais top 10, avec leur source et leur date, sont dans `config/tops.yaml` ; les questions d'avis dans `config/avis.yaml`.
- **Tu me connais ?** : une ligne « question | quatre réponses » dans `config/connais.yaml`. Les thèmes 18+, décochés par défaut, sont dans `config/connais-adultes.yaml`.
- **Gribouille** : les mots à dessiner sont dans `config/dessin.yaml`, séparés par des virgules. Le dessin passe en direct par la connexion du salon (`live` et `scene` dans `web/rooms.py`).
- **Tarot** : les règles sont dans `web/games/tarot_rules.py`, les robots dans `web/games/tarot_bot.py`, le salon dans `web/games/tarot.py` et la table dans `web/static/tarot.js`.
- **Quiz DOGaming** : nos questions sont dans `config/quiz-maison.yaml`, une par ligne. Les autres, dans `config/quiz.json.gz`, viennent d'OpenQuizzDB (CC BY-SA 4.0, voir `config/quiz-LICENCE.txt`) et sont triées par `scripts/build_quiz.py` ; `scripts/quiz-retirees.txt` liste celles écartées à la main.
- **Mots de Bomb Party** : `config/mots.txt.gz`, fabriqué par `scripts/build_words.py` depuis le dictionnaire de Grammalecte (MPL 2.0, voir `config/mots-LICENCE.txt`).
- **Ultimate Bravery** : le site récupère tout seul les champions, objets et runes du dernier patch chez Riot et les garde dans `lol.json`, à côté de sa base. Sans Internet, il utilise la copie livrée dans `config/lol.json` ; `python -m web.games.lol_data` la met à jour. DOGaming n'est ni approuvé ni parrainé par Riot Games.
- **Changer le style** : commence par `web/static/theme.css`. Un jeu a trois images dans `web/static/art/` : `<identifiant>.jpg` (la scène), `card-<identifiant>.webp` (le fond de sa carte) et `star-<identifiant>.webp` (son chien détouré). Sa phrase d'accueil est dans `web/static/games.js`. Le décor de l'accueil qui avance avec le défilement est dans `web/static/stage.js`.

## Tests

```bash
.venv/Scripts/python -m pytest
```

## Structure

- `core/` : bot, réglages, commandes utilitaires
- `game/` : logique du jeu (testée sans Discord) et cog du jeu
- `music/` : cog musique (yt-dlp + FFmpeg)
- `riot/` : tags LoL et vérification des missions avec l'API de Riot
- `web/` : site de jeux (comptes, salons, direct) ; `web/games/` contient les jeux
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
2. Mets la clé dans `RIOT_API_KEY` du fichier `.env`, puis relance le bot. Pour le site, pas besoin de le relancer : le bouton « Vérifier la clé » de l'espace admin relit le fichier et dit si Riot l'accepte. Ne la partage jamais sur Discord.
3. Hors d'Europe, règle `RIOT_REGION` (`americas`, `asia` ou `sea`).

Le site utilise la même clé. Chacun relie son pseudo LoL dans son profil ou dans le salon d'Among Legends. Relance le site après avoir changé la clé.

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
