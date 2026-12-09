# Détective (ex-Volé) et Pacifiste : design

## Pourquoi

La victime du Voleur s'ennuie : une fois son rôle volé, elle n'a plus que « gagne la partie ». On veut qu'elle ait quelque chose à faire **pendant** la partie, et que le vol ait un risque pour le Voleur. Le Pacifiste ajoute un rôle de gameplay pur, l'opposé du Serpentin.

Anti-objectifs : rien qui ne vive qu'au vote, rien qui ressemble à des ordres envoyés à un joueur (Marionnettiste, Droïde).

## Approches

- **Retenue :** prolonger le flux de vol existant (`RoleView` / `StealView` dans `game/cog.py`, `Game.steal_role` dans `game/engine/game.py`, section `timers.voleur` de `config/roles.yaml`). Le Pacifiste est un rôle de plus dans `roles.yaml`, avec un objectif déclaré par le joueur.
- Écartées : un module séparé pour le Détective (il dupliquerait l'état du vol), ou des malédictions codées en dur (le reste des textes vient de `roles.yaml`).

## Détective

- Quand un rôle est volé, la victime devient **Détective** (remplace le rôle interne `vole` / « Volé »). MP : explication et bouton **Accuser**.
- Accuser : choix d'un joueur parmi les autres joueurs de la partie, **un seul essai**, possible **jusqu'à la 30e minute** (configurable dans `timers.voleur`). Après, le bouton est désactivé.
- **Bonne accusation :**
  - le Détective récupère son rôle d'origine, sa cible et son état de rôle (ex. timers du Droïde) ;
  - le bot lui propose **5 malédictions tirées au hasard** dans la liste, il en choisit une ;
  - le voleur devient **Maudit** : il perd le rôle volé et reçoit la malédiction en MP ;
  - l'événement entre dans la chronologie (salon spectateur, révélation de fin).
- **Mauvaise accusation :** -1 point pour le Détective, il reste Détective jusqu'à la fin.
- Objectif du Détective (jamais rendu ou raté) : gagner la partie, déclaré comme les autres.
- Maudit : objectif « respecter la malédiction jusqu'à la fin », déclaré. Respectée = 0, non respectée = -2.
- Malédictions (dans `roles.yaml`) :
  1. Ultime sous contrôle : tu ne lances plus ton ultime tant que le Détective n'a pas dit « vas-y » en vocal.
  2. Shopping imposé : le Détective choisit ton prochain objet complet.
  3. L'ombre : tu restes collé au Détective jusqu'à la fin.
  4. Kill réservé : tu ne finis plus aucun champion.
  5. Pieds nus : interdit d'acheter des bottes ; si tu en as, tu les vends.
  6. Aller simple : interdit de back, tu ne rentres à la base qu'en mourant.

## Pacifiste

- Objectif : **gagner la partie** avec **0 kill**, **le plus d'assists de son équipe** et **le moins de morts de son équipe**. Déclaré par le joueur.
- Points d'objectif : 5.
- Intro MJ : « Tu es le Pacifiste. Tu ne tues personne, tu ne meurs jamais, et pourtant tu es partout. Gandhi en support. »

## Laissé au builder

- Le texte exact des MP et boutons (ton « normal avec quelques refs », dans `texts.py` / `roles.yaml`).
- Comportement si le Détective accuse alors que la partie se termine : refuser proprement.
- Tests moteur pour : vol, bonne et mauvaise accusation, double accusation refusée, limite de 30 min, restitution de l'état de rôle, barème Détective / Maudit / Pacifiste.
- Mes choix (à vérifier) : un seul essai, limite à la 30e minute, -1 pour une erreur, barème du Maudit 0 / -2, 5 points pour le Pacifiste, 5 malédictions tirées parmi 6.
