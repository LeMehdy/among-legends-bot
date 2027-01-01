"""Ce qui vaut pour tous les jeux : hôte parti, joueur retiré, rejouer, réactions, comptes et sauvegardes."""
import asyncio
import copy
import sqlite3
from contextlib import closing

import pytest

from game.engine import Phase
from tests.web.test_server import last, world  # noqa: F401
from web.awake import keep_awake
from web.backup import KEPT, save
from web.games.catalog import GAMES
from web.server import ABSENT_SECONDS, AWAKE_SECONDS, REACTIONS

ALL = list(GAMES)


async def table(world, game, names=("Nox", "Kiwi", "Ami")):
    site, player, clock, _ = world
    people = [await player(name) for name in names]
    code = (await people[0].post("/api/rooms", game=game))[1]["code"]
    pages = [await p.ws(code) for p in people]
    for p in people[1:]:
        assert (await p.post(f"/api/rooms/{code}/act", action="join"))[0] == 200
    return site.rooms[code], people, pages, clock


def offered(room, user_id, now=0.0):
    return {a["id"]: a for a in room.game.view(user_id, now)["actions"]}


@pytest.mark.parametrize("game", [name for name in ALL if name != "classement"])  # il faut un troisième joueur
async def test_absent_host_is_replaced_and_can_be_removed(world, game):
    site = world[0]
    room, people, pages, clock = await table(world, game)
    nox, kiwi, _ = room.game.people()
    await pages[0].close()
    await last(pages[1])
    await site.tick()
    clock[0] += ABSENT_SECONDS - 1
    await site.tick()
    assert room.game.host == nox  # une coupure courte ne change rien
    assert "remove" not in offered(room, nox)
    clock[0] += 1
    await site.tick()
    assert room.game.host == kiwi
    state = await last(pages[1])
    assert "Hôte" in state["players"][1]["tags"] and state["messages"][0]["title"] == "👑 Tu es l'hôte"
    remove = offered(room, kiwi)["remove"]
    assert remove["fields"][0]["options"] == [[str(nox), "Nox"]]
    url = f"/api/rooms/{room.code}/act"
    assert (await people[2].post(url, action="remove", data={"who": str(nox)}))[0] == 400  # pas l'hôte
    assert (await people[1].post(url, action="remove", data={"who": str(kiwi)}))[0] == 400  # pas un absent
    assert (await people[1].post(url, action="remove", data={"who": str(nox)}))[0] == 200
    assert nox not in room.game.people() and "remove" not in offered(room, kiwi)
    assert (await people[0].post(url, action="join"))[0] == 200  # il peut revenir


async def test_a_player_who_comes_back_is_not_absent(world):
    site = world[0]
    room, people, pages, clock = await table(world, "imposteur")
    kiwi = room.game.people()[1]
    await pages[1].close()
    await last(pages[0])
    await site.tick()
    clock[0] += ABSENT_SECONDS
    await site.tick()
    assert room.game.absent == {kiwi}
    await last(await people[1].ws(room.code))
    await site.tick()
    assert not room.game.absent


async def test_nobody_waits_for_a_player_who_left(world):
    site = world[0]
    room, people, pages, clock = await table(world, "imposteur")
    game, url = room.game, f"/api/rooms/{room.code}/act"
    assert (await people[0].post(url, action="start", data={"themes": ["Animaux"], "saddoggo": "no", "turns": "1"}))[0] == 200
    speaker = game.queue[0][0]
    index = game.people().index(speaker)
    await pages[index].close()
    await last(pages[index - 1])
    await site.tick()
    clock[0] += 5
    await site.tick()
    assert not game.stalled
    game.step_at = clock[0] + ABSENT_SECONDS  # le tour vient de commencer quand son départ est confirmé
    clock[0] += ABSENT_SECONDS
    await site.tick()
    assert game.stalled and "skip" in offered(room, game.people()[index - 1])


