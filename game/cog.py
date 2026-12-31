"""Discord orchestration for Among Legends."""
from __future__ import annotations

import datetime as dt
import logging
import random
import time
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from game.engine import Game, GameError, Phase, ThiefUnmasked, dump_game, load_config, load_game
from game.achievements import achievements_to_unlock, load_achievements
from game.texts import EmbedSpec, Texts, achievements_unlocked_spec, event_spec, late_players_text, panel_spec, recap_spec, role_dm_spec, side_options, side_quest_dm_spec, spectator_live_spec, spectator_reveal_spec, vote_options, votes_spec

ROOT = Path(__file__).resolve().parents[1]
LOGGER = logging.getLogger(__name__)
DM_RETRY_SECONDS = 60
NUDGE_COOLDOWN_SECONDS = 60
EMBED_COLORS = {"lobby": 0x3498DB, "roles": 0x9B59B6, "in_game": 0xE67E22, "debate": 0xF1C40F, "vote": 0xE74C3C, "results": 0x2ECC71, "cancelled": 0x95A5A6, "side_quest": 0x1ABC9C, "droid": 0x5865F2, "double_face": 0x9B59B6, "thief": 0xE67E22, "puppet": 0x1ABC9C}


def to_embed(spec: EmbedSpec) -> discord.Embed:
    """Convertit une spécification de texte en embed Discord."""
    embed = discord.Embed(title=spec.title, description=spec.description, color=EMBED_COLORS[spec.color])
    for name, value, inline in spec.fields[:25]:
        embed.add_field(name=name[:256], value=value[:1024] or "—", inline=inline)
    if spec.footer:
        embed.set_footer(text=spec.footer[:2048])
    return embed


