# Détective et Pacifiste : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal :** la victime du Voleur devient Détective (une accusation, rôle récupéré et malédiction sur le voleur si elle a raison) ; nouveau rôle Pacifiste.

**Architecture :** tout passe par la machine à états pure `game/engine/game.py` (testée sans Discord), la config `config/roles.yaml` (contenu du jeu) et `config/mj.yaml` (libellés UI). La couche Discord `game/cog.py` ne fait qu'ajouter des vues sur le modèle de `RoleView` / `StealView`.

**Tech Stack :** Python 3.12, discord.py 2.7, PyYAML, pytest.

**Spec :** `docs/superpowers/specs/2026-12-09-detective-pacifiste-design.md`

## Global Constraints

- L'identifiant interne du rôle de la victime reste `"vole"` (historique des stats en base) ; seul son nom affiché devient « Détective » (`timers.voleur.victim_role_name`).
- Nouvel identifiant interne synthétique `"maudit"` pour le voleur démasqué, géré comme `"vole"` : pas dans `roles:`, pas devinable au vote.
- Textes en français, ton « normal avec quelques refs ». Contenu de jeu dans `config/roles.yaml`, libellés de boutons/titres dans `config/mj.yaml`.
- Valeurs : accusation possible de `window_start_minute` jusqu'à `accuse_end_minute: 30` ; un seul essai ; erreur = `-1` ; Maudit : malédiction respectée `0`, non respectée `-2` ; `5` malédictions proposées ; Pacifiste `5` points.
- Ne jamais supprimer ou affaiblir un test existant ; adapter seulement ceux qui vérifient l'ancien texte « Volé ».
- Lancer la suite avec `.venv/Scripts/python -m pytest -q`.

## Review Focus

1. Accuser avant le vol, après la 30e minute, hors phase IN_GAME, soi-même, ou deux fois → `GameError` explicite, aucun changement d'état.
2. Voleur qui avait volé un Roméo dont la Juliette était le Voleur : à la restitution, la cible du Détective ne doit pas pointer sur lui-même (symétrique de `test_romeo_target_repaired_when_thief_steals_his_own_romeo`).
3. Rôle volé = Droïde ou Double-face : après restitution, les ordres / bascules repartent vers le Détective (état `_role_state` rendu).
4. `choose_curse` appelé deux fois, par un autre joueur, ou avec une malédiction non proposée → `GameError`.
5. Bonne accusation mais aucune malédiction choisie avant la fin : la partie se termine et se score normalement (Maudit déclare quand même).

---

### Task 1 : Config (Pacifiste, Détective, malédictions)

**Files :**
- Modify : `config/roles.yaml` (rôle `pacifiste`, `timers.voleur`, `scoring.objective_points`, `scoring.messages`)
- Modify : `game/engine/config.py` (`VoleurTimer`, parsing, `ScoringConfig.messages` keys)
- Test : `tests/engine/test_timers.py`

**Interfaces :**
- Produces : `VoleurTimer` gagne les champs `accuse_end_minute: int`, `wrong_accusation_points: int`, `curse_broken_points: int`, `curse_offer_count: int`, `cursed_role_name: str`, `cursed_objective: str`, `curses: tuple[str, ...]` ; `messages` doit en plus contenir `accuse_right`, `accuse_wrong`, `cursed`. `ScoringConfig.messages` contient en plus `wrong_accusation`, `curse_kept`, `curse_broken`.

- [ ] **Step 1 : tests qui échouent**

```python
def test_detective_and_pacifiste_config():
    v = CONFIG.timers.voleur
    assert v.victim_role_name == "Détective"
    assert (v.accuse_end_minute, v.wrong_accusation_points, v.curse_broken_points, v.curse_offer_count) == (30, -1, -2, 5)
    assert len(v.curses) == 6 and v.cursed_role_name == "Maudit"
    assert CONFIG.roles["pacifiste"].enabled and CONFIG.scoring.objective_points["pacifiste"] == 5
    for k in ("wrong_accusation", "curse_kept", "curse_broken"): assert CONFIG.scoring.messages[k]

def test_detective_config_validation():
    # utilise yaml_data() déjà présent dans ce fichier
    for mutate in (lambda d: d["timers"]["voleur"].update(curses=[]),
                   lambda d: d["timers"]["voleur"].update(accuse_end_minute=0),
                   lambda d: d["timers"]["voleur"].update(curse_offer_count=7),
                   lambda d: d["timers"]["voleur"].update(wrong_accusation_points=1)):
        d = yaml_data(); mutate(d)
        with pytest.raises(ConfigError): parse_config(d)
```