@pytest.mark.parametrize("game", ["imposteur", "wavelength", "ultimate-bravery"])
async def test_replay_keeps_the_pack_and_the_settings(world, game):
    room, people, pages, clock = await table(world, game)
    game, url = room.game, f"/api/rooms/{room.code}/act"
    nox, kiwi, ami = game.people()
    settings = {"imposteur": {"themes": ["Lieux"], "saddoggo": "no", "turns": "2"}, "wavelength": {"mode": "together", "packs": ["Classique"]}, "ultimate-bravery": {}}[game.game_id]
    status, answer = await people[0].post(url, action="start", data=settings)
    assert status == 200, answer
    game.phase, game.total, game.outcome = "over", {nox: 9}, "meute"
    kept = copy.deepcopy({key: getattr(game, key) for key in game.KEPT})
    assert "again" not in offered(room, kiwi)
    game.absent = {ami}
    assert (await people[0].post(url, action="again"))[0] == 200
    assert game.people() == [nox, kiwi] and game.host == nox
    assert (game.phase, game.number, game.total, game.seats) == ("lobby", 0, {}, [])
    assert {key: getattr(game, key) for key in game.KEPT} == kept
    assert "start" in offered(room, nox) and not game.finished
    type(game).load(game.dump(), game.storage)  # encore lisible après un redémarrage
    assert (await last(pages[1]))["messages"][0]["title"] == "🔁 On rejoue"


async def test_replay_among_legends_hides_the_old_game(world):
    room, people, pages, clock = await table(world, "among-legends", ("Nox", "Kiwi", "Ami", "Zed", "Lux"))
    game, url = room.game, f"/api/rooms/{room.code}/act"
    act = people[0].post
    for step in ("draw", "start", "finish"):
        assert (await act(url, action=step))[0] == 200
    assert (await act(url, action="result", data={"won": "win"}))[0] == 200
    assert (await act(url, action="start_vote"))[0] == 200
    assert (await act(url, action="again"))[0] == 400
    assert (await act(url, action="results"))[0] == 200
    seen = (await last(pages[1]))["messages"][0]["id"]
    assert (await act(url, action="again"))[0] == 200
    assert game.game.phase is Phase.LOBBY and len(game.people()) == 5
    state = await last(pages[1])
    assert [m["title"] for m in state["messages"]] == ["🔁 On rejoue"] and state["messages"][0]["id"] > seen
    assert not state["cards"] and "scores" not in state
    assert (await act(url, action="draw"))[0] == 200


async def test_reactions_reach_the_others_only(world):
    room, people, pages, clock = await table(world, "wavelength")
    for page in pages:
        state = await last(page)
    assert state["reactions"] == list(REACTIONS)
    stranger = await world[1]("Zed")
    outside = await stranger.ws(room.code)
    assert (await last(outside))["reactions"] == []
    await outside.send_json({"react": "ouaf"})  # pas dans la partie
    await pages[0].send_json({"react": ["ouaf"]})
    await pages[0].send_json({"react": "inconnu"})
    await pages[0].send_json({"react": "ouaf"})
    await pages[0].send_json({"react": "rire"})  # trop vite
    assert await last(pages[1]) == {"type": "reaction", "by": "Nox", "kind": "ouaf"}
    assert await last(outside) == {"type": "reaction", "by": "Nox", "kind": "ouaf"}
    clock[0] += 1
    await pages[0].send_json({"react": "rire"})
    assert (await last(pages[1]))["kind"] == "rire"