class GameCog(commands.Cog):
    """Commandes et interactions de partie."""

    def __init__(self, bot):
        self.bot = bot
        self.config = load_config(ROOT / "config" / "roles.yaml")
        self.texts = Texts.load(ROOT / "config" / "mj.yaml")
        self.game: Game | None = None
        self.channel = None
        self.panel_message = None
        self.panel_view: PanelView | None = None
        self.started_at: dt.datetime | None = None
        self.dm_failures: list[int] = []
        self.spectator_message = None
        self.dm_retry_at: dict[int, float] = {}
        self.last_nudge = 0.0
        self.catching_up = False

    async def cog_load(self):
        """Réactive les boutons des MP et reprend la partie interrompue par un redémarrage."""
        for view in (RoleView(self, "voleur"), DetectiveView(self), OrderView(self)):
            self.bot.add_view(view)
        try:
            await self.restore()
        except Exception:
            LOGGER.exception("Could not restore the active game")

    async def restore(self):
        """Recharge la partie sauvegardée, son panneau et ses minuteurs."""
        data = await self.bot.storage.load_active_game()
        if data is None:
            return
        # Tout est relu avant d'être affecté : une sauvegarde illisible ne laisse pas une demi-partie.
        game = load_game(self.config, data["game"])
        channel = self.bot.get_partial_messageable(data["channel_id"])
        started_at = dt.datetime.fromisoformat(data["started_at"]) if data["started_at"] else None
        self.game, self.channel, self.started_at = game, channel, started_at
        self.dm_failures = data["dm_failures"]
        self.panel_message = channel.get_partial_message(data["panel_message_id"])
        spectator_id = getattr(self.bot.settings, "spectator_channel_id", None)
        if spectator_id and data["spectator_message_id"]:
            self.spectator_message = self.bot.get_partial_messageable(spectator_id).get_partial_message(data["spectator_message_id"])
        self.panel_view = PanelView(self)
        self.panel_view.configure(game.phase, len(game.players) == self.config.rules.player_count, bool(self.dm_failures))
        self.bot.add_view(self.panel_view, message_id=data["panel_message_id"])
        for player in game.players:
            if curses := game.pending_curses(player.user_id):
                self.bot.add_view(CurseView(self, player.user_id, curses))
        if game.phase is Phase.IN_GAME:
            self.catching_up = True
            self.timer_loop.start()
        LOGGER.info("Active game restored in phase %s", game.phase.name)
        await self.refresh_panel()
        await channel.send(self.say("announce_restored"))

    async def save(self):
        """Sauvegarde la partie en cours. Un échec est journalisé sans interrompre le jeu."""
        storage = getattr(self.bot, "storage", None)
        # Une fois les résultats affichés, c'est record_game qui efface la sauvegarde : s'il échoue,
        # un redémarrage ramène au vote et les points ne sont pas perdus.
        if storage is None or not self.game or not self.panel_message or self.game.phase is Phase.RESULTS:
            return
        try:
            if self.game.phase is Phase.CANCELLED:
                await storage.clear_active_game()
                return
            await storage.save_active_game({
                "game": dump_game(self.game), "channel_id": self.channel.id, "panel_message_id": self.panel_message.id,
                "spectator_message_id": self.spectator_message.id if self.spectator_message else None,
                "started_at": self.started_at.isoformat() if self.started_at else None, "dm_failures": self.dm_failures})
        except Exception:
            LOGGER.exception("Could not save the active game")

    def say(self, key, **fmt):
        """Formate un texte configuré."""
        return self.texts.get(key, **fmt)

    async def error(self, interaction, message):
        """Répond en éphémère, même si l'interaction est déjà acquittée."""
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    def host_check(self, interaction):
        """Indique si l'utilisateur est l'hôte courant."""
        return self.game is not None and interaction.user.id == self.game.host_id

    def player_check(self, interaction):
        """Indique si l'utilisateur participe à la partie."""
        return self.game is not None and any(p.user_id == interaction.user.id for p in self.game.players)

    async def send_dm(self, user_id, content=None, embed=None, view=None) -> bool:
        """Envoie un message privé avec son embed et sa vue facultative."""
        try:
            user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
            await user.send(content=content, embed=embed, view=view)
            return True
        except (discord.HTTPException, aiohttp.ClientError, OSError):
            return False

    async def deliver(self, event) -> bool:
        """Envoie un événement en MP. En cas d'échec il reste en attente, sans rien dire dans le salon."""
        user_id = event.recipient_id
        if not any(other.recipient_id == user_id for other in self.game.pending):
            if await self.send_dm(user_id, embed=to_embed(event_spec(event, self.texts))):
                return True
            self.dm_retry_at[user_id] = time.time() + DM_RETRY_SECONDS
        # Des événements plus anciens attendent déjà : celui-ci passe après eux.
        self.game.pending.append(event)
        await self.save()
        return False

    async def flush_pending(self):
        """Tente d'envoyer les événements en attente, dans l'ordre, en espaçant les essais par joueur."""
        game, now = self.game, time.time()
        for event in list(game.pending):
            user_id = event.recipient_id
            # Entre-temps, « Mon rôle » a pu afficher l'événement.
            if event not in game.pending or self.dm_retry_at.get(user_id, 0) > now:
                continue
            if await self.send_dm(user_id, embed=to_embed(event_spec(event, self.texts))):
                self.dm_retry_at.pop(user_id, None)
                game.mark_received(event, time.time())
                if event in game.pending:
                    game.pending.remove(event)
                await self.save()
            else:
                LOGGER.warning("Could not deliver timed event to %s", user_id)
                self.dm_retry_at[user_id] = now + DM_RETRY_SECONDS

    def role_view_for(self, role_id):
        """Construit les actions privées adaptées au rôle."""
        return RoleView(self, role_id) if role_id == "voleur" else DetectiveView(self) if role_id == "vole" else None

    async def refresh_panel(self):
        """Met à jour l'embed unique et ses boutons pour la phase actuelle."""
        if not self.game or not self.panel_message or not self.panel_view:
            return
        await self.save()
        started = self.started_at.timestamp() if self.started_at else None
        full = len(self.game.players) == self.config.rules.player_count
        self.panel_view.configure(self.game.phase, full, bool(self.dm_failures))
        try:
            await self.panel_message.edit(embed=to_embed(panel_spec(self.game, self.texts, started, self.dm_failures)), view=self.panel_view)
        except (discord.HTTPException, aiohttp.ClientError, OSError):
            # Un panneau supprimé ou une erreur passagère ne doit pas bloquer la suite (résultats compris).
            LOGGER.exception("Could not update the game panel")
        await self.refresh_spectator()

    async def refresh_spectator(self, cancelled=False):
        if not getattr(self.bot.settings, "spectator_channel_id", None) or not self.game:
            return
        # Après une annulation ou les résultats, le message live est clos : ne pas en reposter un.
        if not cancelled and (self.game.phase in (Phase.CANCELLED, Phase.RESULTS) and self.spectator_message is None):
            return
        if not cancelled and self.game.phase is Phase.CANCELLED:
            return
        try:
            channel = self.bot.get_channel(self.bot.settings.spectator_channel_id)
            if channel is None:
                channel = await self.bot.fetch_channel(self.bot.settings.spectator_channel_id)
            if cancelled:
                spec = EmbedSpec("Partie annulée", self.texts.get("spectator_cancelled"), "cancelled", [])
            else:
                votes = len(self.game._votes) if self.game.phase is Phase.VOTE else 0
                started = self.started_at.timestamp() if self.started_at else None
                spec = spectator_live_spec(self.game, self.texts, started, votes)
            embed = to_embed(spec)
            if self.spectator_message is None:
                self.spectator_message = await channel.send(embed=embed)
            else:
                await self.spectator_message.edit(embed=embed)
            if cancelled:
                self.spectator_message = None
        except Exception:
            LOGGER.exception("Could not update spectator channel")

    async def create_panel(self, interaction):
        """Publie le panneau permanent de la partie."""
        self.panel_view = PanelView(self)
        self.panel_view.configure(self.game.phase, len(self.game.players) == self.config.rules.player_count, False)
        await interaction.response.send_message(embed=to_embed(panel_spec(self.game, self.texts)), view=self.panel_view)
        # Le message d'interaction s'édite avec un jeton valable 15 min : passé ce délai
        # (lobby long, partie LoL), le panneau ne changeait plus. On l'édite via le salon.
        sent = await interaction.original_response()
        self.panel_message = self.channel.get_partial_message(sent.id)
        await self.refresh_spectator()
        await self.save()

    @app_commands.command(name="partie", description="Ouvre un lobby Among Legends")
    @app_commands.guild_only()
    async def partie(self, interaction: discord.Interaction):
        """Crée une partie et son panneau de contrôle."""
        # Une partie terminée ou annulée ne bloque pas la suivante.
        if self.game and self.game.phase not in (Phase.RESULTS, Phase.CANCELLED):
            await interaction.response.send_message(self.say("already_running"), ephemeral=True)
            return
        self.game = Game(self.config, interaction.user.id)
        self.game.join(interaction.user.id, interaction.user.display_name)
        # Rien de la partie précédente ne doit se retrouver dans celle-ci, ni dans sa sauvegarde.
        self.started_at, self.panel_message, self.dm_failures = None, None, []
        self.dm_retry_at, self.last_nudge, self.catching_up = {}, 0.0, False
        self.channel = interaction.channel
        await self.create_panel(interaction)

    @app_commands.command(name="role", description="Rappelle ton rôle secret")
    @app_commands.guild_only()
    async def role(self, interaction: discord.Interaction):
        """Affiche le rôle secret du joueur."""
        if not self.player_check(interaction):
            await self.error(interaction, self.say("player_only"))
            return
        await self.send_role_ephemeral(interaction)

    async def send_role_ephemeral(self, interaction):
        """Répond avec l'embed de rôle et la quête éventuelle."""
        try:
            player_id = interaction.user.id
            spec = role_dm_spec(self.game, player_id, self.config, self.texts)
            if self.game.player(player_id).role_id == "double_face" and self.game.phase is Phase.IN_GAME:
                spec.description += "\n" + self.say("alignment", alignment=self.say(f"camp_{self.game.current_allegiance(player_id, time.time())}"))
            embeds = [to_embed(spec)]
            quest = side_quest_dm_spec(self.game, player_id, self.texts)
            if quest:
                embeds.append(to_embed(quest))
            role_view = self.role_view_for(self.game.player(player_id).role_id)
            if quest and self.game.side_quest_role(player_id) == "puppeteer":
                quest_view = OrderView(self)
                if role_view:
                    for item in quest_view.children:
                        quest_view.remove_item(item)
                        role_view.add_item(item)
                else:
                    role_view = quest_view
            waiting = [event for event in self.game.pending if event.recipient_id == player_id][:10 - len(embeds)]
            embeds += [to_embed(event_spec(event, self.texts)) for event in waiting]
            await interaction.response.send_message(embeds=embeds, view=role_view or discord.utils.MISSING, ephemeral=True)
            curses = self.game.pending_curses(player_id)
            if curses:
                await interaction.followup.send(self.curse_prompt(curses), view=CurseView(self, player_id, curses), ephemeral=True)
            if waiting:
                for event in waiting:
                    self.game.mark_received(event, time.time())
                self.game.pending = [event for event in self.game.pending if event not in waiting]
                await self.save()
        except GameError as error:
            await self.error(interaction, str(error))

    def curse_prompt(self, curses):
        """Texte qui accompagne les boutons de malédiction (leurs libellés sont coupés à 80 caractères)."""
        return "\n".join([self.say("choose_curse"), *(f"• {curse}" for curse in curses)])

    @app_commands.command(name="statut", description="État de la partie")
    @app_commands.guild_only()
    async def statut(self, interaction: discord.Interaction):
        """Affiche le panneau en privé."""
        if not self.game:
            await self.error(interaction, self.say("player_only"))
            return
        started = self.started_at.timestamp() if self.started_at else None
        await interaction.response.send_message(embed=to_embed(panel_spec(self.game, self.texts, started, self.dm_failures)), ephemeral=True)

    @app_commands.command(name="annuler", description="Annule la partie (hôte)")
    @app_commands.guild_only()
    async def annuler(self, interaction: discord.Interaction):
        """Annule la partie courante."""
        if not self.host_check(interaction):
            await self.error(interaction, self.say("host_only"))
            return
        await interaction.response.defer(ephemeral=True)
        await self.finish_cleanup(cancel=True)
        await interaction.followup.send(self.say("cancelled"), ephemeral=True)

    async def finish_cleanup(self, cancel=False):
        """Arrête les minuteurs et conserve le panneau final."""
        if cancel and self.game and self.game.phase not in (Phase.RESULTS, Phase.CANCELLED):
            self.game.cancel()
            await self.channel.send(self.say("announce_cancelled"))
            await self.refresh_spectator(cancelled=True)
        if self.timer_loop.is_running():
            self.timer_loop.cancel()
        await self.refresh_panel()

    async def send_roles(self, only_user_ids=None):
        """Envoie les embeds rôle et quête aux joueurs ciblés."""
        failures = []
        allowed = set(only_user_ids) if only_user_ids is not None else None
        for player in self.game.players:
            if allowed is not None and player.user_id not in allowed:
                continue
            role = role_dm_spec(self.game, player.user_id, self.config, self.texts)
            delivered = await self.send_dm(player.user_id, embed=to_embed(role), view=self.role_view_for(player.role_id))
            if not delivered:
                failures.append(player.user_id)
            quest = side_quest_dm_spec(self.game, player.user_id, self.texts)
            if quest:
                view = OrderView(self) if self.game.side_quest_role(player.user_id) == "puppeteer" else None
                if not await self.send_dm(player.user_id, embed=to_embed(quest), view=view):
                    failures.append(player.user_id)
        return sorted(set(failures))

    async def distribute(self, interaction):
        """Tire les rôles, envoie les MP et actualise le panneau."""
        await interaction.response.defer(ephemeral=True, thinking=True)
        self.game.assign_roles(random.Random())
        await self.save()
        self.dm_failures = await self.send_roles()
        await self.channel.send(self.say("announce_assigned"))
        await self.refresh_panel()
        await interaction.followup.send(self.say("assigned"), ephemeral=True)

    async def start_match(self, interaction):
        """Démarre la partie League of Legends."""
        await interaction.response.defer(ephemeral=True)
        self.started_at = dt.datetime.now(dt.timezone.utc)
        self.game.start_match(time.time())
        await self.channel.send(self.say("announce_started"))
        self.timer_loop.start()
        await self.refresh_panel()

    @tasks.loop(seconds=5)
    async def timer_loop(self):
        """Distribue les événements temporels en messages privés."""
        if not self.game:
            return
        try:
            events = self.game.due_events(time.time())
            if self.catching_up:
                # Après une coupure, seul le dernier événement de chaque sorte compte encore.
                events = list({(type(event), event.recipient_id): event for event in events}.values())
                self.catching_up = False
            if events:
                self.game.pending.extend(events)
                await self.save()
        except Exception:
            LOGGER.exception("Timer event generation failed")
            return
        try:
            await self.flush_pending()
        except Exception:
            LOGGER.exception("Timer event delivery failed")

    async def finish_match(self, interaction):
        """Ouvre le débat après la partie LoL."""
        await interaction.response.defer(ephemeral=True)
        self.timer_loop.cancel()
        self.game.start_debate()
        await self.channel.send(self.say("announce_debate"))
        await self.refresh_panel()

    async def publish_results(self, interaction, force=False):
        """Calcule, sauvegarde et publie le récapitulatif."""
        await interaction.response.defer(ephemeral=True)
        riot = self.bot.get_cog("RiotCog")
        try:
            if riot:
                riot.apply_verdicts(self.game, force)
            self.game.show_results(force=force)
        except GameError as error:
            await self.error(interaction, self.say("missing", error=error))
            return
        results = self.game.compute_results()
        saved = True
        game_id = None
        try:
            game_id = await self.bot.storage.record_game(self.game, results, interaction.guild_id, self.started_at, dt.datetime.now(dt.timezone.utc))
        except Exception:
            saved = False
            LOGGER.exception("Could not save game statistics")
        await self.refresh_panel()
        await self.channel.send(embed=to_embed(recap_spec(self.game, results, self.config, self.texts)))
        await self.channel.send(embed=to_embed(votes_spec(self.game, self.config, self.texts)))
        if riot and (verified := riot.recap_embed(self.game)):
            await self.channel.send(embed=verified)
        if saved:
            try:
                definitions = {item["id"]: item for item in load_achievements(ROOT / "config" / "achievements.yaml")}
                unlocked = []
                now = dt.datetime.now(dt.timezone.utc)
                for rank, player in enumerate(results.ranking, 1):
                    history = await self.bot.storage.recent_results(player.user_id, 50)
                    found_total = await self.bot.storage.impostor_found_count(player.user_id)
                    profile = await self.bot.storage.profile(player.user_id)
                    ids = achievements_to_unlock(
                        player, rank=rank, won=bool(self.game._won), history=history,
                        impostor_found_total=found_total, games_played=profile.games if profile else 0)
                    for achievement_id in ids:
                        if await self.bot.storage.unlock_achievement(player.user_id, achievement_id, now, game_id):
                            definition = definitions[achievement_id]
                            unlocked.append((player.name, definition["emoji"], definition["nom"]))
                if unlocked:
                    await self.channel.send(embed=to_embed(achievements_unlocked_spec(unlocked, self.texts)))
            except Exception:
                LOGGER.exception("Could not evaluate or publish achievements")
        await self.publish_spectator_results(results)
        if not saved:
            await interaction.followup.send(self.say("stats_failed"), ephemeral=True)

    async def publish_spectator_results(self, results):
        if not getattr(self.bot.settings, "spectator_channel_id", None):
            return
        try:
            channel = self.bot.get_channel(self.bot.settings.spectator_channel_id)
            if channel is None:
                channel = await self.bot.fetch_channel(self.bot.settings.spectator_channel_id)
            await channel.send(embed=to_embed(recap_spec(self.game, results, self.config, self.texts)))
            await channel.send(embed=to_embed(votes_spec(self.game, self.config, self.texts)))
            await channel.send(embed=to_embed(spectator_reveal_spec(self.game, results, self.config, self.texts)))
            self.spectator_message = None
        except Exception:
            LOGGER.exception("Could not publish spectator results")


