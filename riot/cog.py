"""Commandes /tag et vérification automatique des missions après la partie LoL."""
from __future__ import annotations

import datetime as dt
import logging
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import discord
import yaml
from discord import app_commands
from discord.ext import commands, tasks

from game.engine import Phase
from game.texts import Texts
from riot.checks import MatchData, Verdict, locate, match_overlaps, verify
from riot.client import RiotClient, RiotError, RiotKeyError, RiotNotFound
from riot.store import TagStore, TagTaken, parse_riot_id

ROOT = Path(__file__).resolve().parents[1]
LOGGER = logging.getLogger(__name__)
GIVE_UP_AFTER = dt.timedelta(minutes=10)
COLOR = 0x3498DB


@dataclass
class Check:
    """Suivi de la vérification d'une partie."""
    game: object
    reminded: bool = False
    finished_at: dt.datetime | None = None
    closed: bool = False
    puuids: dict[int, str] | None = None
    won: bool | None = None
    verdicts: dict[int, Verdict] = field(default_factory=dict)
    declared: dict[int, bool] = field(default_factory=dict)
    overridden: bool = False

    def dump(self) -> dict:
        """Ce qui doit survivre à un redémarrage, compatible JSON."""
        return {"reminded": self.reminded, "finished_at": self.finished_at.isoformat() if self.finished_at else None, "closed": self.closed,
                "won": self.won, "verdicts": {uid: [v.done, v.detail] for uid, v in self.verdicts.items()}}

    @classmethod
    def load(cls, game, data: dict) -> Check:
        finished_at = dt.datetime.fromisoformat(data["finished_at"]) if data["finished_at"] else None
        verdicts = {int(uid): Verdict(*row) for uid, row in data["verdicts"].items()}
        return cls(game, data["reminded"], finished_at, data["closed"], won=data["won"], verdicts=verdicts)


