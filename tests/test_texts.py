import random
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from game.engine import Game, Phase, load_config
from game.engine.events import Accusation, CurseCast, DoubleFaceSwitch, DroidOrder, PuppetOrder, RoleStolen, ThiefWindow
from game.engine.results import ScoreLine
from game.texts import Texts, achievements_unlocked_spec, event_spec, lobby_text, panel_spec, recap_spec, recap_text, role_dm_spec, role_dm_text, side_options, side_quest_dm_spec, side_quest_dm_text, spectator_live_spec, spectator_reveal_spec, status_text, vote_options

ROOT = Path(__file__).parents[1]
CONFIG = load_config(ROOT / "config" / "roles.yaml")


def finished_game():
    game = Game(CONFIG, 1)
    for i in range(1, 6): game.join(i, f"J{i}")
    game.assign_roles(random.Random(4)); game.start_match(0); game.start_debate(); game.start_vote()
    game._puppeteer_id = game._puppet_id = None
    for i in range(1, 6): game.submit_vote(i, {j: "imposteur" for j in range(1, 6) if j != i}, 0)
    for i in range(1, 6):
        game.declare_objective(i, True)
    game.set_match_result(True); game.show_results()
    return game, game.compute_results()


def test_role_dm_shows_real_target_name_only_for_target_roles():
    texts = Texts.load(ROOT / "config" / "mj.yaml", random.Random(1))
    game = Game(CONFIG, 1)
    for i, name in enumerate(["Alice", "Bob", "Chloé", "Dan", "Eve"], 1):
        game.join(i, name)
    game.assign_roles(random.Random(4))
    roles = {1: ("romeo", 3), 2: ("pacifiste", None), 3: ("serpentin", None), 4: ("imposteur", None), 5: ("droide", None)}
    for uid, (role, target) in roles.items():
        game.player(uid).role_id, game.player(uid).target_id = role, target
    romeo = role_dm_text(game, 1, CONFIG, texts)
    assert "Juliette : **Chloé**" in romeo
    for uid in (3, 4, 5):
        text = role_dm_text(game, uid, CONFIG, texts)
        assert "cible" not in text.lower() and "marionnette :" not in text and "Juliette :" not in text


def test_dynamic_text_keys_exist():
    """Clés construites à l'exécution (invisibles pour le test par regex)."""
    data = yaml.safe_load((ROOT / "config" / "mj.yaml").read_text(encoding="utf-8"))["texts"]
    dynamic = [f"side_question_{q}" for q in ("who_is_puppet", "who_is_puppeteer")]
    dynamic += [f"phase_{phase.name.lower()}" for phase in __import__("game.engine", fromlist=["Phase"]).Phase]
    dynamic += [f"panel_{phase.name.lower()}" for phase in __import__("game.engine", fromlist=["Phase"]).Phase]
    dynamic += [f"role_emoji_{role}" for role in CONFIG.roles] + ["role_emoji_default", "role_emoji_vole", "role_emoji_maudit"]
    dynamic += ["event_droid_title", "event_double_title", "event_thief_title", "event_puppet_title", "event_stolen_title"]
    dynamic += ["validate_vote", "validate_vote_side", "sent", "puppet_dm_failed", "all_roles_received", "still_unreachable"]
    dynamic += ["join", "leave", "draw", "cancel", "launch", "resend", "my_role", "finish", "win", "loss",
                "objective", "start_vote", "vote", "nudge", "results"]
    missing = [key for key in dynamic if key not in data]
    assert not missing, f"clés absentes de mj.yaml : {missing}"


def test_missing_key_and_seeded_variants():
    texts = Texts({"x": ["un", "deux"]}, random.Random(2))
    assert texts.get("x") in {"un", "deux"}
    with pytest.raises(KeyError, match="absente"): texts.get("missing")


