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
            objective = "🤖" if player.role_id in game.config.scoring.auto_objectives else "✅" if player.user_id in game._objectives else "⏳"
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
    keys = {"DroidOrder": ("event_droid_title", "droid"), "DoubleFaceSwitch": ("event_double_title", "double_face"), "ThiefWindow": ("event_thief_title", "thief"), "PuppetOrder": ("event_puppet_title", "puppet"), "RoleStolen": ("event_stolen_title", "thief")}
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