class RiotCog(commands.Cog):
    tag = app_commands.Group(name="tag", description="Ton tag LoL, pour vérifier tes missions")

    def __init__(self, bot, client: RiotClient | None = None):
        self.bot = bot
        config = yaml.safe_load((ROOT / "config" / "riot.yaml").read_text(encoding="utf-8"))
        self.texts = Texts(config["texts"])
        self.order_checks = config["order_checks"]
        key = getattr(bot.settings, "riot_api_key", None)
        self.client = client or (RiotClient(key, bot.settings.riot_region) if key else None)
        self.store = TagStore(bot.storage)
        self.check: Check | None = None

    async def cog_load(self) -> None:
        await self.store.setup()
        if self.client is None:
            LOGGER.info("RIOT_API_KEY absente : les missions restent sur déclaration")
        else:
            self.watch.start()

    async def cog_unload(self) -> None:
        self.watch.cancel()
        if self.client is not None:
            await self.client.close()

    # ── Commandes ────────────────────────────────────────────────────────
    @tag.command(name="definir", description="Enregistre ton tag LoL")
    @app_commands.describe(tag_lol="Ton tag complet, par exemple Pseudo#EUW")
    async def tag_set(self, interaction: discord.Interaction, tag_lol: str):
        riot_id = parse_riot_id(tag_lol)
        if riot_id is None:
            await interaction.response.send_message(self.texts.get("tag_invalid"), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        reply = "tag_saved_unchecked"
        if self.client is not None:
            try:
                await self.client.puuid(riot_id.game_name, riot_id.tag_line)
                reply = "tag_saved"
            except RiotNotFound:
                await interaction.followup.send(self.texts.get("tag_unknown", tag=riot_id), ephemeral=True)
                return
            except RiotError as error:
                LOGGER.warning("Tag non vérifié : %s", error)
        try:
            await self.store.set(interaction.user.id, riot_id)
        except TagTaken:
            reply = "tag_taken"
        await interaction.followup.send(self.texts.get(reply, tag=riot_id), ephemeral=True)

    @tag.command(name="voir", description="Affiche ton tag LoL enregistré")
    async def tag_show(self, interaction: discord.Interaction):
        riot_id = await self.store.get(interaction.user.id)
        text = self.texts.get("tag_current", tag=riot_id) if riot_id else self.texts.get("tag_none")
        await interaction.response.send_message(text, ephemeral=True)

    @tag.command(name="retirer", description="Efface ton tag LoL")
    async def tag_remove(self, interaction: discord.Interaction):
        removed = await self.store.remove(interaction.user.id)
        await interaction.response.send_message(self.texts.get("tag_removed" if removed else "tag_none"), ephemeral=True)

    # ── Vérification ─────────────────────────────────────────────────────
    @tasks.loop(seconds=30)
    async def watch(self):
        """Suit la partie en cours et la cherche chez Riot dès qu'elle est finie."""
        try:
            await self.step(dt.datetime.now(dt.timezone.utc))
        except Exception:
            LOGGER.exception("Riot verification failed")

    async def step(self, now: dt.datetime) -> None:
        cog = self.bot.get_cog("GameCog")
        game = cog.game if cog else None
        if game is None:
            return
        if self.check is None or self.check.game is not game:
            # Partie reprise après un redémarrage : ne pas refaire la vérification ni écraser l'hôte.
            saved = await self.store.load_check(cog.started_at.isoformat()) if cog.started_at else None
            self.check = Check.load(game, saved) if saved else Check(game)
        check = self.check
        if game.phase in (Phase.ROLES_ASSIGNED, Phase.IN_GAME) and not check.reminded:
            check.reminded = True
            missing = [p.user_id for p in game.players if await self.store.get(p.user_id) is None]
            if missing:
                await cog.channel.send(self.texts.get("reminder", players=", ".join(f"<@{uid}>" for uid in missing)))
        if game.phase not in (Phase.DEBATE, Phase.VOTE) or check.closed or cog.started_at is None:
            return
        key = cog.started_at.isoformat()
        if check.finished_at is None:
            check.finished_at = now
            await self.store.save_check(key, check.dump())
        try:
            data = await self.find_match(check, cog.started_at)
        except RiotKeyError as error:
            LOGGER.error("%s", error)
            check.closed = True
            await self.store.save_check(key, check.dump())
            await cog.channel.send(self.texts.get("key_refused"))
            return
        except RiotError as error:
            LOGGER.warning("Riot : %s", error)
            data = None
        # La partie a pu être annulée ou publiée pendant les appels à Riot.
        if cog.game is not game or game.phase not in (Phase.DEBATE, Phase.VOTE):
            return
        if data is None:
            if not check.closed and now - check.finished_at >= GIVE_UP_AFTER:
                check.closed = True
                await self.store.save_check(key, check.dump())
                await cog.channel.send(self.texts.get("not_found"))
            return
        check.closed = True
        check.won = data.won
        check.verdicts = verify(game, data, _ms(cog.started_at), self.order_checks)
        game.set_match_result(data.won)
        await self.store.save_check(key, check.dump())
        await cog.refresh_panel()
        await cog.channel.send(self.texts.get("found", result=self.texts.get("win" if data.won else "loss")))
        for user_id, verdict in check.verdicts.items():
            key = {True: "dm_done", False: "dm_failed", None: "dm_unknown"}[verdict.done]
            await cog.send_dm(user_id, embed=discord.Embed(title=self.texts.get("dm_title"), description=self.texts.get(key, detail=verdict.detail), color=COLOR))

    async def find_match(self, check: Check, started_at: dt.datetime) -> MatchData | None:
        """Cherche la partie commune aux joueurs, jouée pendant la partie du bot."""
        if check.puuids is None:
            puuids, tagged = {}, False
            for player in check.game.players:
                riot_id = await self.store.get(player.user_id)
                if riot_id is None:
                    continue
                tagged = True
                try:
                    puuids[player.user_id] = await self.client.puuid(riot_id.game_name, riot_id.tag_line)
                except RiotNotFound:
                    LOGGER.warning("Tag LoL introuvable pour le joueur %s", player.user_id)
            check.puuids = puuids
            check.closed = not tagged  # personne n'a de tag : le rappel a déjà été envoyé
        if not check.puuids:
            return None
        # L'hôte peut cliquer sur « Partie lancée » bien après le vrai début.
        since = int(started_at.timestamp()) - 3600
        seen = Counter()
        for puuid in check.puuids.values():
            seen.update(await self.client.match_ids(puuid, since))
        found = []
        for match_id, count in seen.items():
            if count * 2 <= len(check.puuids):
                continue
            try:
                match = await self.client.match(match_id)
            except RiotNotFound:
                continue
            if match_overlaps(match, _ms(started_at), _ms(check.finished_at)) and (place := locate(match, check.puuids)):
                found.append((match["info"]["gameStartTimestamp"], match_id, match, place))
        if not found:
            return None
        _, match_id, match, (team_id, participants) = min(found, key=lambda row: row[0])
        try:
            timeline = await self.client.timeline(match_id)
        except RiotNotFound:
            timeline = None
        return MatchData(match, timeline, team_id, participants)

    # ── Points d'appel de la fin de partie (game/cog.py) ─────────────────
    def apply_verdicts(self, game, force: bool = False) -> None:
        """Remplace les déclarations par les verdicts, juste avant l'affichage des résultats.

        Sans `force`, rien ne change tant qu'il manque un vote ou une déclaration invérifiable :
        le panneau montrerait sinon quels joueurs ont un rôle vérifiable.
        """
        check = self.check
        if check is None or check.game is not game or not check.verdicts or game.phase is not Phase.VOTE:
            return
        if game._won != check.won:
            check.overridden = True
            return
        check.overridden = False
        proven = {uid: v.done for uid, v in check.verdicts.items() if v.done is not None}
        # Objectif calculé par le moteur (votes de l'Escroc) : la déclaration est ignorée.
        automatic = {p.user_id for p in game.players if p.role_id in game.config.scoring.auto_objectives}
        missing = set(game.missing_declarations())
        if not force and (game.missing_voters() or missing - proven.keys() - automatic):
            return
        check.declared = dict(game._objectives)
        for user_id in missing & automatic:
            game.declare_objective(user_id, False)
        for user_id, done in proven.items():
            game.declare_objective(user_id, done)

    def recap_embed(self, game) -> discord.Embed | None:
        """Détail public des vérifications, une fois les rôles révélés."""
        check = self.check
        if check is None or check.game is not game or not check.verdicts:
            return None
        embed = discord.Embed(title=self.texts.get("recap_title"), color=COLOR)
        if check.overridden:
            embed.description = self.texts.get("overridden")
            return embed
        automatic = game.config.scoring.auto_objectives
        for player in game.players:
            verdict = check.verdicts[player.user_id]
            key = {True: "recap_done", False: "recap_failed", None: "recap_unknown"}[verdict.done]
            value = verdict.detail if player.role_id == "escroc" else self.texts.get(key, detail=verdict.detail)
            declared = check.declared.get(player.user_id)
            if verdict.done is not None and declared not in (None, verdict.done) and player.role_id not in automatic:
                value += "\n" + self.texts.get("recap_lied")
            embed.add_field(name=f"{player.name} ({game.role_of(player.user_id).name})"[:256], value=value[:1024], inline=False)
        return embed


def _ms(value: dt.datetime) -> int:
    return int(value.timestamp() * 1000)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(RiotCog(bot))
