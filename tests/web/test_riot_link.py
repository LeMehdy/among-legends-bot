"""Pseudos LoL sur le site et missions d'Among Legends vérifiées par Riot, sans réseau."""
import asyncio
import json

from game.engine import Phase
from riot.client import RiotError, RiotKeyError, RiotNotFound
from tests.riot.test_checks import START, make_data
from tests.web.test_rooms_life import table
from tests.web.test_server import world  # noqa: F401
from web.games.among_legends import RIOT_EVERY, RIOT_GIVE_UP, AmongLegends

NAMES = ("Nox", "Kiwi", "Ami", "Zed", "Lux")


class FakeRiot:
    def __init__(self, data=None):
        self.data, self.error, self.asked = data, None, 0

    async def puuid(self, name, tag):
        if self.error:
            raise self.error
        if name == "Inconnu":
            raise RiotNotFound("404")
        return "p" + name[-1]

    async def match_ids(self, puuid, since):
        self.asked += 1
        return ["EUW1_1"] if self.data else []

    async def match(self, match_id):
        return self.data.match

    async def timeline(self, match_id):
        raise RiotNotFound("404")

    async def close(self):
        pass


async def spin(site, clock, seconds=1):
    clock[0] += seconds
    await site.tick()
    await site.tick()
    for _ in range(20):
        await asyncio.sleep(0)
    await site.tick()


async def playing(world, roles=("serpentin", "imposteur", "escroc", "pacifiste", "voleur"), linked=5):
    site, client = world[0], FakeRiot()
    site.riot.client = client
    room, people, pages, clock = await table(world, "among-legends", NAMES)
    for n, player in enumerate(people[:linked], 1):
        assert (await player.post("/api/riot", name=f"Joueur{n}#EUW"))[0] == 200
    url = f"/api/rooms/{room.code}/act"
    assert (await people[0].post(url, action="draw", data={}))[0] == 200
    game = room.game.game
    for player, role in zip(game.players, roles):
        player.role_id = player.initial_role_id = role
        player.target_id = None
    clock[0] = START / 1000
    await people[0].post(url, action="start", data={})
    game._timeline.clear()
    clock[0] += 31 * 60
    assert (await people[0].post(url, action="finish", data={}))[0] == 200
    return room, people, clock, client, url


def recap(game, clock):
    return next(note["text"] for note in game.view(game.people()[0], clock[0])["notes"] if note["title"] == "Missions vérifiées par Riot")


async def test_linking_checks_the_name_and_keeps_one_owner(world):
    site, player, *_ = world
    nox, kiwi = await player("Nox"), await player("Kiwi")
    assert (await nox.post("/api/riot", name="Joueur1#EUW"))[0] == 200  # sans clé : accepté sans vérifier
    site.riot.client = FakeRiot()
    for wrong in ("Joueur", "Inconnu#EUW", "Joueur1#EUW"):
        assert (await kiwi.post("/api/riot", name=wrong))[0] == 400
    page = await (await kiwi.client.get("/api/profile?name=Nox")).json()
    assert page["riot"] == {"name": "Joueur1#EUW", "checks": True}
    await nox.post("/api/riot", name="")
    assert (await kiwi.post("/api/riot", name="Joueur1#EUW"))[0] == 200


async def test_lobby_offers_to_link_only_when_riot_answers(world):
    room, people, _, _ = await table(world, "among-legends", NAMES[:2])
    nox = room.game.people()[0]
    ids = lambda: [a["id"] for a in room.game.view(nox, 0)["actions"]]
    assert "link" not in ids()
    world[0].riot.client = FakeRiot()
    assert "link" in ids()
    assert (await people[0].post(f"/api/rooms/{room.code}/act", action="link", data={"riot": "Joueur1#EUW"}))[0] == 200
    assert "link" not in ids() and "LoL relié" in room.game.view(nox, 0)["players"][0]["tags"]


async def test_riot_corrects_a_lie_and_stays_discreet(world):
    room, people, clock, client, url = await playing(world)
    site, al = world[0], room.game
    await spin(site, clock)
    assert al.check["state"] == "search" and client.asked == 5
    client.data = make_data({1: dict(deaths=9, totalDamageDealtToChampions=200), 4: dict(kills=12)})
    await spin(site, clock)
    assert client.asked == 5  # pas avant le délai
    await spin(site, clock, RIOT_EVERY)
    assert al.check["state"] == "found" and al.game._won is True
    uids = al.people()
    mine, other = (json.dumps(al.view(uid, clock[0]), ensure_ascii=False) for uid in (uids[0], uids[1]))
    assert "Mission remplie, d'après Riot" in mine and "9 morts" in mine and "9 morts" not in other
    again = AmongLegends.load(json.loads(json.dumps(al.dump())), site.storage)
    assert again.view(uids[0], clock[0])["cards"] == al.view(uids[0], clock[0])["cards"]
    await people[0].post(url, action="declare", data={"done": "no"})  # oubli ou mensonge
    await people[0].post(url, action="start_vote", data={})
    assert (await people[0].post(url, action="results", data={}))[0] == 200
    assert al.game.phase is Phase.RESULTS and al.game._objectives[uids[0]] is True and al.game._objectives[uids[3]] is False
    note = recap(al, clock)
    assert "Nox, Serpentin : remplie" in note and "Avait déclaré le contraire" in note and "Zed, Pacifiste : ratée" in note


async def test_host_correction_keeps_declarations(world):
    room, people, clock, client, url = await playing(world)
    client.data = make_data({1: dict(deaths=9, totalDamageDealtToChampions=200)})
    await spin(world[0], clock)
    await people[0].post(url, action="result", data={"won": "loss"})
    await people[0].post(url, action="start_vote", data={})
    await people[0].post(url, action="results", data={})
    game = room.game.game
    assert game._won is False and game._objectives == {}
    assert "déclarations des joueurs ont été gardées" in recap(room.game, clock)


async def test_gives_up_or_reports_a_refused_key(world):
    room, people, clock, client, url = await playing(world)
    client.error = RiotKeyError("403")
    await spin(world[0], clock)
    assert room.game.check["state"] == "refused"
    room.game.check, client.error = {}, None
    await spin(world[0], clock)
    await spin(world[0], clock, RIOT_GIVE_UP + 1)
    assert room.game.check["state"] == "missing" and room.game.game._won is None


async def test_nothing_is_searched_without_names_or_key(world):
    room, people, clock, client, url = await playing(world, linked=0)
    await spin(world[0], clock)
    assert room.game.check == {} and client.asked == 0


async def test_admin_checks_the_key_without_a_restart(world):
    site, player, *_ = world
    chef, nox = await player("Chef"), await player("Nox")
    await site.accounts.make_admin("Chef")
    assert (await nox.post("/api/riot/check"))[0] == 400
    assert (await chef.post("/api/riot/check"))[1] == {"state": "none"}
    fresh = FakeRiot()
    site.riot._renew = lambda: fresh
    for error, state in ((None, "ok"), (RiotNotFound("404"), "ok"), (RiotKeyError("401"), "refused"), (RiotError("500"), "down")):
        fresh.error = error
        assert (await chef.post("/api/riot/check"))[1] == {"state": state}
    assert site.riot.ready
