"""Discord orchestration for Among Legends."""
from __future__ import annotations

import datetime as dt
import logging
import random
import time
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks

from game.engine import Game, GameError, Phase, load_config
from game.texts import Texts, lobby_text, recap_text, role_dm_text, role_dm_spec, side_options, side_quest_dm_text, side_quest_dm_spec, status_text, vote_options, EmbedSpec, panel_spec, event_spec, recap_spec

ROOT = Path(__file__).resolve().parents[1]
LOGGER = logging.getLogger(__name__)

EMBED_COLORS = {"lobby": 0x3498DB, "roles": 0x9B59B6, "in_game": 0xE67E22, "debate": 0xF1C40F, "vote": 0xE74C3C, "results": 0x2ECC71, "cancelled": 0x95A5A6, "side_quest": 0x1ABC9C, "droid": 0x5865F2, "double_face": 0x9B59B6, "thief": 0xE67E22, "puppet": 0x1ABC9C}


def to_embed(spec: EmbedSpec) -> discord.Embed:
    embed = discord.Embed(title=spec.title, description=spec.description, color=EMBED_COLORS[spec.color])
    for name, value, inline in spec.fields[:25]:
        embed.add_field(name=name[:256], value=value[:1024] or "—", inline=inline)
    if spec.footer:
        embed.set_footer(text=spec.footer[:2048])
    return embed


class GameCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.config = load_config(ROOT / "config" / "roles.yaml")
        self.texts = Texts.load(ROOT / "config" / "mj.yaml")
        self.game: Game | None = None
        self.channel = None
        self.lobby_message = None
        self.status_message = None
        self.started_at: dt.datetime | None = None
        self.active_views = []
        self.lobby_view = None
        self.debate_view = None

    def say(self, key, **fmt):
        return self.texts.get(key, **fmt)

    async def error(self, interaction, message):
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    def host_check(self, interaction):
        return self.game is not None and interaction.user.id == self.game.host_id

    def player_check(self, interaction):
        return self.game is not None and any(player.user_id == interaction.user.id for player in self.game.players)

    async def send_dm(self, user_id, content, view=None) -> bool:
        user = self.bot.get_user(user_id)
        try:
            if user is None:
                user = await self.bot.fetch_user(user_id)
            await user.send(content, view=view)
            return True
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            return False

    def role_view_for(self, role_id):
        if role_id == "voleur":
            return RoleView(self, role_id)
        return None

    async def update_lobby(self):
        if self.lobby_message and self.game:
            await self.lobby_message.edit(content=lobby_text(self.game, self.texts), view=self.lobby_view)

    async def update_status(self):
        if self.status_message and self.game:
            self.debate_view.set_voting(self.game.phase is Phase.VOTE)
            await self.status_message.edit(content=status_text(self.game, self.texts), view=self.debate_view)

    @app_commands.command(name="partie", description="Ouvre un lobby Among Legends")
    @app_commands.guild_only()
    async def partie(self, interaction: discord.Interaction):
        if self.game:
            await interaction.response.send_message(self.say("already_running"), ephemeral=True)
            return
        self.game = Game(self.config, interaction.user.id)
        self.game.join(interaction.user.id, interaction.user.display_name)
        self.channel = interaction.channel
        self.lobby_view = LobbyView(self)
        await interaction.response.send_message(lobby_text(self.game, self.texts), view=self.lobby_view)
        self.lobby_message = await interaction.original_response()

    @app_commands.command(name="role", description="Rappelle ton rôle secret")
    @app_commands.guild_only()
    async def role(self, interaction: discord.Interaction):
        if not self.game or not self.player_check(interaction):
            await self.error(interaction, self.say("player_only"))
            return
        try:
            content = role_dm_text(self.game, interaction.user.id, self.config, self.texts)
            player = self.game.player(interaction.user.id)
            if player.role_id == "double_face" and self.game.phase is Phase.IN_GAME:
                content += "\n" + self.say("alignment", alignment=self.game.current_allegiance(interaction.user.id, time.monotonic()))
            await interaction.response.send_message(content, ephemeral=True)
        except GameError as error:
            await self.error(interaction, str(error))

    @app_commands.command(name="statut", description="État de la partie")
    @app_commands.guild_only()
    async def statut(self, interaction: discord.Interaction):
        if not self.game:
            await self.error(interaction, self.say("player_only"))
            return
        await interaction.response.send_message(status_text(self.game, self.texts), ephemeral=True)

    @app_commands.command(name="annuler", description="Annule la partie (hôte)")
    @app_commands.guild_only()
    async def annuler(self, interaction: discord.Interaction):
        if not self.game or not self.host_check(interaction):
            await self.error(interaction, self.say("host_only"))
            return
        await interaction.response.send_message(self.say("cancelled"))
        await self.finish_cleanup(cancel=True)

    async def finish_cleanup(self, cancel=False):
        if cancel and self.game and self.game.phase not in (Phase.RESULTS, Phase.CANCELLED):
            self.game.cancel()
        if self.timer_loop.is_running():
            self.timer_loop.cancel()
        for view in self.active_views:
            for item in view.children:
                item.disabled = True
            try:
                if getattr(view, "message", None):
                    await view.message.edit(view=view)
            except (discord.HTTPException, AttributeError):
                pass
        self.active_views.clear()
        self.game = None

    async def send_roles(self, only_user_ids=None) -> list[int]:
        failures = []
        allowed = set(only_user_ids) if only_user_ids is not None else None
        for player in self.game.players:
            if allowed is not None and player.user_id not in allowed:
                continue
            content = role_dm_text(self.game, player.user_id, self.config, self.texts)
            if not await self.send_dm(player.user_id, content, self.role_view_for(player.role_id)):
                failures.append(player.user_id)
            side_text = side_quest_dm_text(self.game, player.user_id, self.texts)
            if side_text is not None and not await self.send_dm(player.user_id, side_text, OrderView(self) if self.game.side_quest_role(player.user_id) == "puppeteer" else None):
                failures.append(player.user_id)
        return failures

    async def distribute(self, interaction):
        # Discord exige une réponse en moins de 3 s : on accuse réception AVANT d'envoyer les MP.
        await interaction.response.defer(ephemeral=True, thinking=True)
        self.game.assign_roles(random.Random())
        failures = await self.send_roles()
        await interaction.followup.send(self.say("assigned"), ephemeral=True)
        if failures:
            mentions = ", ".join(f"<@{user_id}>" for user_id in failures)
            await self.channel.send(self.say("mp_notice") + " " + mentions, view=ResendView(self, failures))
        await self.channel.send(self.say("draft"), view=LaunchView(self))

    async def start_match(self, interaction):
        self.started_at = dt.datetime.now(dt.timezone.utc)
        self.game.start_match(time.monotonic())
        await interaction.response.send_message(self.say("match_started"))
        self.timer_loop.start()
        await self.channel.send(self.say("finish"), view=FinishView(self))

    @tasks.loop(seconds=5)
    async def timer_loop(self):
        if not self.game:
            return
        try:
            events = self.game.due_events(time.monotonic())
        except Exception:
            LOGGER.exception("Timer event generation failed")
            return
        for event in events:
            try:
                delivered = await self.send_dm(event.recipient_id, event.text)
                if not delivered:
                    await self.channel.send(self.say("dm_failed", player=f"<@{event.recipient_id}>"))
            except Exception:
                LOGGER.exception("Timer event delivery failed")

    async def finish_match(self, interaction):
        self.timer_loop.cancel()
        self.game.start_debate()
        await interaction.response.send_message(self.say("debate"))
        self.debate_view = DebateView(self)
        self.status_message = await self.channel.send(status_text(self.game, self.texts), view=self.debate_view)

    async def publish_results(self, interaction):
        try:
            self.game.show_results()
        except GameError as error:
            await self.error(interaction, self.say("missing", error=error))
            return
        await interaction.response.defer(ephemeral=True)
        results = self.game.compute_results()
        saved = True
        try:
            await self.bot.storage.record_game(self.game, results, interaction.guild_id, self.started_at, dt.datetime.now(dt.timezone.utc))
        except Exception:
            saved = False
            LOGGER.exception("Could not save game statistics")
        body = recap_text(self.game, results, self.config, self.texts)
        await interaction.followup.send(self.say("results"), ephemeral=True)
        for offset in range(0, len(body), 2000):
            await self.channel.send(body[offset:offset + 2000])
        if not saved:
            await interaction.followup.send(self.say("stats_failed"), ephemeral=True)
        await self.finish_cleanup()


class BaseView(discord.ui.View):
    def __init__(self, cog, timeout=None, track=False):
        super().__init__(timeout=timeout)
        self.cog = cog
        if track:
            cog.active_views.append(self)

    async def respond_error(self, interaction, text):
        await self.cog.error(interaction, text)


