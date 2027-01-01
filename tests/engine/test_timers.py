import random
from pathlib import Path
import copy
import pytest
from game.engine import Game, GameError, load_config, parse_config, ConfigError

from dataclasses import replace

_RAW_CONFIG = load_config(Path(__file__).parents[2] / "config" / "roles.yaml")
# Ces tests vérifient les minuteurs "réels" : on force le mode test à off, quelle que soit la valeur du YAML.
CONFIG = replace(_RAW_CONFIG, rules=replace(_RAW_CONFIG.rules, test_mode=False), side_quests=replace(_RAW_CONFIG.side_quests, puppet=replace(_RAW_CONFIG.side_quests.puppet, chance=0)))
TEST_CONFIG = replace(_RAW_CONFIG, rules=replace(_RAW_CONFIG.rules, test_mode=True, test_interval_seconds=30))


def test_test_mode_fires_droid_and_double_face_every_30_seconds():
    g = Game(TEST_CONFIG, 1)
    for uid in range(1, 6):
        g.join(uid, f"J{uid}")
    g.assign_roles(random.Random(2))
    for p in g.players:
        p.role_id, p.target_id = "serpentin", None
    g.player(1).role_id = "droide"
    g.player(2).role_id = "double_face"
    g.start_match(100.0, random.Random(1))
    g.due_events(100)  # bascule initiale du double-face à t=0
    for step in range(1, 5):
        events = g.due_events(100 + 30 * step)
        assert any(getattr(e, "order", None) for e in events), f"pas d'ordre du droïde à {30 * step} s"
        assert any(getattr(e, "allegiance", None) for e in events), f"pas de bascule à {30 * step} s"
    assert g.due_events(100 + 30 * 4 + 29) == []


def game_with(seed=44, **roles):
    g=Game(CONFIG,1)
    for uid in range(1,6): g.join(uid,f"J{uid}")
    g.assign_roles(random.Random(2))
    for p in g.players: p.role_id,p.target_id="serpentin",None
    for uid,role in roles.items():
        p=g.player(int(uid)); p.role_id=role
        if role=="marionnettiste": g._puppeteer_id=int(uid); g._puppet_id=2 if int(uid)!=2 else 3
    g.start_match(100.0,random.Random(seed))
    return g

def test_puppet_text_limit_count_no_cooldown_and_quest_does_not_transfer():
    g=game_with(**{"1":"marionnettiste"})
    ev=g.puppet_order(1,"  fais un petit pas  ",100)
    assert ev.order=="fais un petit pas" and ev.recipient_id==2 and "J1" not in ev.text
    g.puppet_order(1,"deux",100)
    with pytest.raises(GameError): g.puppet_order(1," ",100)
    with pytest.raises(GameError): g.puppet_order(1,"x"*201,100)
    for _ in range(3): g.puppet_order(1,"ok",100)
    with pytest.raises(GameError): g.puppet_order(1,"six",100)
    h=game_with(**{"1":"voleur","3":"marionnettiste"})
    h.puppet_order(3,"avant",100)
    h.steal_role(1,3,100)
    assert h.orders_sent(3)==1 and h.orders_sent(1)==0
    with pytest.raises(GameError): h.puppet_order(1,"apres",101)

def test_puppet_suggestions_distinct_and_role_gated():
    g=game_with(**{"1":"marionnettiste"})
    assert len(set(g.suggest_puppet_orders(1,3)))==3
    with pytest.raises(GameError): g.suggest_puppet_orders(2)

def test_thief_minute_zero_and_minute_fifteen_closed():
    g=game_with(**{"1":"voleur"})
    assert any(e.open for e in g.due_events(100))
    g.steal_role(1,2,100)
    h=game_with(**{"1":"voleur"})
    with pytest.raises(GameError): h.steal_role(1,2,100+15*60)

def test_droid_schedule_intervals_and_seed_determinism():
    schedules=[]
    for seed in range(50):
        g=game_with(seed,**{"1":"droide"})
        times=g._droid_times
        assert 3*60 <= times[0] <= 8*60
        assert all(3*60 <= b-a <= 8*60 for a,b in zip(times,times[1:]))
        schedules.append(times)
    assert schedules==[game_with(seed,**{"1":"droide"})._droid_times for seed in range(50)]