- [ ] **Step 2 :** `.venv/Scripts/python -m pytest tests/engine/test_timers.py -q` → FAIL (attribut manquant).
- [ ] **Step 3 : YAML.** Dans `roles:` ajouter :

```yaml
  pacifiste:
    name: Pacifiste
    objective: Gagne la partie avec 0 kill, le plus d'assists de ton équipe et le moins de morts de ton équipe.
    target: none
    enabled: true
    mj_intro: Tu es le Pacifiste. Tu ne tues personne, tu ne meurs jamais, et pourtant tu es partout. Gandhi en support.
```

Dans `timers.voleur` : `victim_role_name: Détective`, `victim_objective: "Trouve qui t'a volé ton rôle et accuse-le avec le bouton de ton MP (un seul essai, avant la 30e minute). Sinon, gagne la partie avec ton équipe."`, `accuse_end_minute: 30`, `wrong_accusation_points: -1`, `curse_broken_points: -2`, `curse_offer_count: 5`, `cursed_role_name: Maudit`, `cursed_objective: "Tu as été démasqué. Respecte ta malédiction jusqu'à la fin de la partie."`, `messages.victim` réécrit (« … tu es maintenant Détective… »), `messages.accuse_right`, `messages.accuse_wrong`, `messages.cursed` (avec `{curse}`), et la liste `curses` :

```yaml
    curses:
    - "Ultime sous contrôle : tu ne lances plus ton ultime tant que le Détective n'a pas dit « vas-y » en vocal."
    - "Shopping imposé : le Détective choisit ton prochain objet complet, même s'il ne sert à rien."
    - "L'ombre : tu restes collé au Détective jusqu'à la fin. Là où il va, tu vas."
    - "Kill réservé : tu n'as plus le droit de finir un champion."
    - "Pieds nus : interdit d'acheter des bottes. Si tu en as, tu les vends."
    - "Aller simple : interdit de back. Tu ne rentres à la base qu'en mourant."
```

`scoring.objective_points.pacifiste: 5` ; `scoring.messages` : `wrong_accusation: Mauvaise accusation`, `curse_kept: Malédiction respectée`, `curse_broken: Malédiction rompue`.
- [ ] **Step 4 : parsing.** Validation : `accuse_end_minute` entier > `window_start_minute` ; `wrong_accusation_points` et `curse_broken_points` entiers ≤ 0 ; `curses` liste non vide de textes (helper existant des listes) ; `1 ≤ curse_offer_count ≤ len(curses)` ; noms/objectif textes non vides ; nouvelles clés de messages obligatoires → sinon `ConfigError`.
- [ ] **Step 5 :** `.venv/Scripts/python -m pytest -q` → PASS (toute la suite).
- [ ] **Step 6 :** commit `Config : Pacifiste, Détective et malédictions`.

### Task 2 : Moteur (accusation, malédiction, score)

**Files :**
- Modify : `game/engine/events.py`, `game/engine/game.py`, `game/engine/__init__.py` (exports)
- Test : `tests/engine/test_timers.py`, `tests/engine/test_results.py`

**Interfaces :**
- Consumes : champs `VoleurTimer` de la Task 1.
- Produces :
  - `@dataclass(frozen=True) class Accusation: recipient_id: int; text: str; correct: bool; curses: tuple[str, ...]` (destinataire = Détective ; `curses` vide si faux).
  - `@dataclass(frozen=True) class CurseCast: recipient_id: int; text: str; curse: str` (destinataire = voleur).
  - `Game.accuse(user_id: int, suspect_id: int, now: float) -> Accusation`
  - `Game.choose_curse(user_id: int, curse: str, now: float) -> CurseCast`
  - `Game.can_accuse(user_id: int, now: float) -> bool`
  - `role_of` gère `"maudit"` → `RoleDef("maudit", cursed_role_name, cursed_objective, "none", False, "")`.
  - timeline : `("accusation", {"detective", "suspect", "correct"})` et `("malediction", {"thief", "curse"})`.

