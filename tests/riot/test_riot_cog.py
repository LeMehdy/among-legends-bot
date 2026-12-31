import datetime as dt
import json
from types import SimpleNamespace

import pytest

from core.settings import SettingsError, load_settings
from game.cog import GameCog
from game.engine import Phase, dump_game, load_game
from game.storage import Storage
from riot.client import RiotKeyError, RiotNotFound
from riot.cog import RiotCog
from riot.store import RiotId, TagStore, TagTaken, parse_riot_id
from tests.riot.test_checks import START, make_data, make_game

LAUNCH = dt.datetime.fromtimestamp(START / 1000, dt.timezone.utc)
FINISH = LAUNCH + dt.timedelta(minutes=31)


class Channel:
    def __init__(self):
        self.sent = []

    async def send(self, content=None, embed=None, **_):
        self.sent.append(content or embed)


class FakeRiot:
    def __init__(self, data):
        self.data, self.available, self.error = data, True, None

    async def puuid(self, name, tag):
        if self.error:
            raise self.error
        return "p" + name[-1]

    async def match_ids(self, puuid, since):
        return ["EUW1_1"] if self.available else []

    async def match(self, match_id):
        return self.data.match

    async def timeline(self, match_id):
        raise RiotNotFound()


@pytest.fixture
async def world():
    async with await Storage.open(":memory:") as storage:
        cogs = {}
        bot = SimpleNamespace(settings=SimpleNamespace(spectator_channel_id=None), storage=storage, get_cog=cogs.get)
        game_cog = cogs["GameCog"] = GameCog(bot)
        game_cog.channel, game_cog.started_at = Channel(), LAUNCH
        game_cog.game = make_game("serpentin", "imposteur", "escroc", "voleur", "pacifiste")
        dms = {}

        async def send_dm(user_id, content=None, embed=None, view=None):
            dms[user_id] = embed.description
            return True
        game_cog.send_dm = send_dm
        client = FakeRiot(make_data({1: dict(deaths=9, totalDamageDealtToChampions=200)}))
        riot = cogs["RiotCog"] = RiotCog(bot, client)
        await riot.store.setup()
        for uid in range(1, 6):
            await riot.store.set(uid, RiotId(f"Joueur{uid}", "EUW"))
        yield SimpleNamespace(game=game_cog.game, cog=game_cog, riot=riot, client=client, dms=dms, sent=game_cog.channel.sent, storage=storage)


def vote_all(game):
    game.start_vote()
    for voter in game.players:
        game.submit_vote(voter.user_id, {p.user_id: "imposteur" for p in game.players if p is not voter}, 0)


def interaction():
    async def nothing(*args, **kwargs): pass
    return SimpleNamespace(guild_id=1, response=SimpleNamespace(defer=nothing, send_message=nothing, is_done=lambda: False), followup=SimpleNamespace(send=nothing))


async def test_full_flow_corrects_a_lie_and_saves_it(world):
    await world.riot.step(FINISH)
    assert world.game._won is True and "victoire" in world.sent[0]
    assert set(world.dms) == {1, 2, 3, 4, 5} and world.dms[1].startswith("✅")
    # Le panneau ne doit pas révéler quels rôles sont vérifiables.
    assert world.game.missing_declarations() == [1, 2, 3, 4, 5]
    vote_all(world.game)
    world.game.declare_objective(1, False)
    world.game.declare_objective(4, True)
    await world.cog.publish_results(interaction())
    assert world.game.phase is Phase.RESULTS
    done = {r.user_id: r.objective_done for r in world.game.compute_results().players}
    assert done == {1: True, 2: False, 3: True, 4: True, 5: False}
    recap = next(e for e in world.sent if getattr(e, "title", "") == "🔎 Missions vérifiées")
    assert "contraire" in recap.fields[0].value and len(recap.fields) == 5
    assert (await world.storage.recent_results(1, 1))[0].objective_done is True


async def test_unprovable_declaration_still_blocks_without_leaking(world):
    await world.riot.step(FINISH)
    vote_all(world.game)
    await world.cog.publish_results(interaction())
    assert world.game.phase is Phase.VOTE and world.game._objectives == {}