class PanelView(discord.ui.View):
    """Vue persistante dont les actions changent avec la phase."""

    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog
        self.buttons = {}
        definitions = [("join", "join", discord.ButtonStyle.success, 0), ("leave", "leave", discord.ButtonStyle.secondary, 0), ("draw", "draw", discord.ButtonStyle.primary, 0), ("cancel", "cancel", discord.ButtonStyle.danger, 0), ("launch", "launch", discord.ButtonStyle.primary, 0), ("resend", "resend", discord.ButtonStyle.secondary, 0), ("my_role", "my_role", discord.ButtonStyle.secondary, 1), ("finish", "finish", discord.ButtonStyle.primary, 0), ("win", "win", discord.ButtonStyle.success, 0), ("loss", "loss", discord.ButtonStyle.danger, 0), ("objective", "objective", discord.ButtonStyle.success, 1), ("start_vote", "start_vote", discord.ButtonStyle.primary, 1), ("vote", "vote", discord.ButtonStyle.success, 0), ("nudge", "nudge", discord.ButtonStyle.secondary, 1), ("results", "results", discord.ButtonStyle.primary, 1), ("claim_host", "claim_host", discord.ButtonStyle.secondary, 1)]
        for key, text_key, style, row in definitions:
            button = discord.ui.Button(label=cog.say(text_key), style=style, row=row, custom_id=f"among:panel:{key}")
            button.callback = self.callbacks()[key]
            self.buttons[key] = button

    def callbacks(self):
        """Retourne les callbacks des boutons du panneau."""
        return {"join": self.join, "leave": self.leave, "draw": self.draw, "cancel": self.cancel, "launch": self.launch, "resend": self.resend, "my_role": self.my_role, "finish": self.finish, "win": lambda i: self.set_result(i, True), "loss": lambda i: self.set_result(i, False), "objective": self.objective, "start_vote": self.start_vote, "vote": self.vote, "nudge": self.nudge, "results": self.results, "claim_host": self.claim_host}

    def configure(self, phase, is_full, has_dm_failures):
        """Affiche uniquement les boutons associés à la phase."""
        self.clear_items()
        keys = {Phase.LOBBY: ["join", "leave", "draw", "cancel"], Phase.ROLES_ASSIGNED: ["launch", "resend", "my_role", "cancel"], Phase.IN_GAME: ["finish", "my_role", "cancel"], Phase.DEBATE: ["win", "loss", "objective", "start_vote", "my_role", "cancel"], Phase.VOTE: ["vote", "objective", "win", "loss", "nudge", "results", "cancel"], Phase.RESULTS: [], Phase.CANCELLED: []}[phase]
        if phase is Phase.ROLES_ASSIGNED and not has_dm_failures:
            keys.remove("resend")
        if keys:
            keys.append("claim_host")
        for key in keys:
            button = self.buttons[key]
            button.disabled = key == "draw" and not is_full
            self.add_item(button)

    async def guard(self, interaction, host=False, player=False):
        """Vérifie les droits et fournit une réponse d'erreur."""
        if host and not self.cog.host_check(interaction):
            await self.cog.error(interaction, self.cog.say("host_only"))
            return False
        if host:
            self.cog.game.host_is_active()
        if player and not self.cog.player_check(interaction):
            await self.cog.error(interaction, self.cog.say("player_only"))
            return False
        return True

    async def join(self, interaction):
        """Ajoute le joueur au lobby."""
        await self.change_player(interaction, True)

    async def leave(self, interaction):
        """Retire le joueur du lobby."""
        await self.change_player(interaction, False)

    async def change_player(self, interaction, joining):
        """Effectue une entrée ou sortie du lobby."""
        if not await self.guard(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            if joining:
                self.cog.game.join(interaction.user.id, interaction.user.display_name)
            else:
                self.cog.game.leave(interaction.user.id)
            await self.cog.refresh_panel()
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)

    async def draw(self, interaction):
        """Distribue les rôles."""
        if await self.guard(interaction, host=True):
            await self.cog.distribute(interaction)

    async def launch(self, interaction):
        """Lance la partie."""
        if await self.guard(interaction, host=True):
            await self.cog.start_match(interaction)

    async def finish(self, interaction):
        """Termine la partie et ouvre le débat."""
        if await self.guard(interaction, host=True):
            await self.cog.finish_match(interaction)

    async def cancel(self, interaction):
        """Annule la partie depuis le panneau."""
        if not await self.guard(interaction, host=True):
            return
        await interaction.response.defer(ephemeral=True)
        await self.cog.finish_cleanup(cancel=True)
        await interaction.followup.send(self.cog.say("cancelled"), ephemeral=True)

    async def resend(self, interaction):
        """Renvoie les MP en échec."""
        if not await self.guard(interaction, host=True):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        self.cog.dm_failures = await self.cog.send_roles(self.cog.dm_failures)
        await self.cog.refresh_panel()
        await interaction.followup.send(self.cog.say("all_roles_received" if not self.cog.dm_failures else "still_unreachable", players=", ".join(f"<@{uid}>" for uid in self.cog.dm_failures)), ephemeral=True)

    async def my_role(self, interaction):
        """Affiche le rôle privé du joueur."""
        if await self.guard(interaction, player=True):
            await self.cog.send_role_ephemeral(interaction)

    async def set_result(self, interaction, won):
        """Enregistre la victoire ou la défaite LoL."""
        if not await self.guard(interaction, host=True):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            self.cog.game.set_match_result(won)
            await self.cog.refresh_panel()
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)

    async def objective(self, interaction):
        """Ouvre la déclaration d'objectif."""
        if await self.guard(interaction, player=True):
            await interaction.response.send_message(self.cog.say("objective_prompt"), view=ObjectiveView(self.cog), ephemeral=True)

    async def start_vote(self, interaction):
        """Ouvre la phase de vote."""
        if not await self.guard(interaction, host=True):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            self.cog.game.start_vote()
            await self.cog.channel.send(self.cog.say("announce_vote"))
            await self.cog.refresh_panel()
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)

    async def vote(self, interaction):
        """Ouvre le formulaire de vote privé."""
        if not await self.guard(interaction, player=True):
            return
        if self.cog.game.phase is not Phase.VOTE:
            await self.cog.error(interaction, self.cog.say("player_only"))
            return
        await interaction.response.send_message(embed=discord.Embed(title=self.cog.say("vote_title")), view=VoteView(self.cog, interaction.user.id), ephemeral=True)

    async def nudge(self, interaction):
        """Relance dans le salon ceux qui n'ont pas terminé. Ouvert à tous les joueurs."""
        if not await self.guard(interaction, player=True):
            return
        late = late_players_text(self.cog.game, self.cog.texts)
        if not late:
            await self.cog.error(interaction, self.cog.say("late_players", players=self.cog.say("none")))
            return
        if time.time() - self.cog.last_nudge < NUDGE_COOLDOWN_SECONDS:
            await self.cog.error(interaction, self.cog.say("nudge_cooldown"))
            return
        self.cog.last_nudge = time.time()
        await interaction.response.defer(ephemeral=True)
        await self.cog.channel.send(self.cog.say("late_players", players=late))
        await interaction.followup.send(self.cog.say("nudge_done"), ephemeral=True)

    async def claim_host(self, interaction):
        """Remplace un hôte absent, avec l'accord de deux joueurs."""
        if not await self.guard(interaction, player=True):
            return
        game = self.cog.game
        await interaction.response.defer(ephemeral=True)
        try:
            host = next((p.name for p in game.players if p.user_id == game.host_id), "—")
            changed = game.claim_host(interaction.user.id)
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)
            return
        await self.cog.refresh_panel()
        if changed:
            await self.cog.channel.send(self.cog.say("announce_new_host", player=f"<@{game.host_id}>"))
        else:
            await self.cog.channel.send(self.cog.say("announce_claim", player=f"<@{interaction.user.id}>", host=host))

    async def results(self, interaction):
        """Publie le résultat final, après confirmation s'il manque des joueurs."""
        if not await self.guard(interaction, host=True):
            return
        if not self.cog.game.match_result_known():
            await self.cog.error(interaction, self.cog.say("result_missing"))
            return
        late = late_players_text(self.cog.game, self.cog.texts)
        if late:
            await interaction.response.send_message(self.cog.say("force_prompt", players=late), view=ForceResultsView(self.cog, self.cog.game), ephemeral=True)
            return
        await self.cog.publish_results(interaction)