def test_double_face_catchup_state_messages_and_random_start():
    starts=set()
    for seed in range(20):
        g=game_with(seed,**{"1":"double_face"})
        starts.add(g.current_allegiance(1,100))
        ev=g.due_events(100+50*60)
        assert all(e.text in CONFIG.timers.double_face.messages[e.allegiance] for e in ev)
        for minute in range(51):
            now=100+minute*60
            expected=g.current_allegiance(1,now)
            batch=g.due_events(now)
            if batch: assert batch[-1].allegiance==expected
        assert g.current_allegiance(1,100+50*60)==ev[-1].allegiance
    assert starts=={"allie","imposteur"}

def test_new_timer_validation_errors_are_config_errors():
    raw=yaml_data()
    raw["timers"]["droide"]["every_min_minutes"]=9
    with pytest.raises(ConfigError,match="every_min_minutes"): parse_config(raw)
    raw=yaml_data(); raw["timers"]["double_face"]["switch_min_minutes"]=11
    with pytest.raises(ConfigError,match="switch_min_minutes"): parse_config(raw)
    raw=yaml_data(); raw["timers"]["voleur"]["window_start_minute"]=-1
    with pytest.raises(ConfigError,match="window_start_minute"): parse_config(raw)

def test_droid_orders_keep_coming_in_long_games():
    g=game_with(**{"1":"droide"})
    g.due_events(100+120*60)
    late=[e for e in g.due_events(100+170*60) if hasattr(e,"order")]
    assert late, "le droïde doit encore recevoir des ordres après 2 h de partie"


def test_romeo_target_repaired_when_thief_steals_his_own_romeo():
    g=game_with(**{"1":"voleur","2":"romeo"})
    g.player(2).target_id=1
    with pytest.raises(GameError): g.steal_role(1,1,100)
    g.steal_role(1,2,100)
    assert g.player(1).role_id=="romeo" and g.player(1).target_id==2
    assert g.player(2).role_id=="vole" and g.player(2).target_id is None


def test_thief_single_steal_and_window_close():
    g=game_with(**{"1":"voleur"})
    events=[e for e in g.due_events(100+16*60) if hasattr(e,"open")]
    assert [e.open for e in events]==[True,False]
    h=game_with(**{"1":"voleur"})
    h.steal_role(1,2,100+60)
    assert not [e for e in h.due_events(100+16*60) if hasattr(e,"open") and not e.open]
    with pytest.raises(GameError): h.steal_role(1,3,100+2*60)


def test_stolen_double_face_events_go_to_thief():
    g=game_with(**{"1":"voleur","2":"double_face"})
    g.due_events(100)
    g.steal_role(1,2,100+60)
    events=[e for e in g.due_events(100+30*60) if hasattr(e,"allegiance")]
    assert events and all(e.recipient_id==1 for e in events)


def test_phase_gates():
    g=Game(CONFIG,1)
    assert g.due_events(100)==[]
    for i in range(1,6): g.join(i,str(i))
    g.assign_roles(random.Random(1))
    g.start_match(0)
    g.start_debate()
    assert g.due_events(10000)==[]
    with pytest.raises(GameError): g.puppet_order(1,"x",10000)


def yaml_data():
    import yaml
    return yaml.safe_load((Path(__file__).parents[2]/"config"/"roles.yaml").read_text(encoding="utf-8"))



def test_detective_and_pacifiste_config():
    v = CONFIG.timers.voleur
    assert v.victim_role_name == "D\u00e9tective"
    assert (v.accuse_end_minute, v.wrong_accusation_points, v.curse_broken_points, v.curse_offer_count) == (30, -1, -2, 5)
    assert len(v.curses) == 6 and v.cursed_role_name == "Maudit"
    assert CONFIG.roles["pacifiste"].enabled and CONFIG.scoring.objective_points["pacifiste"] == 3
    assert "3 kills maximum" in CONFIG.roles["pacifiste"].objective
    for key in ("wrong_accusation", "curse_kept", "curse_broken"): assert CONFIG.scoring.messages[key]


def test_detective_config_validation():
    for mutate in (lambda d: d["timers"]["voleur"].update(curses=[]),
                   lambda d: d["timers"]["voleur"].update(accuse_end_minute=0),
                   lambda d: d["timers"]["voleur"].update(curse_offer_count=7),
                   lambda d: d["timers"]["voleur"].update(wrong_accusation_points=1)):
        d = yaml_data(); mutate(d)
        with pytest.raises(ConfigError): parse_config(d)