- [ ] **Step 1 : tests qui échouent** (helper `game_with` existant, voleur = 1, victime = 2)

```python
def test_detective_right_accusation_restores_role_and_offers_curses():
    g = game_with(**{"1": "voleur", "2": "droide"}); g.steal_role(1, 2, 160)
    assert g.role_of(2).name == "Détective"
    a = g.accuse(2, 1, 200)
    assert a.correct and len(a.curses) == 5 and set(a.curses) <= set(CONFIG.timers.voleur.curses)
    assert g.player(2).role_id == "droide" and g.player(1).role_id == "maudit"
    e = g.choose_curse(2, a.curses[0], 210)
    assert e.recipient_id == 1 and e.curse == a.curses[0] and a.curses[0] in e.text
    assert [k for _, k, _ in g.timeline()][-2:] == ["accusation", "malediction"]

def test_detective_wrong_accusation_single_try():
    g = game_with(**{"1": "voleur"}); g.steal_role(1, 2, 160)
    a = g.accuse(2, 3, 200)
    assert not a.correct and a.curses == () and g.player(2).role_id == "vole"
    with pytest.raises(GameError): g.accuse(2, 1, 210)

def test_accuse_guards():
    g = game_with(**{"1": "voleur"})
    with pytest.raises(GameError): g.accuse(2, 1, 150)            # pas encore volé
    g.steal_role(1, 2, 160)
    with pytest.raises(GameError): g.accuse(3, 1, 200)            # pas le Détective
    with pytest.raises(GameError): g.accuse(2, 2, 200)            # soi-même
    with pytest.raises(GameError): g.accuse(2, 1, 100 + 30 * 60)  # trop tard
    assert g.can_accuse(2, 200) and not g.can_accuse(2, 100 + 30 * 60)

def test_choose_curse_guards():
    g = game_with(**{"1": "voleur"}); g.steal_role(1, 2, 160); a = g.accuse(2, 1, 200)
    with pytest.raises(GameError): g.choose_curse(3, a.curses[0], 210)
    with pytest.raises(GameError): g.choose_curse(2, "pas proposée", 210)
    g.choose_curse(2, a.curses[0], 210)
    with pytest.raises(GameError): g.choose_curse(2, a.curses[1], 220)

def test_restore_romeo_target_and_double_face_events():
    g = game_with(**{"1": "voleur", "2": "romeo"}); g.player(2).target_id = 1
    g.steal_role(1, 2, 160); g.accuse(2, 1, 200)
    assert g.player(2).role_id == "romeo" and g.player(2).target_id == 1
    h = game_with(**{"1": "voleur", "2": "double_face"}); h.due_events(100)
    h.steal_role(1, 2, 160); h.accuse(2, 1, 200)
    ev = [e for e in h.due_events(100 + 30 * 60) if hasattr(e, "allegiance")]
    assert ev and all(e.recipient_id == 2 for e in ev)
```