class BaseView(discord.ui.View):
    """Vue de composant temporaire associée au cog."""

    def __init__(self, cog, timeout=None):
        super().__init__(timeout=timeout)
        self.cog = cog


class ForceResultsView(BaseView):
    """Confirmation de l'hôte pour clore le vote malgré des absents."""

    def __init__(self, cog, game):
        super().__init__(cog, timeout=300)
        self.game = game
        self.force_button.label = cog.say("force_results")

    @discord.ui.button(label="force_results", style=discord.ButtonStyle.danger)
    async def force_button(self, interaction, button):
        if self.cog.game is not self.game or not self.cog.host_check(interaction):
            await self.cog.error(interaction, self.cog.say("host_only"))
            return
        await self.cog.publish_results(interaction, force=True)


class VoteView(BaseView):
    """Sélecteurs de rôles et validation du vote."""

    def __init__(self, cog, voter_id):
        super().__init__(cog, timeout=600)
        self.voter_id = voter_id
        self.choices = dict(cog.game.votes().get(voter_id, {}))
        self.selects = {}
        for row, (target_id, name, options) in enumerate(vote_options(cog.game, voter_id, cog.config)):
            select = discord.ui.Select(placeholder=cog.say("role_select", name=name), options=[discord.SelectOption(label=label, value=role_id, default=self.choices.get(target_id) == role_id) for role_id, label in options], row=row, min_values=1, max_values=1)
            async def select_callback(interaction, target=target_id, menu=select):
                self.choices[target] = menu.values[0]
                await interaction.response.defer()
            select.callback = select_callback
            self.selects[target_id] = select
            self.add_item(select)
        self.question = cog.game.side_question(voter_id)
        button = discord.ui.Button(label=cog.say("validate_vote_side" if self.question else "validate_vote"), style=discord.ButtonStyle.primary, row=4)
        button.callback = self.validate
        self.add_item(button)

    async def validate(self, interaction):
        """Valide le vote et demande la réponse bonus si besoin."""
        expected = {p.user_id for p in self.cog.game.players if p.user_id != self.voter_id}
        missing = [self.cog.game.player(uid).name for uid in expected - self.choices.keys()]
        if missing:
            await interaction.response.send_message(self.cog.say("vote_missing", players=", ".join(missing)), ephemeral=True)
            return
        try:
            if self.question:
                await interaction.response.send_message(embed=discord.Embed(title=self.cog.say("side_vote_title")), view=SideQuestView(self.cog, self.voter_id, self.choices), ephemeral=True)
                return
            self.cog.game.submit_vote(self.voter_id, self.choices, None)
            await interaction.response.send_message(self.cog.say("vote_saved"), ephemeral=True)
            await self.cog.refresh_panel()
        except GameError as error:
            await self.cog.error(interaction, str(error))