class LobbyView(BaseView):
    def __init__(self, cog):
        super().__init__(cog, track=True)
        for item, key in ((self.join, "join"), (self.leave, "leave"), (self.draw, "draw"), (self.cancel, "cancel")):
            item.label = cog.say(key)

    @discord.ui.button(label="join", style=discord.ButtonStyle.success)
    async def join(self, interaction, button):
        try:
            self.cog.game.join(interaction.user.id, interaction.user.display_name)
            await interaction.response.defer()
            await self.cog.update_lobby()
        except GameError as error:
            await self.respond_error(interaction, str(error))

    @discord.ui.button(label="leave", style=discord.ButtonStyle.secondary)
    async def leave(self, interaction, button):
        try:
            self.cog.game.leave(interaction.user.id)
            await interaction.response.defer()
            await self.cog.update_lobby()
        except GameError as error:
            await self.respond_error(interaction, str(error))

    @discord.ui.button(label="draw", style=discord.ButtonStyle.primary)
    async def draw(self, interaction, button):
        if not self.cog.host_check(interaction):
            await self.respond_error(interaction, self.cog.say("host_only"))
            return
        if len(self.cog.game.players) != self.cog.config.rules.player_count:
            await self.respond_error(interaction, self.cog.say("lobby_not_full"))
            return
        await self.cog.distribute(interaction)

    @discord.ui.button(label="cancel", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction, button):
        if not self.cog.host_check(interaction):
            await self.respond_error(interaction, self.cog.say("host_only"))
            return
        await interaction.response.send_message(self.cog.say("cancelled"))
        await self.cog.finish_cleanup(True)


class LaunchView(BaseView):
    def __init__(self, cog):
        super().__init__(cog)
        self.launch.label = cog.say("launch")

    @discord.ui.button(label="launch", style=discord.ButtonStyle.primary)
    async def launch(self, interaction, button):
        if not self.cog.host_check(interaction):
            await self.respond_error(interaction, self.cog.say("host_only"))
            return
        await self.cog.start_match(interaction)


class FinishView(BaseView):
    def __init__(self, cog):
        super().__init__(cog)
        self.finish.label = cog.say("finish")

    @discord.ui.button(label="finish", style=discord.ButtonStyle.primary)
    async def finish(self, interaction, button):
        if not self.cog.host_check(interaction):
            await self.respond_error(interaction, self.cog.say("host_only"))
            return
        await self.cog.finish_match(interaction)


class DebateView(BaseView):
    def __init__(self, cog):
        super().__init__(cog, track=True)
        for item, key in ((self.win, "win"), (self.loss, "loss"), (self.objective, "objective"), (self.start_vote, "start_vote"), (self.vote_button, "vote"), (self.nudge, "nudge"), (self.results, "results")):
            item.label = cog.say(key)
        self.set_voting(cog.game.phase is Phase.VOTE)

    def set_voting(self, voting):
        self.vote_button.disabled = not voting
        self.start_vote.disabled = voting

    @discord.ui.button(label="win", style=discord.ButtonStyle.success)
    async def win(self, interaction, button):
        await self.result(interaction, True)

    @discord.ui.button(label="loss", style=discord.ButtonStyle.danger)
    async def loss(self, interaction, button):
        await self.result(interaction, False)

    async def result(self, interaction, value):
        if not self.cog.host_check(interaction):
            await self.respond_error(interaction, self.cog.say("host_only"))
            return
        try:
            self.cog.game.set_match_result(value)
            await interaction.response.defer()
            await self.cog.update_status()
        except GameError as error:
            await self.respond_error(interaction, str(error))

    @discord.ui.button(label="objective")
    async def objective(self, interaction, button):
        if not self.cog.player_check(interaction):
            await self.respond_error(interaction, self.cog.say("player_only"))
            return
        await interaction.response.send_message(self.cog.say("objective_prompt"), view=ObjectiveView(self.cog), ephemeral=True)

    @discord.ui.button(label="start_vote", style=discord.ButtonStyle.primary)
    async def start_vote(self, interaction, button):
        if not self.cog.host_check(interaction):
            await self.respond_error(interaction, self.cog.say("host_only"))
            return
        try:
            self.cog.game.start_vote()
            await interaction.response.send_message(self.cog.say("vote_started"))
            await self.cog.update_status()
        except GameError as error:
            await self.respond_error(interaction, str(error))

    @discord.ui.button(label="vote")
    async def vote_button(self, interaction, button):
        if not self.cog.player_check(interaction) or self.cog.game.phase is not Phase.VOTE:
            await self.respond_error(interaction, self.cog.say("player_only"))
            return
        await interaction.response.send_message(view=VoteView(self.cog, interaction.user.id), ephemeral=True)

    @discord.ui.button(label="nudge")
    async def nudge(self, interaction, button):
        if not self.cog.host_check(interaction):
            await self.respond_error(interaction, self.cog.say("host_only"))
            return
        missing = set(self.cog.game.missing_voters() + self.cog.game.missing_declarations())
        names = ", ".join(f"<@{user_id}>" for user_id in missing) or self.cog.say("none")
        await interaction.response.send_message(self.cog.say("late_players", players=names))

    @discord.ui.button(label="results", style=discord.ButtonStyle.success)
    async def results(self, interaction, button):
        if not self.cog.host_check(interaction):
            await self.respond_error(interaction, self.cog.say("host_only"))
            return
        await self.cog.publish_results(interaction)