def test_detective_right_accusation_restores_role_and_offers_curses():
    g = game_with(**{"1": "voleur", "2": "droide"}); g.steal_role(1, 2, 160)
    assert g.role_of(2).name == "D\u00e9tective"
    a = g.accuse(2, 1, 200)
    assert a.correct and len(a.curses) == 5 and set(a.curses) <= set(CONFIG.timers.voleur.curses)
    assert g.player(2).role_id == "droide" and g.player(1).role_id == "maudit"
    e = g.choose_curse(2, a.curses[0], 210)
    assert e.recipient_id == 1 and e.curse == a.curses[0] and a.curses[0] in e.text
    assert [k for _, k, _ in g.timeline()][-2:] == ["accusation", "malediction"]


def test_detective_wrong_accusation_single_try():
    g = game_with(**{"1": "voleur"}); g.steal_role(1, 2, 160)
    a = g.accuse(2, 3, 200)
    assert not a.correct and a.curses == () and g.player(2).role_id == "vole"
    with pytest.raises(GameError): g.accuse(2, 1, 210)


def test_accuse_guards():
    g = game_with(**{"1": "voleur"})
    with pytest.raises(GameError): g.accuse(2, 1, 150)
    g.steal_role(1, 2, 160)
    with pytest.raises(GameError): g.accuse(3, 1, 200)
    with pytest.raises(GameError): g.accuse(2, 2, 200)
    with pytest.raises(GameError): g.accuse(2, 1, 100 + 30 * 60)
    assert g.can_accuse(2, 200) and not g.can_accuse(2, 100 + 30 * 60)
    g.phase = __import__("game.engine", fromlist=["Phase"]).Phase.DEBATE
    assert not g.can_accuse(2, 200)
    with pytest.raises(GameError): g.accuse(2, 1, 200)


def test_choose_curse_guards():
    g = game_with(**{"1": "voleur"}); g.steal_role(1, 2, 160); a = g.accuse(2, 1, 200)
    with pytest.raises(GameError): g.choose_curse(3, a.curses[0], 210)
    with pytest.raises(GameError): g.choose_curse(2, "pas proposee", 210)
    g.choose_curse(2, a.curses[0], 210)
    with pytest.raises(GameError): g.choose_curse(2, a.curses[1], 220)


def test_restore_romeo_target_and_double_face_events():
    g = game_with(**{"1": "voleur", "2": "romeo"}); g.player(2).target_id = 1
    g.steal_role(1, 2, 160); g.accuse(2, 1, 200)
    assert g.player(2).role_id == "romeo" and g.player(2).target_id == 1
    h = game_with(**{"1": "voleur", "2": "double_face"}); h.due_events(100)
    h.steal_role(1, 2, 160); h.accuse(2, 1, 200)
    ev = [e for e in h.due_events(100 + 30 * 60) if hasattr(e, "allegiance")]
    assert ev and all(e.recipient_id == 2 for e in ev)


def test_good_accusation_without_curse_choice_can_finish():
    g = game_with(**{"1": "voleur"}); g.steal_role(1, 2, 160); g.accuse(2, 1, 200)
    g.start_debate(); g.start_vote(); g._puppeteer_id = g._puppet_id = None
    for i in range(1, 6): g.submit_vote(i, {j: "imposteur" for j in range(1, 6) if j != i}, 0)
    for i in g.missing_declarations(): g.declare_objective(i, True)
    g.set_match_result(True); g.show_results(); g.compute_results()


def test_restored_role_gets_back_its_own_state():
    g = game_with(**{"1": "voleur", "2": "double_face"})
    g.due_events(100 + 30 * 60)
    before = dict(g._role_state[2])
    g.steal_role(1, 2, 100 + 60)
    g.accuse(2, 1, 100 + 120)
    assert g._role_state[2] == before and g._role_state[1] == {}


def test_droid_item_order_names_a_real_item():
    droid = replace(CONFIG.timers.droide, orders=("Achète : {objet}.",))
    g = Game(replace(CONFIG, timers=replace(CONFIG.timers, droide=droid)), 1)
    for uid in range(1, 6): g.join(uid, f"J{uid}")
    g.assign_roles(random.Random(1))
    for p in g.players: p.role_id = "droide" if p.user_id == 1 else "escroc"
    g.start_match(100, random.Random(3))
    texts = {e.order for e in g.due_events(100 + 120 * 60) if hasattr(e, "order")}
    assert len(texts) > 3 and texts <= {f"Achète : {item}." for item in droid.items}