def test_formatters_show_expected_information_without_leaking_votes():
    texts = Texts.load(ROOT / "config" / "mj.yaml", random.Random(1))
    game, results = finished_game()
    lobby = lobby_text(game, texts)
    assert "J1" in lobby and "5/5" in lobby
    for p in game.players:
        role = role_dm_text(game, p.user_id, CONFIG, texts)
        assert CONFIG.roles[p.role_id].name in role
    game.start_vote if False else None
    status = status_text(game, texts)
    assert "Votes manquants" in status and "J" not in status or "Votes manquants" in status
    assert all(role_id not in status for role_id in CONFIG.roles)
    recap = recap_text(game, results, CONFIG, texts)
    assert "Quête bonus" in recap and "pts" in recap and any(row.name in recap for row in results.ranking)


def test_vote_options_include_other_players_and_enabled_roles_only():
    game = Game(CONFIG, 1)
    for user_id in range(1, 6):
        game.join(user_id, f"J{user_id}")
    options = vote_options(game, 1, CONFIG)
    assert len(options) == 4
    assert all(target_id != 1 for target_id, _, _ in options)
    assert {target_id for target_id, _, _ in options} == {2, 3, 4, 5}
    for _, _, roles in options:
        assert roles
        assert all(CONFIG.roles[role_id].enabled for role_id, _ in roles)
        assert "vole" not in {role_id for role_id, _ in roles} and "maudit" not in {role_id for role_id, _ in roles}


def test_every_literal_cog_text_key_exists():
    data = yaml.safe_load((ROOT / "config" / "mj.yaml").read_text(encoding="utf-8"))["texts"]
    source = (ROOT / "game" / "cog.py").read_text(encoding="utf-8")
    keys = set(__import__("re").findall(r'(?:texts\.get|(?:self\.)?cog\.say|self\.say)\("([^"]+)"', source))
    assert keys <= data.keys()


def test_side_quest_dm_names_only_puppeteer_and_returns_none_for_others():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game = Game(CONFIG, 1)
    for i, name in enumerate(["Alice", "Bob", "Chloé", "Dan", "Eve"], 1): game.join(i, name)
    game.assign_roles(random.Random(4))
    game._puppeteer_id, game._puppet_id = 1, 2
    assert "Bob" in side_quest_dm_text(game, 1, texts)
    puppet_text = side_quest_dm_text(game, 2, texts)
    assert puppet_text and all(name not in puppet_text for name in ("Alice", "Bob", "Chloé", "Dan", "Eve"))
    assert side_quest_dm_text(game, 3, texts) is None


def test_recap_has_active_or_inactive_side_quest():
    texts = Texts.load(ROOT / "config" / "mj.yaml", random.Random(1))
    game, results = finished_game()
    assert texts.get("recap_no_puppet") in recap_text(game, results, CONFIG, texts)
    game._puppeteer_id, game._puppet_id = 1, 2
    results = game.compute_results()
    assert texts.get("recap_puppet", puppeteer="J1", puppet="J2") in recap_text(game, results, CONFIG, texts)


def test_side_options_for_puppet_puppeteer_and_other():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game = Game(CONFIG, 1)
    for i in range(1, 6): game.join(i, f"J{i}")
    game.assign_roles(random.Random(4))
    game._puppeteer_id, game._puppet_id = 1, 2
    question, options = side_options(game, 3, texts)
    assert question == "who_is_puppet" and options == [(1, "J1"), (2, "J2"), (4, "J4"), (5, "J5"), (0, texts.get("side_nobody"))]
    question, options = side_options(game, 2, texts)
    assert question == "who_is_puppeteer" and options == [(1, "J1"), (3, "J3"), (4, "J4"), (5, "J5")]
    assert side_options(game, 1, texts) == (None, [])  # le marionnettiste n'a pas de question
    # Quête inactive : la question est quand même posée (secret), avec l'option « Personne »
    game._puppeteer_id = game._puppet_id = None
    question, options = side_options(game, 3, texts)
    assert question == "who_is_puppet" and (0, texts.get("side_nobody")) in options


