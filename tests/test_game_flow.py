"""Parcours de partie dans le cog, avec un Discord factice et une vraie base SQLite."""
import asyncio
import time
from types import SimpleNamespace

import discord
import pytest
from discord.ext import commands

from game.cog import CurseView, GameCog, AccuseView
from game.engine import DroidOrder, Game, Phase
from game.storage import Storage


class Message:
    def __init__(self, message_id): self.id, self.edits = message_id, []
    async def edit(self, **kwargs): self.edits.append(kwargs)


class Channel:
    id = 77
    def __init__(self): self.sent, self.panel = [], Message(42)
    async def send(self, content=None, **kwargs): self.sent.append(content or kwargs["embed"].title)
    def get_partial_message(self, message_id): return self.panel if message_id == 42 else Message(message_id)


class User:
    def __init__(self): self.closed, self.received = False, []
    async def send(self, content=None, embed=None, view=None):
        if self.closed:
            raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "MP fermés")
        self.received.append(SimpleNamespace(content=content, embed=embed, view=view))


class Interaction:
    """Réponse unique puis followups, comme Discord."""
    guild_id = 5

    def __init__(self, user_id, channel=None):
        self.user = SimpleNamespace(id=user_id, display_name=f"J{user_id}")
        self.channel, self.replies, self.done = channel, [], False
        self.response = SimpleNamespace(is_done=lambda: self.done, defer=self._defer, send_message=self._send, edit_message=self._defer)
        self.followup = SimpleNamespace(send=self._followup)

    async def _defer(self, **kwargs):
        assert not self.done, "interaction déjà acquittée"
        self.done = True

    async def _send(self, content=None, **kwargs):
        await self._defer()
        self.replies.append(SimpleNamespace(content=content, **kwargs))

    async def _followup(self, content=None, **kwargs):
        assert self.done
        self.replies.append(SimpleNamespace(content=content, **kwargs))

    async def original_response(self): return SimpleNamespace(id=42)


async def make_cog(storage, channel, users):
    bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
    bot.settings = SimpleNamespace(spectator_channel_id=None)
    bot.storage = storage
    bot.get_partial_messageable = lambda channel_id: channel
    bot.get_user = users.get
    return GameCog(bot)


@pytest.fixture
async def env(tmp_path):
    storage = await Storage.open(str(tmp_path / "db.sqlite"))
    channel, users = Channel(), {uid: User() for uid in range(1, 6)}
    cog = await make_cog(storage, channel, users)
    yield SimpleNamespace(cog=cog, storage=storage, channel=channel, users=users)
    cog.timer_loop.cancel()
    await storage.close()


async def lobby(env):
    await env.cog.partie.callback(env.cog, Interaction(1, env.channel))
    for uid in range(2, 6):
        await env.cog.panel_view.join(Interaction(uid))


async def in_game(env, **roles):
    """Partie lancée, rôles imposés, minuteur piloté à la main."""
    await lobby(env)
    game = env.cog.game
    await env.cog.panel_view.draw(Interaction(1))
    game._puppeteer_id = game._puppet_id = None
    for p in game.players:
        p.role_id = p.initial_role_id = roles.get(f"j{p.user_id}", "serpentin")
        p.target_id = None
    await env.cog.panel_view.launch(Interaction(1))
    env.cog.timer_loop.cancel()
    await asyncio.sleep(0)
    await env.cog.timer_loop.coro(env.cog)  # événements de la minute zéro
    env.channel.sent.clear()
    for user in env.users.values():
        user.received.clear()
    return game


async def in_vote(env, voters=(), **roles):
    game = await in_game(env, **roles)
    game.start_debate()
    await env.cog.panel_view.start_vote(Interaction(1))
    for uid in voters:
        game.submit_vote(uid, {o: "serpentin" for o in range(1, 6) if o != uid}, 0)
        game.declare_objective(uid, True)
    env.channel.sent.clear()
    return game


async def restart(env):
    """Nouveau processus : seuls la base et Discord survivent."""
    env.cog.timer_loop.cancel()
    env.cog = await make_cog(env.storage, env.channel, env.users)
    await env.cog.cog_load()
    env.cog.timer_loop.cancel()
    return env.cog.game