class ObjectiveView(BaseView):
    """Boutons de déclaration de l'objectif."""

    def __init__(self, cog):
        super().__init__(cog)
        self.done.label = cog.say("declare_done")
        self.failed.label = cog.say("declare_failed")

    @discord.ui.button(label="declare_done", style=discord.ButtonStyle.success)
    async def done(self, interaction, button):
        await self.set(interaction, True)

    @discord.ui.button(label="declare_failed", style=discord.ButtonStyle.danger)
    async def failed(self, interaction, button):
        await self.set(interaction, False)

    async def set(self, interaction, value):
        """Enregistre la déclaration et actualise le panneau."""
        if not self.cog.player_check(interaction):
            await self.cog.error(interaction, self.cog.say("player_only"))
            return
        try:
            self.cog.game.declare_objective(interaction.user.id, value)
            await interaction.response.send_message(self.cog.say("sent"), ephemeral=True)
            await self.cog.refresh_panel()
        except GameError as error:
            await self.cog.error(interaction, str(error))


class DetectiveView(BaseView):
    """Action privée du Détective."""

    def __init__(self, cog):
        super().__init__(cog)
        self.accuse_button.label = cog.say("accuse")

    @discord.ui.button(label="accuse", custom_id="among:accuse")
    async def accuse_button(self, interaction, button):
        if not self.cog.player_check(interaction):
            await self.cog.error(interaction, self.cog.say("player_only"))
            return
        if not self.cog.game.can_accuse(interaction.user.id, time.time()):
            await self.cog.error(interaction, self.cog.say("accuse_wrong"))
            return
        options = [discord.SelectOption(label=p.name, value=str(p.user_id)) for p in self.cog.game.players if p.user_id != interaction.user.id]
        await interaction.response.send_message(self.cog.say("choose_suspect"), view=AccuseView(self.cog, interaction.user.id, options), ephemeral=True)