async def test_host_override_restores_declarations(world):
    await world.riot.step(FINISH)
    vote_all(world.game)
    for uid in range(1, 6):
        world.game.declare_objective(uid, False)
    world.game.set_match_result(False)
    await world.cog.publish_results(interaction())
    assert world.game._objectives[1] is False
    assert "résultat différent" in world.riot.recap_embed(world.game).description


async def test_forced_results_keep_proven_verdicts(world):
    await world.riot.step(FINISH)
    world.game.start_vote()
    await world.cog.publish_results(interaction(), force=True)
    lines = {r.user_id: r.lines[0].reason_key for r in world.game.compute_results().players}
    assert lines[1] == "objective_success" and lines[4] == "objective_undeclared"


async def test_restart_keeps_verdicts_and_host_correction(world):
    await world.riot.step(FINISH)
    world.game.set_match_result(False)
    world.cog.game = load_game(world.cog.config, json.loads(json.dumps(dump_game(world.game))))
    world.dms.clear(), world.sent.clear()
    restarted = RiotCog(world.riot.bot, world.client)
    await restarted.step(FINISH + dt.timedelta(minutes=1))
    assert world.sent == [] and world.dms == {} and world.cog.game._won is False
    assert restarted.check.verdicts == world.riot.check.verdicts


async def test_restart_before_the_match_is_found_resumes_the_search(world):
    world.client.available = False
    await world.riot.step(FINISH)
    world.client.available = True
    restarted = RiotCog(world.riot.bot, world.client)
    await restarted.step(FINISH + dt.timedelta(minutes=5))
    assert restarted.check.finished_at == FINISH and restarted.check.won is True


async def test_retries_then_gives_up_once(world):
    world.client.available = False
    await world.riot.step(FINISH)
    assert world.sent == []
    for minutes in (10, 11):
        await world.riot.step(FINISH + dt.timedelta(minutes=minutes))
    assert len(world.sent) == 1 and "personnalisées" in world.sent[0]


async def test_refused_key_is_announced_once(world):
    world.client.error = RiotKeyError("403")
    await world.riot.step(FINISH)
    await world.riot.step(FINISH)
    assert len(world.sent) == 1 and "clé API" in world.sent[0]


async def test_cancelled_during_lookup_changes_nothing(world):
    async def cancel(match_id):
        world.game.phase = Phase.CANCELLED
        return world.client.data.match
    world.client.match = cancel
    await world.riot.step(FINISH)
    assert world.sent == [] and world.game._won is None


async def test_reminder_lists_players_without_tag_once(world):
    world.game.phase = Phase.IN_GAME
    await world.riot.store.remove(3)
    await world.riot.step(LAUNCH)
    await world.riot.step(LAUNCH)
    assert len(world.sent) == 1 and "<@3>" in world.sent[0] and "<@1>" not in world.sent[0]


async def test_store_keeps_one_owner_per_tag(world):
    store = TagStore(world.storage)
    with pytest.raises(TagTaken):
        await store.set(9, RiotId("JOUEUR1", "euw"))
    await store.set(1, RiotId("Nouveau", "EUW"))
    assert str(await store.get(1)) == "Nouveau#EUW"
    await store.set(9, RiotId("Joueur1", "EUW"))


@pytest.mark.parametrize("text,expected", [
    ("Faker#KR1", "Faker#KR1"), (" Le Mage # EUW ", "Le Mage#EUW"), ("\u2066Faker\u2069#\u2066KR1\u2069", "Faker#KR1"),
    ("Faker", None), ("Fa#KR1", None), ("Faker#K", None), ("Faker#KR1#2", None)])
def test_parse_riot_id(text, expected):
    parsed = parse_riot_id(text)
    assert (str(parsed) if parsed else None) == expected


def test_settings():
    settings = load_settings({"DISCORD_TOKEN": "abc", "RIOT_API_KEY": " secret "})
    assert settings.riot_api_key == "secret" and settings.riot_region == "europe" and "secret" not in repr(settings)
    assert load_settings({"DISCORD_TOKEN": "abc"}).riot_api_key is None
    with pytest.raises(SettingsError):
        load_settings({"DISCORD_TOKEN": "abc", "RIOT_REGION": "euw"})


def test_commands_are_registered():
    assert {c.name for c in RiotCog.tag.commands} == {"definir", "voir", "retirer"}