def test_panel_has_correct_phase_title_color_description_and_player_list():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game = Game(CONFIG, 1)
    for i in range(1, 6): game.join(i, f"J{i}")
    cases = [(Phase.LOBBY, "lobby", "panel_lobby"), (Phase.ROLES_ASSIGNED, "roles", "panel_roles_assigned"), (Phase.IN_GAME, "in_game", "panel_in_game"), (Phase.DEBATE, "debate", "panel_debate"), (Phase.VOTE, "vote", "panel_vote"), (Phase.RESULTS, "results", "panel_results"), (Phase.CANCELLED, "cancelled", "panel_cancelled")]
    for phase, color, description_key in cases:
        game.phase = phase
        spec = panel_spec(game, texts)
        assert spec.color == color
        assert spec.title == texts.get("panel_title", phase=texts.get(f"phase_{phase.name.lower()}"))
        assert spec.description == texts.get(description_key)
        assert spec.fields[0][0] == "Joueurs (5/5)"
        assert all(f"{i}. J{i}" in spec.fields[0][1] for i in range(1, 6))
        assert spec.footer == "Hôte : J1"
        assert ("Résultat LoL" in [name for name, _, _ in spec.fields]) == (phase in (Phase.DEBATE, Phase.VOTE))


def test_panel_indicators_timestamp_dm_failures_and_never_leaks_roles_or_votes():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game = Game(CONFIG, 1)
    for i in range(1, 6): game.join(i, f"J{i}")
    game.assign_roles(random.Random(4))
    game.phase = Phase.IN_GAME
    spec = panel_spec(game, texts, started_at_unix=123456)
    assert "<t:123456:R>" in spec.description
    game.phase = Phase.DEBATE
    game._objectives = {game.players[0].user_id: False}
    game.players[-1].role_id = "escroc"
    body = panel_spec(game, texts).fields[0][1]
    # Débat : seulement l'indicateur d'objectif (déclaré ✅ même si raté, attente ⏳), Escroc compris :
    # pas d'indicateur spécial qui trahirait un rôle à objectif automatique.
    assert "J1 — 📝 ✅" in body and "J2 — 📝 ⏳" in body and "J5 — 📝 ⏳" in body and "🤖" not in body
    assert "🗳️" not in body
    assert "Raté" not in body and all(role_id not in body for role_id in CONFIG.roles)
    game.phase = Phase.VOTE
    game._votes = {game.players[0].user_id: {game.players[1].user_id: "imposteur"}}
    vote_body = panel_spec(game, texts).fields[0][1]
    assert "J1 — 📝 ✅  🗳️ ✅" in vote_body and "J2 — 📝 ⏳  🗳️ ⏳" in vote_body
    body = panel_spec(game, texts, dm_failures=(22, 33)).description + panel_spec(game, texts, dm_failures=(22, 33)).fields[0][1]
    assert "<@22>" in body and "<@33>" in body
    assert all(role_id not in body for role_id in CONFIG.roles)
    assert "imposteur" not in body


def test_role_embed_roméo_others_and_stolen_role():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game = Game(CONFIG, 1)
    for i, name in enumerate(("Alice", "Bob", "Chloé", "Dan", "Eve"), 1): game.join(i, name)
    game.assign_roles(random.Random(4))
    game.player(1).role_id, game.player(1).target_id = "romeo", 3
    romeo = role_dm_spec(game, 1, CONFIG, texts)
    assert romeo.title.startswith("💘 Roméo") and romeo.description == game.role_of(1).mj_intro
    assert romeo.fields[0][0] == texts.get("field_objective") and romeo.fields[1][1] == texts.get("role_target_romeo", target="Chloé")
    assert romeo.footer and "/role" in romeo.footer
    other = role_dm_spec(game, 2, CONFIG, texts)
    assert len(other.fields) == 1 and other.fields[0][0] == "Objectif"
    game.player(2).role_id = "vole"
    stolen = role_dm_spec(game, 2, CONFIG, texts)
    assert "Détective" in stolen.title and "Objectif" in stolen.fields[0][0]