# ── Fin de partie ──────────────────────────────────────────────────────────

async def test_nudge_pings_late_players_in_the_channel_with_cooldown(env):
    await in_vote(env, voters=(1, 2, 3, 4))
    env.cog.game._votes.pop(4)
    await env.cog.panel_view.nudge(Interaction(2))  # un joueur, pas seulement l'hôte
    assert len(env.channel.sent) == 1
    text = env.channel.sent[0]
    assert "<@4> (vote)" in text and "<@5> (vote + objectif)" in text and "<@1>" not in text
    again = Interaction(3)
    await env.cog.panel_view.nudge(again)
    assert len(env.channel.sent) == 1 and again.replies


async def test_host_can_publish_and_save_points_despite_an_absent_player(env):
    game = await in_vote(env, voters=(1, 2, 3, 4))
    early = Interaction(1)
    await env.cog.panel_view.results(early)
    assert "résultat LoL" in early.replies[0].content and game.phase is Phase.VOTE
    game.set_match_result(True)
    ask = Interaction(1)
    await env.cog.panel_view.results(ask)
    assert game.phase is Phase.VOTE and "<@5>" in ask.replies[0].content
    view = ask.replies[0].view
    await view.force_button.callback(Interaction(3))
    assert game.phase is Phase.VOTE
    await view.force_button.callback(Interaction(1))
    assert game.phase is Phase.RESULTS
    assert (await env.storage.profile(1)).games == 1
    absent = next(p for p in game.compute_results().players if p.user_id == 5)
    assert [line.reason_key for line in absent.lines][0] == "objective_undeclared" and not absent.objective_done
    assert await env.storage.load_active_game() is None


async def test_two_players_can_replace_an_absent_host(env):
    game = await in_vote(env)
    await env.cog.panel_view.claim_host(Interaction(3))
    await env.cog.panel_view.claim_host(Interaction(3))
    assert game.host_id == 1
    await env.cog.panel_view.set_result(Interaction(1), True)  # l'hôte est là : la demande tombe
    await env.cog.panel_view.claim_host(Interaction(4))
    assert game.host_id == 1
    await env.cog.panel_view.claim_host(Interaction(2))
    assert game.host_id == 4
    outsider = Interaction(99)
    await env.cog.panel_view.claim_host(outsider)
    assert game.host_id == 4 and outsider.replies


# ── Redémarrage ────────────────────────────────────────────────────────────

async def test_restart_keeps_votes_and_panel_buttons(env):
    before = await in_vote(env, voters=(1, 2))
    await env.cog.refresh_panel()
    after = await restart(env)
    assert after is not before and after.phase is Phase.VOTE
    assert after.votes() == before.votes() and after.missing_voters() == [3, 4, 5]
    assert after.players == before.players and env.cog.started_at is not None
    views = env.cog.bot._connection._view_store._views
    assert any(custom_id == "among:panel:vote" for _, custom_id in views[42])
    assert {"among:steal", "among:accuse", "among:order", "among:ideas"} <= {custom_id for _, custom_id in views[None]}
    assert any("redémarré" in text for text in env.channel.sent)


async def test_restart_mid_game_keeps_timers_and_only_sends_the_latest_missed_event(env):
    game = await in_game(env, j1="droide")
    times = list(game._droid_times)
    game.started_at -= times[2] + 1  # trois ordres sont tombés pendant la coupure
    await env.cog.save()
    after = await restart(env)
    assert after.phase is Phase.IN_GAME and after._droid_times == times
    await env.cog.timer_loop.coro(env.cog)
    assert len(env.users[1].received) == 1
    await env.cog.timer_loop.coro(env.cog)
    assert len(env.users[1].received) == 1


async def test_failed_statistics_can_be_retried_after_restart(env, monkeypatch):
    game = await in_vote(env, voters=(1, 2, 3, 4, 5))
    game.set_match_result(True)
    await env.cog.refresh_panel()
    async def broken(*args): raise RuntimeError("disque plein")
    with monkeypatch.context() as patch:
        patch.setattr(env.storage, "record_game", broken)
        await env.cog.panel_view.results(Interaction(1))
    assert game.phase is Phase.RESULTS and await env.storage.profile(1) is None
    assert (await restart(env)).phase is Phase.VOTE
    await env.cog.panel_view.results(Interaction(1))
    assert (await env.storage.profile(1)).games == 1