class VoteView(BaseView):
    def __init__(self, cog, voter_id):
        super().__init__(cog, timeout=600)
        self.voter_id = voter_id
        self.choices = dict(cog.game.votes().get(voter_id, {}))
        self.selects = {}
        for row, (target_id, name, options) in enumerate(vote_options(cog.game, voter_id, cog.config)):
            select = discord.ui.Select(
                placeholder=cog.say("role_select", name=name),
                options=[discord.SelectOption(label=label, value=role_id, default=self.choices.get(target_id) == role_id) for role_id, label in options],
                row=row,
                min_values=1,
                max_values=1,
            )
            async def select_callback(interaction, target=target_id, menu=select):
                self.choices[target] = menu.values[0]
                await interaction.response.defer()
            select.callback = select_callback
            self.selects[target_id] = select
            self.add_item(select)
        # Posée même si la quête n'a pas lieu (secret) ; seul le marionnettiste n'a pas de question.
        self.question = cog.game.side_question(voter_id)
        button = discord.ui.Button(label=cog.say("validate_vote_side" if self.question else "validate_vote"), style=discord.ButtonStyle.primary, row=4)
        button.callback = self.validate
        self.add_item(button)

    async def validate(self, interaction):
        expected = {player.user_id for player in self.cog.game.players if player.user_id != self.voter_id}
        missing = [self.cog.game.player(user_id).name for user_id in expected - self.choices.keys()]
        if missing:
            await interaction.response.send_message(self.cog.say("vote_missing", players=", ".join(missing)), ephemeral=True)
            return
        try:
            if self.question:
                await interaction.response.send_message(view=SideQuestView(self.cog, self.voter_id, self.choices), ephemeral=True)
            else:
                self.cog.game.submit_vote(self.voter_id, self.choices, None)
                await interaction.response.send_message(self.cog.say("vote_saved"), ephemeral=True)
                await self.cog.update_status()
        except GameError as error:
            await self.cog.error(interaction, str(error))


class ObjectiveView(BaseView):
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
        try:
            self.cog.game.declare_objective(interaction.user.id, value)
            await interaction.response.send_message(self.cog.say("sent"), ephemeral=True)
            await self.cog.update_status()
        except GameError as error:
            await self.respond_error(interaction, str(error))


class RoleView(BaseView):
    def __init__(self, cog, role_id):
        super().__init__(cog)
        if role_id == "voleur":
            self.steal_button.label = cog.say("steal")
            self.remove_item(self.order_button)
            self.remove_item(self.ideas_button)

    @discord.ui.button(label="order")
    async def order_button(self, interaction, button):
        await interaction.response.send_modal(OrderModal(self.cog))

    @discord.ui.button(label="ideas")
    async def ideas_button(self, interaction, button):
        try:
            suggestions = self.cog.game.suggest_puppet_orders(interaction.user.id)
            await interaction.response.send_message(self.cog.say("ideas_title"), view=IdeasView(self.cog, suggestions), ephemeral=True)
        except GameError as error:
            await self.respond_error(interaction, str(error))

    @discord.ui.button(label="steal")
    async def steal_button(self, interaction, button):
        if not self.cog.player_check(interaction):
            await self.respond_error(interaction, self.cog.say("player_only"))
            return
        options = [discord.SelectOption(label=player.name, value=str(player.user_id)) for player in self.cog.game.players if player.user_id != interaction.user.id]
        await interaction.response.send_message(self.cog.say("choose_victim"), view=StealView(self.cog, options), ephemeral=True)


class OrderView(BaseView):
    def __init__(self, cog):
        super().__init__(cog)
        self.order_button.label = cog.say("order")
        self.ideas_button.label = cog.say("ideas")

    @discord.ui.button(label="order")
    async def order_button(self, interaction, button):
        await interaction.response.send_modal(OrderModal(self.cog))

    @discord.ui.button(label="ideas")
    async def ideas_button(self, interaction, button):
        try:
            suggestions = self.cog.game.suggest_puppet_orders(interaction.user.id)
            await interaction.response.send_message(self.cog.say("ideas_title"), view=IdeasView(self.cog, suggestions), ephemeral=True)
        except GameError as error:
            await self.respond_error(interaction, str(error))