class RoleView(BaseView):
    """Actions privées du voleur."""

    def __init__(self, cog, role_id):
        super().__init__(cog)
        self.steal_button.label = cog.say("steal")

    @discord.ui.button(label="steal", custom_id="among:steal")
    async def steal_button(self, interaction, button):
        if not self.cog.player_check(interaction):
            await self.cog.error(interaction, self.cog.say("player_only"))
            return
        options = [discord.SelectOption(label=p.name, value=str(p.user_id)) for p in self.cog.game.players if p.user_id != interaction.user.id]
        await interaction.response.send_message(self.cog.say("choose_victim"), view=StealView(self.cog, options), ephemeral=True)


class AccuseView(BaseView):
    def __init__(self, cog, detective_id, options):
        super().__init__(cog, timeout=300)
        self.detective_id, self.selected = detective_id, None
        self.select = discord.ui.Select(placeholder=cog.say("choose_suspect"), options=options, min_values=1, max_values=1)
        self.select.callback = self.choose
        self.add_item(self.select)
        button = discord.ui.Button(label=cog.say("accuse_confirm"), style=discord.ButtonStyle.danger)
        button.callback = self.confirm
        self.add_item(button)

    async def choose(self, interaction):
        self.selected = int(self.select.values[0])
        await interaction.response.defer()

    async def confirm(self, interaction):
        if self.selected is None:
            await self.cog.error(interaction, self.cog.say("choose_suspect")); return
        try:
            result = self.cog.game.accuse(self.detective_id, self.selected, time.time())
            # Plusieurs MP suivent : on acquitte tout de suite, Discord n'attend que 3 secondes.
            await interaction.response.defer(ephemeral=True)
            await self.cog.save()
            if result.correct:
                role = role_dm_spec(self.cog.game, self.detective_id, self.cog.config, self.cog.texts)
                await self.cog.send_dm(self.detective_id, content=result.text, embed=to_embed(role), view=self.cog.role_view_for(self.cog.game.player(self.detective_id).role_id))
                prompt = self.cog.curse_prompt(result.curses)
                if not await self.cog.send_dm(self.detective_id, content=prompt, view=CurseView(self.cog, self.detective_id, result.curses)):
                    await interaction.followup.send(prompt, view=CurseView(self.cog, self.detective_id, result.curses), ephemeral=True)
                await self.cog.deliver(ThiefUnmasked(self.cog.game.thief_id, self.cog.say("thief_unmasked")))
            await interaction.followup.send(result.text, ephemeral=True)
            await self.cog.refresh_panel()
        except GameError as error:
            await self.cog.error(interaction, str(error))