async def test_cancelled_game_is_not_restored_and_new_game_starts_clean(env):
    await in_game(env)
    env.cog.dm_failures = [3]
    await env.cog.panel_view.cancel(Interaction(1))
    assert await env.storage.load_active_game() is None
    await env.cog.partie.callback(env.cog, Interaction(2, env.channel))
    assert env.cog.started_at is None and env.cog.dm_failures == []
    assert (await restart(env)).host_id == 2


async def test_unreadable_save_does_not_prevent_startup(env):
    await env.storage.save_active_game({"game": {"version": 999}, "channel_id": 77})
    assert await restart(env) is None


# ── Malédiction ────────────────────────────────────────────────────────────

async def accuse(env):
    game = await in_game(env, j1="voleur", j2="droide")
    now = time.time()
    game.steal_role(1, 2, now)
    view = AccuseView(env.cog, 2, [discord.SelectOption(label="J1", value="1")])
    view.selected = 1
    interaction = Interaction(2)
    await view.confirm(interaction)
    return game, interaction


async def test_unmasked_thief_is_told_immediately_and_curse_never_expires(env):
    game, _ = await accuse(env)
    assert any("démasqué" in m.embed.description for m in env.users[1].received if m.embed)
    offer = next(m.view for m in env.users[2].received if isinstance(m.view, CurseView))
    assert offer.timeout is None and game.pending_curses(2)


async def test_curse_can_be_chosen_from_my_role_after_restart(env):
    await accuse(env)
    game = await restart(env)
    views = env.cog.bot._connection._view_store._views
    assert any(custom_id == "among:curse:0" for _, custom_id in views[None])
    mine = Interaction(2)
    await env.cog.panel_view.my_role(mine)
    view = next(r.view for r in mine.replies if isinstance(getattr(r, "view", None), CurseView))
    env.users[1].received.clear()
    await view.children[0].callback(Interaction(2))
    assert not game.pending_curses(2) and "Malédiction" in env.users[1].received[0].embed.title


# ── Messages privés en échec ───────────────────────────────────────────────

async def test_failed_event_dm_stays_secret_and_is_retried_in_order(env):
    game = await in_game(env, j1="droide")
    env.users[1].closed = True
    game.started_at -= game._droid_times[1] + 1
    await env.cog.timer_loop.coro(env.cog)
    orders = [event.text for event in game.pending]
    assert len(orders) == 2 and env.channel.sent == []
    env.users[1].closed = False
    await env.cog.timer_loop.coro(env.cog)
    assert env.users[1].received == []  # essais espacés
    env.cog.dm_retry_at[1] = 0
    await env.cog.timer_loop.coro(env.cog)
    assert [m.embed.description for m in env.users[1].received] == orders and game.pending == []


async def test_pending_events_survive_restart_and_show_in_my_role(env):
    game = await in_game(env, j1="droide")
    env.users[1].closed = True
    game.pending.append(DroidOrder(1, "Va au drake", "Va au drake"))
    await env.cog.save()
    game = await restart(env)
    other = Interaction(3)
    await env.cog.panel_view.my_role(other)
    assert all(e.description != "Va au drake" for e in other.replies[0].embeds)
    mine = Interaction(1)
    await env.cog.panel_view.my_role(mine)
    assert mine.replies[0].embeds[-1].description == "Va au drake" and game.pending == []


async def test_reception_time_of_orders_is_saved(env):
    game = env.cog.game = Game(env.cog.config, 1)
    for uid in range(1, 6):
        game.join(uid, f"J{uid}")
    game.phase, game.started_at = Phase.IN_GAME, time.time() - 600
    env.cog.channel, env.cog.panel_message = env.channel, env.channel.panel
    game._timeline.append((300.0, "droide", {"player": "J1", "order": "Danse"}))
    game.pending.append(DroidOrder(1, "Danse", "Danse"))
    await env.cog.flush_pending()
    saved = (await env.storage.load_active_game())["game"]["timeline"]
    assert saved[0][2]["received"] == pytest.approx(600, abs=5)