async def test_admin_deletes_an_account_and_renews_the_code(world):
    site, player, _, storage = world
    chef, nox = await player("Chef"), await player("Nox")
    await site.accounts.make_admin("Chef")
    old = site.accounts.invite
    for path, data in (("/api/invite", {}), ("/api/accounts/delete", {"name": "Chef"})):
        assert (await nox.post(path, **data))[0] == 400
        assert (await (await player()).post(path, **data))[0] == 401
    live = await chef.ws()
    assert (await last(live))["invite"] == old
    assert (await chef.post("/api/invite"))[0] == 200
    new = (await last(live))["invite"]
    assert new != old and site.accounts.invite == new
    guest = await player()
    assert (await guest.post("/api/signup", name="Kiwi", password="motdepasse", invite=old))[0] == 400
    assert (await guest.post("/api/signup", name="Kiwi", password="motdepasse", invite=new))[0] == 200
    async with storage._lock:
        await storage._db.executemany("INSERT INTO wavelength_players VALUES(1,?,?,'dial',3)", [((await site.accounts.find(name)).id, name) for name in ("Nox", "Kiwi")])
        await storage._db.commit()
    page = await nox.ws()
    await last(page)
    assert (await chef.post("/api/accounts/delete", name="Chef"))[0] == 400
    assert (await chef.post("/api/accounts/delete", name="Nox"))[0] == 200
    assert (await page.receive(timeout=2)).type.name in ("CLOSE", "CLOSED")
    assert (await nox.client.get("/api/me")).status == 401
    assert (await nox.post("/api/login", name="Nox", password="motdepasse"))[0] == 400
    board = (await (await chef.client.get("/api/scores?game=wavelength")).json())["board"]
    assert [row["name"] for row in board] == ["Kiwi"]


async def test_the_page_gives_a_full_address_for_previews(world):
    guest = await world[1]()
    text = await (await guest.client.get("/", headers={"X-Forwarded-Proto": "https", "Host": "jeux.exemple.net"})).text()
    assert 'content="https://jeux.exemple.net/static/art/partage.jpg"' in text and "{site}" not in text


async def test_an_open_page_can_tell_the_site_was_updated(world):
    nox = await world[1]("Nox")
    page = await (await nox.client.get("/")).text()
    code = (await nox.post("/api/rooms", game="tarot"))[1]["code"]
    for room in ("", code):
        state = await last(await nox.ws(room))
        assert len(state["version"]) == 12 and f'name="version" content="{state["version"]}"' in page


async def test_pc_stays_awake_while_someone_plays(world):
    site, player, clock, _ = world
    calls = []
    site.keep_awake = calls.append
    await site.tick()
    assert calls == []
    nox = await player("Nox")
    page = await nox.ws((await nox.post("/api/rooms", game="wavelength"))[1]["code"])
    await last(page)
    clock[0] += 5000
    await site.tick()
    assert calls == [True]
    await page.close()
    while site.clients:
        await asyncio.sleep(0.01)
    clock[0] += AWAKE_SECONDS - 1
    await site.tick()
    assert calls == [True]
    clock[0] += 1
    await site.tick()
    assert calls == [True, False]
    keep_awake(False)  # l'appel réel à Windows passe


def test_backup_once_a_day_and_old_copies_go(tmp_path):
    source, folder = tmp_path / "site.db", tmp_path / "copies"
    db = sqlite3.connect(source)
    db.execute("CREATE TABLE t(x)")
    db.execute("INSERT INTO t VALUES(7)")
    db.commit()
    db.close()
    (tmp_path / "imposteur-prive.yaml").write_text("Amis: []", encoding="utf-8")
    assert save(str(source), folder, "2027-01-01") and not save(str(source), folder, "2027-01-01")
    with closing(sqlite3.connect(folder / "site-2027-01-01.db")) as saved:
        assert saved.execute("SELECT x FROM t").fetchone() == (7,)
    assert (folder / "imposteur-prive.yaml").exists()
    for day in range(2, KEPT + 3):
        save(str(source), folder, f"2027-01-{day:02}")
    names = sorted(p.name for p in folder.glob("*.db"))
    assert len(names) == KEPT and names[0] == "site-2027-01-03.db" and not list(folder.glob("*.tmp"))