Dans `tests/engine/test_results.py`, en suivant le style des tests de score existants (partie jouée jusqu'à `compute_results`) :
  - Maudit déclare `True` → ligne `curse_kept` à 0 ; déclare `False` → ligne `curse_broken` à -2 ; aucune ligne `objective_success` pour lui.
  - Détective après mauvaise accusation → ligne `wrong_accusation` à -1 en plus de son objectif.
  - Pacifiste objectif rempli → `objective_success` à 5.
  - Bonne accusation sans `choose_curse` → `compute_results` fonctionne.

- [ ] **Step 2 :** `.venv/Scripts/python -m pytest tests/engine -q` → FAIL.
- [ ] **Step 3 : implémentation.** Dans `steal_role`, mémoriser `self._thief_id` et `self._detective_id`. `accuse` : vérifie phase IN_GAME, vol déjà fait, appelant = Détective dont `role_id == "vole"`, pas déjà accusé, suspect = autre joueur de la partie, `elapsed < accuse_end_minute * 60` ; consigne la timeline. Si correct : opération inverse de `steal_role` (rôle, cible, `_role_state` échangés ; si la cible restituée == Détective, la mettre sur le voleur), voleur → `"maudit"` / cible `None`, tirer `curse_offer_count` malédictions avec `self._rng.sample`. Si faux : mémoriser la pénalité. `choose_curse` : appelant = Détective, offre en cours, malédiction dans l'offre, une seule fois ; texte = `messages["cursed"].format(curse=curse)`.
- [ ] **Step 4 : score** dans `compute_results` : pour `role_id == "maudit"`, remplacer la ligne d'objectif par `curse_kept` (0) ou `curse_broken` (`curse_broken_points`) ; pour le joueur qui a mal accusé, ajouter `wrong_accusation` (`wrong_accusation_points`).
- [ ] **Step 5 :** `.venv/Scripts/python -m pytest -q` → PASS.
- [ ] **Step 6 :** commit `Moteur : accusation du Détective et malédiction du voleur`.

### Task 3 : Discord (boutons, MP, chronologie, stats)

**Files :**
- Modify : `game/cog.py`, `game/texts.py`, `game/stats_cog.py`, `config/mj.yaml`
- Test : `tests/test_texts.py`, `tests/test_cog_import.py`

**Interfaces :**
- Consumes : `Game.accuse`, `Game.choose_curse`, `Game.can_accuse`, événements `Accusation`, `CurseCast` (Task 2).

- [ ] **Step 1 : tests qui échouent** (dans `tests/test_texts.py`, style existant) :
  - `event_spec` accepte `Accusation` et `CurseCast` (titres `event_accuse_title`, `event_curse_title`).
  - la chronologie spectateur rend `accusation` (`spectator_accuse`, `{detective}`, `{suspect}`, juste/faux) et `malediction` (`spectator_curse`, `{thief}`, `{curse}`) ; ex. une partie avec vol + bonne accusation + malédiction contient le nom du voleur et le texte de la malédiction.
  - `role_emoji_maudit` existe et le test des clés dynamiques l'inclut ; `"maudit"` n'est pas proposé au vote (comme `"vole"`).
  - les tests qui vérifiaient l'ancien texte « Volé » sont mis à jour vers « Détective ».
- [ ] **Step 2 :** `.venv/Scripts/python -m pytest tests/test_texts.py -q` → FAIL.
- [ ] **Step 3 : textes.** `mj.yaml` : `accuse` (« Accuser »), `accuse_confirm`, `choose_suspect`, `choose_curse`, `event_accuse_title`, `event_curse_title`, `spectator_accuse`, `spectator_curse`, `role_emoji_maudit`. `texts.py` : brancher les deux événements dans `event_spec` et les deux genres dans la chronologie. `stats_cog.py` : `self.roles["maudit"] = cursed_role_name`.
- [ ] **Step 4 : vues** dans `game/cog.py`, sur le modèle `RoleView` / `StealView` :
  - `DetectiveView` (bouton `accuse`) jointe au MP du `RoleStolen` envoyé à la victime dans `StealView.steal`, et renvoyée par `role_view_for("vole")`.
  - `AccuseView` : `Select` des autres joueurs + bouton de confirmation → `game.accuse`. Si correct : MP au Détective avec son rôle rendu (`role_dm_spec` + `role_view_for(rôle)`), puis `CurseView` (un bouton par malédiction, libellé tronqué à 80 caractères, texte complet dans le message). Si faux : réponse éphémère avec `accuse_wrong`. `refresh_panel()` dans tous les cas.
  - `CurseView` : bouton → `game.choose_curse` → MP au voleur : embed `CurseCast` + son nouveau rôle (`role_dm_spec`, Maudit). Boutons désactivés après le choix.
  - `GameError` → message éphémère, comme `StealView`.
- [ ] **Step 5 :** `.venv/Scripts/python -m pytest -q` → PASS.
- [ ] **Step 6 :** commit `Discord : boutons Accuser et malédictions, chronologie et stats`.

### Task 4 : Vérification sur Discord (manuelle, utilisateur)

- [ ] Partie en `test_mode` : Voleur vole → la victime reçoit « Détective » + bouton Accuser.
- [ ] Mauvaise accusation → message, bouton refusé au 2e essai.
- [ ] Nouvelle partie, bonne accusation → rôle rendu, 5 malédictions, le voleur reçoit la sienne et le rôle Maudit.
- [ ] Résultats : lignes `Malédiction respectée/rompue`, `Mauvaise accusation`, Pacifiste à 5.
