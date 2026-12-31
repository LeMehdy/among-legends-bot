"""Formatage pur des textes et spécifications d'embeds Among Legends."""
from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass
class EmbedSpec:
    title: str
    description: str
    color: str
    fields: list[tuple[str, str, bool]]
    footer: str | None = None


class Texts:
    def __init__(self, data: dict[str, Any], rng: random.Random | None = None):
        self.data = data
        self.rng = rng or random.Random()

    @classmethod
    def load(cls, path: str | Path, rng: random.Random | None = None) -> "Texts":
        with Path(path).open(encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return cls(data.get("texts", data), rng)

    def get(self, key: str, **fmt: Any) -> str:
        if key not in self.data:
            raise KeyError(f"Clé de texte absente : {key}")
        value = self.data[key]
        if isinstance(value, list):
            value = self.rng.choice(value)
        return str(value).format(**fmt)


PHASE_COLORS = {"LOBBY": "lobby", "ROLES_ASSIGNED": "roles", "IN_GAME": "in_game", "DEBATE": "debate", "VOTE": "vote", "RESULTS": "results", "CANCELLED": "cancelled"}


def panel_spec(game, texts: Texts, started_at_unix=None, dm_failures=()) -> EmbedSpec:
    phase = game.phase.name
    title = texts.get("panel_title", phase=texts.get("phase_" + phase.lower()))
    descriptions = {"LOBBY": "panel_lobby", "ROLES_ASSIGNED": "panel_roles_assigned", "IN_GAME": "panel_in_game", "DEBATE": "panel_debate", "VOTE": "panel_vote", "RESULTS": "panel_results", "CANCELLED": "panel_cancelled"}
    description = texts.get(descriptions[phase])
    if phase == "IN_GAME" and started_at_unix is not None:
        description += f"\n<t:{int(started_at_unix)}:R>"
    if dm_failures:
        description += "\n" + texts.get("panel_dm_failures", players=", ".join(f"<@{uid}>" for uid in dm_failures))
    indicators = []
    for player in game.players:
        if phase in ("DEBATE", "VOTE"):
            objective = "✅" if player.user_id in game._objectives else "⏳"
            indicator = f"📝 {objective}"
            if phase == "VOTE":
                indicator += "  🗳️ " + ("✅" if player.user_id in game._votes else "⏳")
            indicators.append(indicator)
        else:
            indicators.append("")
    lines = [f"{i}. {player.name}" + (f" — {indicators[i - 1]}" if indicators[i - 1] else "") for i, player in enumerate(game.players, 1)]
    fields = [(texts.get("panel_players", count=len(game.players), max=game.config.rules.player_count), "\n".join(lines) or "—", False)]
    if phase in ("DEBATE", "VOTE"):
        won = getattr(game, "_won", None)
        result = texts.get("result_win") if won is True else texts.get("result_loss") if won is False else texts.get("result_unknown")
        fields.append((texts.get("panel_lol_result"), result, True))
    host = next((player.name for player in game.players if player.user_id == game.host_id), "—")
    return EmbedSpec(title, description, PHASE_COLORS[phase], fields, texts.get("panel_host", host=host))


def leaderboard_spec(season, entries, texts: Texts) -> EmbedSpec:
    title = texts.get("stats_leaderboard_title", season=season.name)
    body = "\n".join(f"{i}. {e.name} — {e.points} pts · {e.games} parties · {e.wins} victoires" for i, e in enumerate(entries, 1))
    return EmbedSpec(title, body or texts.get("stats_none"), "results", [])


def profile_spec(profile, roles, achievement_count: int, texts: Texts, all_seasons=False) -> EmbedSpec:
    if profile is None:
        return EmbedSpec(texts.get("stats_profile_title"), texts.get("stats_none"), "results", [])
    roles_text = ", ".join(f"{roles.get(k, k)} ({v})" for k, v in sorted(profile.roles_played.items())) or "—"
    fields = [
        (texts.get("stats_games"), str(profile.games), True), (texts.get("stats_wins"), f"{profile.wins} ({profile.wins/profile.games:.0%})", True),
        (texts.get("stats_points"), str(profile.points), True), (texts.get("stats_average"), f"{profile.avg_points:.2f}", True),
        (texts.get("stats_best"), str(profile.best_game_points), True), (texts.get("stats_objectives"), f"{profile.objectives_done}/{profile.games} ({profile.objectives_done/profile.games:.0%})", True),
        (texts.get("stats_unmasked"), str(profile.times_unmasked), True), (texts.get("stats_accuracy"), f"{profile.guess_accuracy:.0%}", True),
        (texts.get("stats_roles"), roles_text, False), (texts.get("stats_achievements"), str(achievement_count), True),
    ]
    suffix = " · " + texts.get("stats_all_seasons") if all_seasons else ""
    return EmbedSpec(texts.get("stats_profile_title") + suffix, profile.name, "results", fields)


def history_spec(games, roles, texts: Texts) -> EmbedSpec:
    fields = []
    for game in games[:10]:
        import datetime as dt
        stamp = int(dt.datetime.fromisoformat(game.started_at).timestamp())
        verdict = texts.get("stats_victory") if game.won else texts.get("stats_defeat")
        players = []
        for _, name, initial, final, points in game.players:
            role = roles.get(initial, initial)
            if final != initial: role += texts.get("stats_role_arrow") + roles.get(final, final)
            players.append(texts.get("stats_history_player", player=name, role=role, points=points))
        fields.append((texts.get("stats_history_header", date=f"<t:{stamp}:d>", result=verdict), "\n".join(players), False))
    return EmbedSpec(texts.get("stats_history_title"), "" if fields else texts.get("stats_none"), "results", fields)


def achievements_spec(definitions, unlocked, texts: Texts) -> EmbedSpec:
    unlocked = {key: when for key, when, *_ in unlocked}
    import datetime as dt
    lines = []
    for item in definitions:
        if item["id"] in unlocked:
            when = int(dt.datetime.fromisoformat(unlocked[item["id"]]).timestamp())
            lines.append(f"✅ {item['emoji']} **{item['name']}** — <t:{when}:d>")
        else:
            lines.append(f"🔒 {item['emoji']} **{item['name']}** — {item['description']}")
    return EmbedSpec(texts.get("stats_achievements_title"), "\n".join(lines) or texts.get("stats_none"), "results", [])


def achievements_unlocked_spec(items, texts: Texts) -> EmbedSpec:
    body = "\n".join(f"{player} : {emoji} {name}" for player, emoji, name in items)
    return EmbedSpec("Succès débloqués", body or texts.get("stats_none"), "results", [])


def season_spec(season, texts: Texts) -> EmbedSpec:
    return EmbedSpec(season.name, texts.get("stats_season_started", date=season.started_at[:10]), "results", [])


def spectator_live_spec(game, texts: Texts, started_at_unix, votes_done: int) -> EmbedSpec:
    phase = texts.get("phase_" + game.phase.name.lower())
    description = f"{phase} · <t:{int(started_at_unix)}:R>" if started_at_unix else phase
    if game.phase.name == "VOTE":
        description += "\n" + texts.get("spectator_votes", done=votes_done, total=len(game.players))
    return EmbedSpec(texts.get("spectator_live_title"), description, "lobby", [(texts.get("spectator_players"), "\n".join(p.name for p in game.players) or "—", False)])


def spectator_reveal_spec(game, results, config, texts: Texts) -> EmbedSpec:
    roles = [f"{p.name} : {game.role_of(p.user_id).name}" + (f" (Juliette : {game.player(p.target_id).name})" if p.role_id == "romeo" and p.target_id else "") for p in game.players]
    entries = []
    for seconds, kind, data in game.timeline():
        mm, ss = divmod(int(seconds), 60)
        if kind == "accusation": line = texts.get("spectator_accuse", detective=data["detective"], suspect=data["suspect"], verdict=texts.get("accusation_right" if data["correct"] else "accusation_wrong"))
        elif kind == "malediction": line = texts.get("spectator_curse", thief=data["thief"], curse=data["curse"])
        elif kind == "droide": line = texts.get("spectator_droid", player=data["player"], order=data["order"])
        elif kind == "double_face": line = texts.get("spectator_double", allegiance=data["allegiance"])
        elif kind == "vol": line = texts.get("spectator_steal", thief=data["thief"], victim=data["victim"], role=config.roles[data["role"]].name)
        elif kind == "marionnettiste": line = texts.get("spectator_puppet", order=data["order"])
        else: line = texts.get("spectator_puppet", order=data.get("order", ""))
        entries.append(f"{mm:02}:{ss:02} · {line}")
    content = "\n".join([texts.get("spectator_roles_header"), *roles, "", texts.get("spectator_timeline_header"), *(entries or [texts.get("spectator_no_events")])])
    content = _truncate(content, 4000)
    return EmbedSpec(texts.get("spectator_reveal_title"), content, "results", [])


def role_dm_spec(game, user_id: int, config, texts: Texts) -> EmbedSpec:
    player = game.player(user_id)
    role = game.role_of(user_id)
    emoji = texts.get(f"role_emoji_{player.role_id}") if f"role_emoji_{player.role_id}" in texts.data else texts.get("role_emoji_default")
    fields = [(texts.get("field_objective"), role.objective, False)]
    if player.role_id == "romeo" and player.target_id is not None:
        target = game.player(player.target_id).name
        fields.append((texts.get("field_target"), texts.get("role_target_romeo", target=target), False))
    return EmbedSpec(f"{emoji} {role.name}", role.mj_intro, "roles", fields, texts.get("role_dm_footer"))


def side_quest_dm_spec(game, user_id: int, texts: Texts) -> EmbedSpec | None:
    role = game.side_quest_role(user_id)
    if role == "puppeteer":
        description = texts.get("side_puppeteer_dm", puppet=game.player(game.puppet_id).name, max_orders=game.config.side_quests.puppet.max_orders)
        return EmbedSpec(texts.get("side_quest_title"), description, "side_quest", [])
    if role == "puppet":
        return EmbedSpec(texts.get("side_quest_title"), texts.get("side_puppet_dm"), "side_quest", [])
    return None


def event_spec(event, texts: Texts) -> EmbedSpec:
    name = type(event).__name__
    keys = {"DroidOrder": ("event_droid_title", "droid"), "DoubleFaceSwitch": ("event_double_title", "double_face"), "ThiefWindow": ("event_thief_title", "thief"), "PuppetOrder": ("event_puppet_title", "puppet"), "RoleStolen": ("event_stolen_title", "thief"), "Accusation": ("event_accuse_title", "thief"), "CurseCast": ("event_curse_title", "thief"), "ThiefUnmasked": ("event_unmasked_title", "thief")}
    title_key, color = keys[name]
    title = texts.get(title_key)
    if name == "ThiefWindow":
        title += " — " + ("ouverte" if event.open else "fermée")
    return EmbedSpec(title, event.text, color, [])


def recap_spec(game, results, config, texts: Texts) -> EmbedSpec:
    fields = []
    medals = ("🥇", "🥈", "🥉")
    for i, row in enumerate(results.ranking):
        initial = config.roles[row.initial_role_id].name
        final = game.role_of(row.user_id).name
        role_text = initial if initial == final else f"{initial} → {final}"
        target = next((p.name for p in game.players if p.user_id == row.target_id), None)
        detail = [texts.get("recap_role", role=role_text)]
        if target:
            detail.append(texts.get("recap_target", target=target))
        detail.extend(texts.get("score_line", text=line.text, points=line.points) for line in row.lines)
        value = "\n".join(detail)
        rank = medals[i] if i < 3 else f"{i + 1}."
        score = f" — {row.total} pts"
        name = _truncate(row.name, max(0, 256 - len(rank) - 1 - len(score)))
        fields.append((f"{rank} {name}{score}", value, False))
    fields.append((texts.get("recap_side_title"), texts.get("recap_no_puppet") if results.puppeteer_id is None else texts.get("recap_puppet", puppeteer=game.player(results.puppeteer_id).name, puppet=game.player(results.puppet_id).name), False))
    spec = EmbedSpec(texts.get("recap_title"), "", "results", fields, texts.get("recap_footer"))
    # Discord permits 25 fields and 6000 combined embed characters.
    spec.fields = spec.fields[:25]
    spec.fields = [( _truncate(name, 256), _truncate(value, 1024), inline) for name, value, inline in spec.fields]
    budget = 6000 - len(spec.title) - len(spec.description) - len(spec.footer or "")
    bounded = []
    for index, (name, value, inline) in enumerate(spec.fields):
        reserve = sum(len(next_name) + 1 for next_name, _, _ in spec.fields[index + 1:])
        remaining = budget - len(name) - reserve
        if remaining < 1:
            break
        value = _truncate(value, min(1024, remaining))
        bounded.append((name, value, inline))
        budget -= len(name) + len(value)
    spec.fields = bounded
    return spec


def votes_spec(game, config, texts: Texts) -> EmbedSpec:
    """Tous les votes, révélés à la fin : votant -> rôle deviné pour chaque joueur."""
    votes = game.votes()
    fields = []
    for voter in game.players:
        guesses = votes.get(voter.user_id, {})
        lines = []
        for target in game.players:
            role = guesses.get(target.user_id)
            if role is None:
                continue
            right = role in (target.initial_role_id, target.role_id)
            lines.append(texts.get("votes_line", target=target.name, role=config.roles[role].name, mark="✅" if right else "❌"))
        if lines:
            fields.append((_truncate(voter.name, 256), _truncate("\n".join(lines), 1024), True))
    return EmbedSpec(texts.get("votes_title"), "", "results", fields[:25])


def _truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    if limit <= 1:
        return "…"[:limit]
    return value[:limit - 1].rstrip() + "…"


def lobby_text(game, texts: Texts) -> str:
    return texts.get("lobby", host=game.player(game.host_id).name, names=", ".join(p.name for p in game.players), count=len(game.players), max=game.config.rules.player_count)


def role_dm_text(game, user_id: int, config, texts: Texts) -> str:
    spec = role_dm_spec(game, user_id, config, texts)
    return "\n".join([spec.title, spec.description, *(f"{name} : {value}" for name, value, _ in spec.fields)])


def side_quest_dm_text(game, user_id: int, texts: Texts) -> str | None:
    spec = side_quest_dm_spec(game, user_id, texts)
    return None if spec is None else spec.description


def vote_options(game, voter_id: int, config) -> list[tuple[int, str, list[tuple[str, str]]]]:
    roles = [(role_id, role.name) for role_id, role in config.roles.items() if role.enabled]
    return [(player.user_id, player.name, list(roles)) for player in game.players if player.user_id != voter_id]


def side_options(game, voter_id: int, texts: Texts) -> tuple[str | None, list[tuple[int, str]]]:
    question = game.side_question(voter_id)
    if question is None:
        return None, []
    players = [(p.user_id, p.name) for p in game.players if p.user_id != voter_id]
    return (question, players + [(0, texts.get("side_nobody"))]) if question == "who_is_puppet" else (question, players)


def late_players_text(game, texts: Texts) -> str:
    """Mentionne chaque retardataire avec ce qu'il lui reste à faire ; vide si tout le monde est à jour."""
    votes, declarations = game.missing_voters(), game.missing_declarations()
    parts = []
    for player in game.players:
        todo = [texts.get(key) for key, missing in (("late_vote", votes), ("late_objective", declarations)) if player.user_id in missing]
        if todo:
            parts.append(f"<@{player.user_id}> ({' + '.join(todo)})")
    return ", ".join(parts)


def status_text(game, texts: Texts) -> str:
    phase = texts.get("phase_" + game.phase.name.lower())
    missing_votes = ", ".join(game.player(uid).name for uid in game.missing_voters()) if game.phase.name in ("VOTE", "DEBATE") else "personne"
    missing_decl = ", ".join(game.player(uid).name for uid in game.missing_declarations()) if game.phase.name in ("VOTE", "DEBATE") else "personne"
    won = getattr(game, "_won", None)
    result = texts.get("result_win") if won is True else texts.get("result_loss") if won is False else texts.get("result_unknown")
    return texts.get("status", phase=phase, missing_votes=missing_votes or "personne", missing_declarations=missing_decl or "personne", result=result)


def recap_text(game, results, config, texts: Texts) -> str:
    spec = recap_spec(game, results, config, texts)
    return "\n".join([spec.title, *(f"{name}\n{value}" for name, value, _ in spec.fields)])