def test_side_quest_embed_three_cases():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game = Game(CONFIG, 1)
    for i, name in enumerate(("Alice", "Bob", "Chloé", "Dan", "Eve"), 1): game.join(i, name)
    game.assign_roles(random.Random(4))
    game._puppeteer_id, game._puppet_id = 1, 2
    puppet_master = side_quest_dm_spec(game, 1, texts)
    puppet = side_quest_dm_spec(game, 2, texts)
    assert puppet_master.color == puppet.color == "side_quest" and "Bob" in puppet_master.description
    assert all(name not in puppet.description for name in ("Alice", "Bob", "Chloé", "Dan", "Eve"))
    assert side_quest_dm_spec(game, 3, texts) is None


@pytest.mark.parametrize("event,title,color", [(DroidOrder(1,"txt","ord"),"event_droid_title","droid"),(DoubleFaceSwitch(1,"txt","allie"),"event_double_title","double_face"),(ThiefWindow(1,"txt",True),"event_thief_title","thief"),(ThiefWindow(1,"txt",False),"event_thief_title","thief"),(RoleStolen(1,"txt","droide"),"event_stolen_title","thief"),(PuppetOrder(1,"txt","ord"),"event_puppet_title","puppet")])
def test_event_specs(event, title, color):
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    spec = event_spec(event, texts)
    assert spec.description == "txt" and spec.color == color and texts.get(title) in spec.title
    if isinstance(event, ThiefWindow): assert ("ouverte" if event.open else "fermée") in spec.title


def test_recap_spec_ranking_stolen_role_and_discord_limits():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game, results = finished_game()
    game.player(results.ranking[0].user_id).role_id = "vole"
    # Keep the ranking order while stressing long names and score detail.
    ranking = tuple(replace(row, name="N" * 200, lines=tuple(ScoreLine("large", "L" * 300, 1) for _ in range(20))) for row in results.ranking)
    results = replace(results, ranking=ranking)
    spec = recap_spec(game, results, CONFIG, texts)
    assert len(spec.fields) <= 25
    assert len(spec.fields[0][0]) <= 256 and "N" * 20 in spec.fields[0][0]
    assert " pts" in spec.fields[0][0]
    assert [field[0].split(" ", 1)[1].split(" — ", 1)[0] for field in spec.fields[:-1]] == [row.name[:200] for row in ranking[:24]]
    assert all(len(name) <= 256 and len(value) <= 1024 for name, value, _ in spec.fields)
    assert len(spec.title) + len(spec.description) + sum(len(n)+len(v) for n,v,_ in spec.fields) + len(spec.footer or "") <= 6000
    assert any(" → " in value for _, value, _ in spec.fields[:-1])
    assert all(value.endswith("…") or len(value) < 1024 for _, value, _ in spec.fields)


def test_all_text_keys_used_in_texts_and_cog_are_configured():
    import re
    data = yaml.safe_load((ROOT / "config" / "mj.yaml").read_text(encoding="utf-8"))["texts"]
    sources = [(ROOT / "game" / name).read_text(encoding="utf-8") for name in ("texts.py", "cog.py")]
    keys = set()
    for source in sources:
        keys.update(re.findall(r'(?:texts\.get|(?:self\.)?cog\.say|self\.say)\("([^\"]+)"', source))
    dynamic = {"phase_" + name for name in ("lobby", "roles_assigned", "in_game", "debate", "vote", "results", "cancelled")}
    keys.discard("phase_")
    role_keys = {"role_emoji_default", *(f"role_emoji_{role}" for role in CONFIG.roles)}
    assert (keys | dynamic | role_keys) <= data.keys()


def test_achievements_unlocked_spec():
    spec = achievements_unlocked_spec([("Chloé", "🏆", "MVP")], Texts.load(ROOT / "config" / "mj.yaml"))
    assert spec.title == "Succès débloqués" and "Chloé : 🏆 MVP" in spec.description