class SideQuestView(BaseView):
    def __init__(self, cog, voter_id, choices):
        super().__init__(cog, timeout=600)
        self.voter_id, self.choices = voter_id, dict(choices)
        self.question, options = side_options(cog.game, voter_id, cog.texts)
        previous = cog.game.side_guesses().get(voter_id)
        self.guess = previous
        self.select = discord.ui.Select(placeholder=cog.say(self.question), options=[discord.SelectOption(label=name, value=str(uid), default=uid == previous) for uid, name in options], min_values=1, max_values=1, row=0)
        self.select.callback = self.choose
        self.add_item(self.select)
        button = discord.ui.Button(label=cog.say("validate_side"), style=discord.ButtonStyle.primary, row=1)
        button.callback = self.validate
        self.add_item(button)

    async def choose(self, interaction):
        self.guess = int(self.select.values[0])
        await interaction.response.defer()

    async def validate(self, interaction):
        if self.guess is None:
            await interaction.response.send_message(self.cog.say("choose_side"), ephemeral=True)
            return
        try:
            self.cog.game.submit_vote(self.voter_id, self.choices, self.guess)
            await interaction.response.send_message(self.cog.say("vote_saved"), ephemeral=True)
            await self.cog.update_status()
        except GameError as error:
            await self.cog.error(interaction, str(error))

class OrderModal(discord.ui.Modal):
    def __init__(self, cog):
        super().__init__(title=cog.say("order_modal"))
        self.cog = cog
        self.order = discord.ui.TextInput(label=cog.say("order_label"), style=discord.TextStyle.paragraph, max_length=200)
        self.add_item(self.order)

    async def on_submit(self, interaction):
        await deliver_puppet_order(self.cog, interaction, str(self.order))


async def deliver_puppet_order(cog, interaction, text):
    """Envoie un ordre du marionnettiste. Accuse réception d'abord (limite de 3 s de Discord)."""
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        event = cog.game.puppet_order(interaction.user.id, text, time.monotonic())
    except GameError as error:
        await interaction.followup.send(str(error), ephemeral=True)
        return
    delivered = await cog.send_dm(event.recipient_id, event.text)
    await interaction.followup.send(cog.say("sent" if delivered else "puppet_dm_failed"), ephemeral=True)


class IdeasView(BaseView):
    def __init__(self, cog, ideas):
        super().__init__(cog)
        for idea in ideas:
            button = discord.ui.Button(label=idea[:80], style=discord.ButtonStyle.secondary)
            async def send_order(interaction, text=idea):
                await deliver_puppet_order(self.cog, interaction, text)
            button.callback = send_order
            self.add_item(button)


class StealView(BaseView):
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
        self.selected = self.select.values[0]
        await interaction.response.defer()

    async def steal(self, interaction):
        if self.selected is None:
            await self.cog.error(interaction, self.cog.say("choose_victim"))
            return
        try:
            event = self.cog.game.steal_role(interaction.user.id, int(self.selected), time.monotonic())
            for item in self.children:
                item.disabled = True
            await interaction.response.edit_message(view=self)
            new_role = self.cog.game.player(interaction.user.id).role_id
            await self.cog.send_dm(interaction.user.id, role_dm_text(self.cog.game, interaction.user.id, self.cog.config, self.cog.texts), self.cog.role_view_for(new_role))
            await self.cog.send_dm(event.recipient_id, event.text)
        except GameError as error:
            await self.cog.error(interaction, str(error))


class ResendView(BaseView):
    def __init__(self, cog, failed_ids):
        super().__init__(cog)
        self.failed_ids = failed_ids
        self.resend_button.label = cog.say("resend")

    @discord.ui.button(label="resend")
    async def resend_button(self, interaction, button):
        if not self.cog.host_check(interaction):
            await self.respond_error(interaction, self.cog.say("host_only"))
            return
        await interaction.response.defer()  # limite de 3 s : on accuse réception avant les MP
        self.failed_ids = await self.cog.send_roles(self.failed_ids)
        message = self.cog.say("still_unreachable", players=", ".join(f"<@{user_id}>" for user_id in self.failed_ids)) if self.failed_ids else self.cog.say("all_roles_received")
        await interaction.edit_original_response(content=message, view=self)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(GameCog(bot))