class CurseView(BaseView):
    """Choix de la malédiction : reste valable jusqu'à la fin de la partie LoL."""

    def __init__(self, cog, detective_id, curses):
        super().__init__(cog)
        self.detective_id = detective_id
        for index, curse in enumerate(curses):
            button = discord.ui.Button(label=curse[:80], style=discord.ButtonStyle.secondary, custom_id=f"among:curse:{index}")
            async def cast(interaction, value=curse):
                try:
                    event = self.cog.game.choose_curse(self.detective_id, value, time.time())
                    for child in self.children: child.disabled = True
                    await interaction.response.edit_message(view=self)
                    await self.cog.save()
                    await self.cog.deliver(event)
                    role = role_dm_spec(self.cog.game, event.recipient_id, self.cog.config, self.cog.texts)
                    await self.cog.send_dm(event.recipient_id, embed=to_embed(role))
                    await self.cog.refresh_panel()
                except GameError as error:
                    await self.cog.error(interaction, str(error))
            button.callback = cast
            self.add_item(button)


class OrderView(BaseView):
    """Actions privées du marionnettiste."""

    def __init__(self, cog):
        super().__init__(cog)
        self.order_button.label = cog.say("order")
        self.ideas_button.label = cog.say("ideas")

    @discord.ui.button(label="order", custom_id="among:order")
    async def order_button(self, interaction, button):
        if not self.cog.player_check(interaction):
            await self.cog.error(interaction, self.cog.say("player_only"))
            return
        await interaction.response.send_modal(OrderModal(self.cog))

    @discord.ui.button(label="ideas", custom_id="among:ideas")
    async def ideas_button(self, interaction, button):
        if not self.cog.player_check(interaction):
            await self.cog.error(interaction, self.cog.say("player_only"))
            return
        try:
            suggestions = self.cog.game.suggest_puppet_orders(interaction.user.id)
            await interaction.response.send_message(self.cog.say("ideas_title"), view=IdeasView(self.cog, suggestions), ephemeral=True)
        except GameError as error:
            await self.cog.error(interaction, str(error))