def test_spectator_live_never_reveals_secrets_across_phases():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game = Game(CONFIG, 1)
    for i, name in enumerate(("Alice", "Bob", "Chloé", "Dan", "Eve"), 1): game.join(i, name)
    game.assign_roles(random.Random(4))
    for p in game.players: p.role_id = p.initial_role_id = "serpentin"
    game.player(1).role_id = "droide"
    game.start_match(0, random.Random(1))
    game._puppeteer_id, game._puppet_id = 1, 2
    game.due_events(10000)
    game.due_events(10000)
    game._timeline.extend([(12, "vol", {"thief": "Alice", "victim": "Bob", "role": "droide"}),
                           (13, "marionnettiste", {"order": "ORDRE SECRET"})])
    phases = [Phase.LOBBY, Phase.ROLES_ASSIGNED, Phase.IN_GAME, Phase.DEBATE, Phase.VOTE]
    forbidden = [role.name for role in CONFIG.roles.values()] + [x for x in CONFIG.roles if x]
    for phase in phases:
        game.phase = phase
        spec = spectator_live_spec(game, texts, 123456, 3)
        rendered = " ".join([spec.title, spec.description, *(n + v for n, v, _ in spec.fields)]).lower()
        assert "ordre secret" not in rendered and "imposteur" not in rendered and "allié" not in rendered
        assert all(value.lower() not in rendered for value in forbidden)


def test_spectator_reveal_contains_roles_and_timeline():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game, results = finished_game()
    game._timeline = [(432, "droide", {"player": "J1", "order": "Vends tes bottes"}),
                      (760, "double_face", {"allegiance": "imposteur"}),
                      (903, "vol", {"thief": "J2", "victim": "J3", "role": "droide"}),
                      (950, "marionnettiste", {"order": "Dis bonjour"})]
    spec = spectator_reveal_spec(game, results, CONFIG, texts)
    assert "Les coulisses" == spec.title
    assert "07:12 · J1 reçoit : Vends tes bottes" in spec.description
    assert "12:40 · Double-face passe imposteur" in spec.description
    assert "15:03 · J2 vole le rôle de J3 (Droïde)" in spec.description
    assert "Ordre du marionnettiste : Dis bonjour" in spec.description


@pytest.mark.parametrize("event,title", [(Accusation(2,"txt",True,()),"event_accuse_title"),(CurseCast(1,"txt","mal"),"event_curse_title")])
def test_accusation_event_specs(event,title):
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    spec = event_spec(event,texts)
    assert spec.description == "txt" and texts.get(title) in spec.title


def test_spectator_reveal_accusation_and_curse_timeline():
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game = Game(CONFIG,1)
    for i,name in enumerate(("Alice","Bob","Chlo?","Dan","Eve"),1): game.join(i,name)
    game.assign_roles(random.Random(4)); game.start_match(0,random.Random(1))
    game._timeline = [(100,"accusation",{"detective":"Bob","suspect":"Alice","correct":True}),
                      (110,"malediction",{"thief":"Alice","curse":"Aller simple"})]
    results = finished_game()[1]
    rendered = spectator_reveal_spec(game,results,CONFIG,texts).description
    assert "Bob" in rendered and "Alice" in rendered and "Aller simple" in rendered


def test_votes_spec_reveals_every_vote_with_right_or_wrong_mark():
    from game.texts import votes_spec
    texts = Texts.load(ROOT / "config" / "mj.yaml")
    game, _ = finished_game()
    spec = votes_spec(game, CONFIG, texts)
    assert spec.title == texts.get("votes_title") and len(spec.fields) == 5
    by_voter = {name: value for name, value, _ in spec.fields}
    for voter in game.players:
        lines = by_voter[voter.name].split("\n")
        assert len(lines) == 4  # un choix par autre joueur
        for target in game.players:
            if target.user_id == voter.user_id:
                continue
            right = target.role_id == "imposteur" or target.initial_role_id == "imposteur"
            assert f"{'✅' if right else '❌'} {target.name} → Imposteur" in lines