class SideQuestView(BaseView):
    """Sélecteur privé de la réponse à la quête bonus."""

    def __init__(self, cog, voter_id, choices):
        super().__init__(cog, timeout=600)
        self.voter_id, self.choices = voter_id, dict(choices)
        self.question, options = side_options(cog.game, voter_id, cog.texts)
        self.guess = cog.game.side_guesses().get(voter_id)
        self.select = discord.ui.Select(placeholder=cog.say(f"side_question_{self.question}"), options=[discord.SelectOption(label=name, value=str(uid), default=uid == self.guess) for uid, name in options], min_values=1, max_values=1, row=0)
        self.select.callback = self.choose
        self.add_item(self.select)
        button = discord.ui.Button(label=cog.say("validate_side"), style=discord.ButtonStyle.primary, row=1)
        button.callback = self.validate
        self.add_item(button)

    async def choose(self, interaction):
        """Mémorise le choix de quête."""
        self.guess = int(self.select.values[0])
        await interaction.response.defer()

    async def validate(self, interaction):
        """Soumet le vote complet."""
        if self.guess is None:
            await interaction.response.send_message(self.cog.say("choose_side"), ephemeral=True)
            return
        try:
            self.cog.game.submit_vote(self.voter_id, self.choices, self.guess)
            await interaction.response.send_message(self.cog.say("vote_saved"), ephemeral=True)
            await self.cog.refresh_panel()
        except GameError as error:
            await self.cog.error(interaction, str(error))


class OrderModal(discord.ui.Modal):
    """Formulaire de commande de marionnette."""

    def __init__(self, cog):
        super().__init__(title=cog.say("order_modal"))
        self.cog = cog
        self.order = discord.ui.TextInput(label=cog.say("order_label"), style=discord.TextStyle.paragraph, max_length=200)
        self.add_item(self.order)

    async def on_submit(self, interaction):
        """Traite un ordre soumis."""
        await deliver_puppet_order(self.cog, interaction, str(self.order))


async def deliver_puppet_order(cog, interaction, text):
    """Envoie un ordre et accuse réception avant le MP."""
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        event = cog.game.puppet_order(interaction.user.id, text, time.time())
    except GameError as error:
        await interaction.followup.send(str(error), ephemeral=True)
        return
    await cog.save()
    delivered = await cog.deliver(event)
    await interaction.followup.send(cog.say("sent" if delivered else "puppet_dm_failed"), ephemeral=True)


class IdeasView(BaseView):
    """Boutons proposant des ordres au marionnettiste."""

    def __init__(self, cog, ideas):
        super().__init__(cog)
        for idea in ideas:
            button = discord.ui.Button(label=idea[:80], style=discord.ButtonStyle.secondary)
            async def send_order(interaction, text=idea):
                await deliver_puppet_order(self.cog, interaction, text)
            button.callback = send_order
            self.add_item(button)


class StealView(BaseView):
    """Sélection et confirmation du vol de rôle."""

    def __init__(self, cog, options):
        super().__init__(cog, timeout=300)
        self.selected = None
        self.select = discord.ui.Select(placeholder=cog.say("choose_victim"), options=options, min_values=1, max_values=1)
        self.select.callback = self.choose
        self.add_item(self.select)
        button = discord.ui.Button(label=cog.say("steal_confirm"), style=discord.ButtonStyle.danger)
        button.callback = self.steal
        self.add_item(button)

    async def choose(self, interaction):
        """Mémorise la victime choisie."""
        self.selected = self.select.values[0]
        await interaction.response.defer()

    async def steal(self, interaction):
        """Effectue le vol et notifie les deux joueurs."""
        if self.selected is None:
            await self.cog.error(interaction, self.cog.say("choose_victim"))
            return
        await interaction.response.defer(ephemeral=True)
        try:
            event = self.cog.game.steal_role(interaction.user.id, int(self.selected), time.time())
            await self.cog.save()
            player_id = interaction.user.id
            new_role = self.cog.game.player(player_id).role_id
            role = role_dm_spec(self.cog.game, player_id, self.cog.config, self.cog.texts)
            await self.cog.send_dm(player_id, embed=to_embed(role), view=self.cog.role_view_for(new_role))
            await self.cog.deliver(event)
            await self.cog.send_dm(event.recipient_id, embed=to_embed(role_dm_spec(self.cog.game, event.recipient_id, self.cog.config, self.cog.texts)), view=DetectiveView(self.cog))
            await self.cog.refresh_panel()
            await interaction.followup.send(self.cog.say("sent"), ephemeral=True)
        except GameError as error:
            await interaction.followup.send(str(error), ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    """Enregistre le cog."""
    await bot.add_cog(GameCog(bot))
