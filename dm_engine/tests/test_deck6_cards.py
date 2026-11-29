"""
tests/test_deck6_cards.py - the cards of Training Deck 6: seals, Psychic
creatures, Invasion and the rest, played through the engine's legal moves.
"""

import itertools
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.card_scripts import EXTRA_KEYWORDS, REMOVED_KEYWORDS, SCRIPTS, scripted_effects
from core.cards import CardDefinition
from core.continuous_rules import shield_has_trigger
from core.enums import ActionType, CardSubtype, CardType, Civilization, Keyword, Phase
from core.player_state import PlayerState
from core.psychic_faces import back_face
from core.state import AttackContext, GameState, TurnInfo
from core.zones import (
    Creature, GraveyardCard, HandCard, HyperspatialCard, ManaCard, ShieldCard,
)
from engine.action_executor import execute_action
from engine.action_generator import get_legal_actions
from engine.phase_controller import _start_turn, _trigger_turn_end
from engine.sba_checker import check_state_based_actions
from engine.shield_break_window import execute_free_from_hand
from engine.trigger_resolver import resolve_pending_triggers
from engine.zone_mover import move_battle_to_graveyard, move_battle_to_zone, move_hand_to_battle

FAILURES: list[str] = []
_ids = itertools.count(30000)
D, F, W, N, L = (Civilization.DARKNESS, Civilization.FIRE, Civilization.WATER,
                 Civilization.NATURE, Civilization.LIGHT)
EVO, PSY = CardSubtype.EVOLUTION, CardSubtype.PSYCHIC


def check(name: str, condition: bool, detail: str = "") -> bool:
    status = "✅ PASS" if condition else "❌ FAIL"
    print(f"{status}: {name}" + (f" - {detail}" if detail else ""))
    if not condition:
        FAILURES.append(name)
    return condition


def card(name, cost=3, power=3000, slug=None, civs=(D,), races=(),
         card_type=CardType.CREATURE, subtype=CardSubtype.NONE, keywords=()):
    cid = next(_ids)
    slug = slug or name
    printed = (frozenset(keywords) | frozenset(EXTRA_KEYWORDS.get(slug, ()))) - frozenset(
        REMOVED_KEYWORDS.get(slug, ()))
    return CardDefinition(
        id=cid, slug=slug, name=name, cost=cost,
        power=power if card_type == CardType.CREATURE else None, card_type=card_type,
        card_subtype=subtype, civilizations=frozenset(civs), races=frozenset(races),
        keywords=printed, effects=scripted_effects(slug, cid) or (),
        evolution_source_races=frozenset(), evolution_source_types=frozenset(),
        is_multiface=False,
    )


SONIC = ("Sonic Command",)
TB, DB, SA = Keyword.TRIPLE_BREAKER, Keyword.DOUBLE_BREAKER, Keyword.SPEED_ATTACKER


def command(name="command", civs=(D,), cost=5, power=5000, **kwargs):
    return card(name, cost, power, civs=civs, races=("Demon Command",), **kwargs)


def blackzone():
    return card("Blackzone", 7, 12000, "Blackzone,_Forbidden_Lightning_Sonic", (D, F), SONIC,
                subtype=EVO, keywords=(TB,))


def deadzone():
    return card("Deadzone", 6, 12000, "Deadzone,_S-Rank_Zombie", (D,), SONIC, subtype=EVO,
                keywords=(TB,))


def redzone_x():
    return card("Redzone X", 6, 8000, "Redzone_X,_Forbidden_Lightning_Sonic", (D, F), SONIC,
                subtype=EVO, keywords=(DB,))


def formula():
    return card("Formula", 6, 11000, "Redzone_Formula,_Overlordless_Invasion", (F,), SONIC,
                subtype=EVO)


def redzone_z():
    return card("Redzone Z", 5, 6000, "Redzone_Z,_Passionate_Heresy", (F,), SONIC,
                subtype=CardSubtype.G_NEO)


def temporal():
    return card("Redzone X Temporal", 8, 11000, "Redzone_X,_Temporal_Forbidden", (D,), SONIC,
                subtype=PSY, keywords=(DB,))


def black_x():
    return card("Black X", 9, 9999, "Black_X,_Temporal_Impulse", (D, F),
                ("Forbidden Sonic Command",), subtype=PSY, keywords=(Keyword.BLOCKER, DB))


def starscream():
    return card("STARSCREAM ALT", 4, 4000, "STARSCREAM_-ALT_MODE-", (D, F), SONIC,
                subtype=PSY, keywords=(SA,))


def dorbro():
    return card("Dorbro", 5, 3000, "Dorbro,_Final_Forbidden_Gamma_/_Bone_Dance_Charger", (D,),
                SONIC)


def redtron():
    return card("Redtron", 5, 5000, "Final_Forbidden_Redtron,_D2V3_/_Forbidden_Hand", (F,),
                SONIC)


def red():
    return card("The Red", 4, 4000, "The_Red,_Lightning_Sonic_/_Hyperspatial_Kill_Hole", (F,),
                SONIC)


def basara_hole():
    return card("Basara Hole", 6, slug="Hyperspatial_Basara_Hole", civs=(D, F),
                card_type=CardType.SPELL, keywords=(Keyword.SHIELD_TRIGGER,))


def make_state(phase=Phase.MAIN, deck=14):
    players = [
        PlayerState(player_index=i, player_name=f"P{i}",
                    deck=[card(f"filler{i}-{n}", cost=1, civs=(N,)) for n in range(deck)],
                    shield_zone=[ShieldCard(card(f"shield{i}-{n}", civs=(N,)))
                                 for n in range(5)])
        for i in range(2)
    ]
    state = GameState(players=players,
                      turn_info=TurnInfo(turn_number=3, active_player=0, phase=phase),
                      game_id="deck6")
    for player in state.players:
        player.shields_seen = frozenset(s.uid for s in player.shield_zone)
    return state


def me(state):
    return state.players[0]


def foe(state):
    return state.players[1]


def hand(state, player, definition):
    held = HandCard(definition)
    state.players[player].hand.append(held)
    return held


def mana(state, player, count, *civs):
    civs = civs or (D, F)
    for number in range(count):
        state.players[player].mana_zone.append(
            ManaCard(card(f"mana{number}", civs=(civs[number % len(civs)],))))


def grave(state, player, definition):
    dead = GraveyardCard(definition=definition, died_from="test", died_on_turn=1)
    state.players[player].graveyard.insert(0, dead)
    return dead


def space(state, player, definition):
    held = HyperspatialCard(definition=definition)
    state.players[player].hyperspatial_zone.append(held)
    return held


def creature(state, player, definition, **kwargs):
    kwargs.setdefault("has_summoning_sickness", False)
    made = Creature(definition=definition, controller=player, owner=player, **kwargs)
    state.players[player].battle_zone.append(made)
    made.apply_static_effects(state)
    return made


def sealed(made):
    made.seals.append(card("seal card", civs=(N,)))
    return made


def waiting(state):
    return state.effect_stack.awaited_choice


def options(state):
    return list(waiting(state).valid_options) if waiting(state) else []


def choose(state, option):
    actions = get_legal_actions(state)
    if option is None:
        action = next(a for a in actions if a.action_type == ActionType.PASS)
    else:
        action = next(a for a in actions if a.target_uid == option)
    return execute_action(state, action)


def decline_all(state):
    while waiting(state):
        state = choose(state, None) if waiting(state).min_choices == 0 else \
            choose(state, options(state)[0])
    return state


def put(state, definition, player=0, base=None):
    held = hand(state, player, definition)
    move_hand_to_battle(state, player, held.uid, evolution_base_uid=base)
    return resolve_pending_triggers(state)


def attack(state, attacker, target=None):
    action = next(a for a in get_legal_actions(state)
                  if a.card_uid == attacker.uid and (
                      a.action_type == ActionType.ATTACK_PLAYER if target is None
                      else a.target_uid == target.uid))
    return execute_action(state, action)


def on_field(state, player=0):
    return [c.definition.name for c in state.players[player].battle_zone]


print("\n== Every Deck 6 card has its abilities")
deck_file = Path(__file__).resolve().parents[1] / "decks" / "training_decks_5_6.json"
deck6 = json.loads(deck_file.read_text(encoding="utf-8"))["players"][1]
slugs = [*deck6["main"], *deck6["hyperspatial"]]
check("The deck file lists 16 different cards", len(slugs) == 16, str(len(slugs)))
check("All of them are scripted", all(s in SCRIPTS for s in slugs),
      str([s for s in slugs if s not in SCRIPTS]))

print("\n== Seals")
s = make_state()
victim = creature(s, 1, card("victim", keywords=(Keyword.BLOCKER,), civs=(D,)))
other = creature(s, 1, card("other", civs=(W,)))
deck_before = len(foe(s).deck)
s = put(s, redzone_x(), base=creature(s, 0, card("base")).uid)
s = choose(s, victim.uid)
target = foe(s).find_creature(victim.uid)
check("A seal is the top card of its owner's deck, face down",
      len(target.seals) == 1 and len(foe(s).deck) == deck_before - 1)
check("A sealed creature cannot block, attack or use abilities",
      not target.is_blocker() and not target.can_attack(ignore_sickness=True)
      and not target.has_keyword(Keyword.BLOCKER))
target.is_tapped = True
foe(s).untap_all()
check("A sealed creature is not untapped", target.is_tapped)
s2 = put(s.copy(), basara_hole() if False else redzone_x(),
         base=creature(s, 0, card("base2")).uid) if False else None
s = make_state()
a = sealed(creature(s, 1, card("sealed dark", civs=(D,))))
b = sealed(creature(s, 1, card("sealed water", civs=(W,))))
s.turn_info.active_player = 1
s = put(s, card("plain dark creature", civs=(D,)), player=1)
check("A creature that is no Command removes no seal",
      all(c.seals for c in foe(s).battle_zone if c.uid in (a.uid, b.uid)))
s = put(s, command("dark command", civs=(D,)), player=1)
s = resolve_pending_triggers(check_state_based_actions(s))
check("A Command removes a seal from a card of its civilization",
      not foe(s).find_creature(a.uid).seals and foe(s).find_creature(b.uid).seals)
s = make_state()
a = sealed(creature(s, 0, card("one", civs=(D,))))
b = sealed(creature(s, 0, card("two", civs=(D,))))
s = put(s, command("dark command", civs=(D,)))
check("With two choices the owner picks which seal to remove",
      waiting(s) and sorted(options(s)) == sorted([a.uid, b.uid]))
s = choose(s, b.uid)
check("Only one seal is removed", me(s).find_creature(a.uid).seals
      and not me(s).find_creature(b.uid).seals)

print("\n== Blackzone and the Invasions")
s = make_state()
low1 = creature(s, 1, card("low1", power=2000))
low2 = creature(s, 1, card("low2", power=2000))
high = creature(s, 1, card("high", power=9000))
s = put(s, blackzone(), base=creature(s, 0, card("dark base")).uid)
check("Blackzone seals every creature with the lowest power",
      [bool(c.seals) for c in foe(s).battle_zone] == [True, True, False])

s = make_state(Phase.ATTACK)
runner = creature(s, 0, command("runner", civs=(D,)))
enemy = creature(s, 1, card("enemy", power=9000))
dead = grave(s, 0, deadzone())
s = attack(s, runner)
check("Deadzone invades from the graveyard", dead.uid in options(s))
s = choose(s, dead.uid)
s = check_state_based_actions(decline_all(s))
check("It goes on the attacker, and its put ability gives -9000",
      on_field(s) == ["Deadzone"] and "enemy" in [c.definition.name for c in foe(s).graveyard]
      and s.attack_context.attacker_uid == runner.uid)

s = make_state(Phase.ATTACK)
runner = creature(s, 0, command("water runner", civs=(W,)))
hand(s, 0, blackzone())
s = attack(s, runner)
check("No Invasion for a Command of another civilization", waiting(s) is None)

s = make_state(Phase.ATTACK)
runner = creature(s, 0, command("fire runner", civs=(F,)))
dead_formula = grave(s, 0, formula())
held = hand(s, 0, formula())
s = attack(s, runner)
check("Redzone Formula invades from the hand only", options(s) == [held.uid], str(options(s)))
s = choose(s, held.uid)
top = me(s).find_creature(runner.uid)
check("It has double breaker and stops Guard Strike while attacking",
      top.shields_broken_on_attack() == 2)
shield = ShieldCard(card("g strike", keywords=(Keyword.G_STRIKE,)))
probe = s.copy()
probe.turn_info.phase = Phase.END_OF_ATTACK
probe.effect_stack.add_shield_trigger(1, shield)
check("Guard Strike is not offered",
      not any(a.action_type == ActionType.USE_G_STRIKE for a in get_legal_actions(probe)))
control = probe.copy()
control.players[0].find_creature(runner.uid).definition = card("ordinary attacker")
check("(It would be offered against another attacker)",
      any(a.action_type == ActionType.USE_G_STRIKE for a in get_legal_actions(control)))
for _ in range(30):
    if s.current_phase == Phase.ATTACK and s.attack_context is None:
        break
    s = execute_action(s, get_legal_actions(s)[0])
top = me(s).find_creature(runner.uid)
check("After its first attack it untaps and loses its top card",
      top is not None and not top.is_tapped and top.definition.name == "fire runner"
      and "Formula" in [c.definition.name for c in me(s).graveyard],
      f"{top.definition.name if top else None} phase={s.current_phase.name}")

print("\n== Redzone X, Temporal Forbidden (Hyperspatial)")
s = make_state(Phase.ATTACK)
cheap = creature(s, 0, command("cheap command", civs=(D,), cost=4))
space(s, 0, temporal())
s = attack(s, cheap)
check("Parallel Invasion needs a Command costing 5 or more", waiting(s) is None)
s = make_state(Phase.ATTACK)
big = creature(s, 0, command("big command", civs=(D,), cost=5))
enemy = creature(s, 1, card("enemy", power=9000))
spare = hand(s, 0, card("spare"))
waiting_card = space(s, 0, temporal())
s = attack(s, big)
s = choose(s, waiting_card.uid)
s = check_state_based_actions(decline_all(s))
check("It comes from the Hyperspatial Zone onto the attacker",
      on_field(s) == ["Redzone X Temporal"] and not me(s).hyperspatial_zone)
check("Put on a non-evolution creature: discard, then -9000",
      not me(s).hand and not foe(s).battle_zone)
bounced = s.copy()
move_battle_to_zone(bounced, 0, big.uid, reason="returned", to_zone="hand")
bounced = check_state_based_actions(bounced)
check("Leaving, it goes back to Hyperspatial and the card under it to the hand",
      [c.definition.name for c in me(bounced).hyperspatial_zone] == ["Redzone X Temporal"]
      and [c.definition.name for c in me(bounced).hand] == ["big command"])
s.attack_context = None
s.turn_info.phase = Phase.START_OF_TURN
_start_turn(s)
s = resolve_pending_triggers(s)
top = me(s).find_creature(big.uid)
check("Meteorburn Awaken: the cards under go to the graveyard and it turns over",
      top.definition.name == "Redzone Basara, Final Awakened" and not top.evolution_stack
      and "big command" in [c.definition.name for c in me(s).graveyard])
check("The awakened side has its own power and triple breaker",
      top.compute_power(s) == 15000 and top.shields_broken_on_attack() == 3)
s.turn_info.phase = Phase.ATTACK
for n in range(3):
    hand(s, 1, card(f"their {n}"))
s = attack(s, top)
s = choose(s, "mode:discard_two")
s = decline_all(s)
check("Basara: the opponent discards 2", len(foe(s).hand) == 1, str(len(foe(s).hand)))
move_battle_to_graveyard(s, 0, big.uid)
s = check_state_based_actions(s)
check("Leaving, the front side returns to the Hyperspatial Zone",
      [c.definition.name for c in me(s).hyperspatial_zone] == ["Redzone X Temporal"])

print("\n== Hyperspatial Basara Hole and Black X")
s = make_state()
hole = basara_hole()
check("No Shield Trigger without a darkness or fire Command",
      not shield_has_trigger(s, 0, hole))
creature(s, 0, command(civs=(F,)))
check("Shield Trigger with one", shield_has_trigger(s, 0, hole))
s = make_state()
mana(s, 0, 6)
enemy = creature(s, 1, card("enemy"))
bx = space(s, 0, black_x())
red_temporal = space(s, 0, temporal())
held = hand(s, 0, hole)
s = execute_action(s, next(a for a in get_legal_actions(s)
                           if a.card_uid == held.uid and a.action_type == ActionType.CAST_SPELL))
s = decline_all(s) if waiting(s) and enemy.uid not in options(s) else s
check("An evolution Psychic needs a creature to go on, so only Black X is offered",
      "Black X" in on_field(s), str(on_field(s)))
check("Basara Hole seals the creature", foe(s).find_creature(enemy.uid).seals)
check("The Psychic was put, not summoned, for no cost", me(s).free_creature_this_turn)

s = make_state()
bx_creature = creature(s, 1, black_x())
plain = creature(s, 1, card("plain"))


def choosable(state, cost):
    spell = card("probe", cost, slug="Redzone_X,_Forbidden_Lightning_Sonic", subtype=EVO)
    probe_state = state.copy()
    probe_state = put(probe_state, spell, base=creature(probe_state, 0, card("b")).uid)
    if waiting(probe_state):
        return options(probe_state)
    return [c.uid for c in probe_state.players[1].battle_zone if c.seals]


check("Abilities costing 5 or less can't choose Black X",
      choosable(s, 5) == [plain.uid], str(choosable(s, 5)))
check("Costlier ones can", sorted(choosable(s, 6)) == sorted([plain.uid, bx_creature.uid]))
s = make_state()
bx_creature = creature(s, 0, black_x())
sealed(creature(s, 1, card("their sealed")))
dead = grave(s, 0, command("dead command", civs=(F,)))
_start_turn(s)
s = resolve_pending_triggers(s)
top = me(s).find_creature(bx_creature.uid)
check("Black X turns into Dokindam BLACK when the opponent has a seal",
      top.definition.name.startswith("Dokindam BLACK") and top.compute_power(s) == 99999)
s.turn_info.phase = Phase.ATTACK
s = attack(s, top)
s = decline_all(s)
check("Dokindam BLACK summons a Command from the graveyard when attacking",
      "dead command" in on_field(s))

print("\n== STARSCREAM")


def judge_state(mine_cost, theirs_cost):
    state = make_state(Phase.ATTACK)
    me(state).deck.insert(0, card("my top", mine_cost))
    foe(state).deck.insert(0, card("their top", theirs_cost))
    made = creature(state, 0, starscream())
    return attack(state, made), made


s, scream = judge_state(5, 2)
check("Winning Gachinko Judge turns it to BOT MODE",
      me(s).find_creature(scream.uid).definition.name == "STARSCREAM -BOT MODE-")
s, scream = judge_state(1, 5)
check("Losing leaves it", me(s).find_creature(scream.uid).definition.name == "STARSCREAM ALT")
s = make_state(Phase.ATTACK)
alt = starscream()
bot = creature(s, 1, back_face(alt), is_tapped=True)
hitter = creature(s, 0, card("hitter", power=9000))
s = attack(s, hitter, bot)
check("An attacked BOT MODE may turn back", waiting(s) and waiting(s).player == 1)
s = choose(s, "yes")
flipped = foe(s).find_creature(bot.uid)
check("It turns to ALT MODE, untaps and the attack stops",
      flipped.definition.name == "STARSCREAM ALT" and not flipped.is_tapped
      and s.current_phase == Phase.END_OF_ATTACK)
for _ in range(5):
    if s.attack_context is None:
        break
    s = execute_action(s, get_legal_actions(s)[0])
check("No battle happens", foe(s).find_creature(bot.uid) is not None)

print("\n== The Red / Hyperspatial Kill Hole")
s = make_state()
mana(s, 0, 3, F)
small_blocker = creature(s, 1, card("small blocker", power=4000, keywords=(Keyword.BLOCKER,)))
big_blocker = creature(s, 1, card("big blocker", power=5000, keywords=(Keyword.BLOCKER,)))
scream_card = space(s, 0, starscream())
space(s, 0, black_x())
held = hand(s, 0, red())
s = execute_action(s, next(a for a in get_legal_actions(s) if a.card_uid == held.uid
                           and a.get_extra().get("twinpact_spell")))
s = decline_all(s)
check("Kill Hole destroys a blocker with 4000 or less only",
      on_field(s, 1) == ["big blocker"])
check("It puts a fire Psychic costing 4 or less", on_field(s) == ["STARSCREAM ALT"])
check("The Red has speed attacker", red().has_keyword(SA))

print("\n== Dorbro / Bone Dance Charger")
s = make_state()
mana(s, 0, 3, D)
held = hand(s, 0, dorbro())
s = execute_action(s, next(a for a in get_legal_actions(s) if a.card_uid == held.uid
                           and a.get_extra().get("twinpact_spell")))
check("Bone Dance Charger mills 2 and goes into the mana zone",
      len(me(s).graveyard) == 2 and "Dorbro" in [m.definition.name for m in me(s).mana_zone])
check("Dorbro is a blocker with Shield Trigger",
      dorbro().has_keyword(Keyword.BLOCKER) and shield_has_trigger(s, 0, dorbro()))
s = make_state(Phase.BATTLE)
mine = creature(s, 0, card("weak", power=1000), is_tapped=True)
wall = creature(s, 1, dorbro())
s.attack_context = AttackContext(attacker_uid=mine.uid, attacker_player=0,
                                 target_type="creature", target_uid=wall.uid)
s = execute_action(s, get_legal_actions(s)[-1])
s = resolve_pending_triggers(s)
check("After winning a battle it is destroyed too",
      not me(s).battle_zone and not foe(s).battle_zone, f"{on_field(s)} {on_field(s, 1)}")

print("\n== Redtron / Forbidden Hand")
s = make_state()
mana(s, 0, 3, F)
held = hand(s, 0, redtron())
spare = hand(s, 0, card("spare"))
prey = creature(s, 1, card("prey", power=4000))
summons = [a for a in get_legal_actions(s) if a.card_uid == held.uid
           and a.action_type == ActionType.SUMMON_CREATURE]
check("With only 3 mana it can be summoned by discarding a card",
      summons and all(a.get_extra().get("discard_to_summon") == spare.uid for a in summons))
s = execute_action(s, summons[0])
check("Its put ability offers a battle", prey.uid in options(s))
s = check_state_based_actions(choose(s, prey.uid))
check("The creature it battles loses", not foe(s).battle_zone and on_field(s) == ["Redtron"]
      and "spare" in [c.definition.name for c in me(s).graveyard])
s = make_state()
creature(s, 1, card("huge", power=15000))
target = creature(s, 1, card("fits", power=9999))
held = hand(s, 0, redtron())
execute_free_from_hand(s, 0, held.uid, reason="shield_trigger")
s = decline_all(resolve_pending_triggers(s))
check("As a Shield Trigger it casts Forbidden Hand, which destroys 9999 or less",
      on_field(s, 1) == ["huge"] and not me(s).battle_zone)

print("\n== Evil Heat, The Black V, The ZERO, Dorhakaba")
s = make_state()
old = grave(s, 0, card("old creature"))
s = put(s, card("Evil Heat", 5, 4000, "Evil_Heat,_Screaming_Demon_Dragon", (D, F)))
s = choose(s, old.uid) if waiting(s) else s
check("Evil Heat mills 1 and returns a creature",
      "old creature" in [c.definition.name for c in me(s).hand]
      and len(me(s).graveyard) == 1)
s = make_state(Phase.ATTACK)
lose = hand(s, 1, card("lose me"))
hand(s, 1, card("keep me"))
black_v = creature(s, 0, card("Black V", 4, 3000, "The_Black_V,_Roaring_Sound", (D, F)))
s = attack(s, black_v)
check("The Black V: the opponent chooses what to discard", waiting(s).player == 1)
s = choose(s, lose.uid)
check("It is discarded", [c.definition.name for c in foe(s).hand] == ["keep me"])

zero = card("The ZERO", 4, 5000, "The_ZERO,_Black_Speed", (D,))
s = make_state(Phase.END_OF_TURN)
s.turn_info.active_player = 1
held = hand(s, 0, zero)
s = put(s, card("paid creature"), player=1)
foe(s).free_creature_this_turn = False
_trigger_turn_end(s)
s = resolve_pending_triggers(s)
check("ZERO is not offered if nothing was put for free", waiting(s) is None)
s = make_state(Phase.END_OF_TURN)
s.turn_info.active_player = 1
held = hand(s, 0, zero)
s = put(s, card("free creature"), player=1)
_trigger_turn_end(s)
s = resolve_pending_triggers(s)
check("ZERO is offered after a free creature", held.uid in options(s))
s = choose(s, held.uid)
check("It is put into the battle zone", on_field(s) == ["The ZERO"])

dorhakaba = card("Dorhakaba", 5, 3000, "Dorhakaba,_Final_Forbidden_Delta", (D, F), SONIC)
s = make_state()
mana(s, 0, 5)
dead = grave(s, 0, dorhakaba)
check("Without a Field it cannot be summoned from the graveyard",
      not any(a.card_uid == dead.uid for a in get_legal_actions(s)))
creature(s, 0, card("a field", 2, card_type=CardType.FIELD))
check("With a Field it can", any(a.card_uid == dead.uid for a in get_legal_actions(s)))

print("\n== Redzone Z")
s = make_state(Phase.ATTACK)
mana(s, 0, 4, F)
hitter = creature(s, 0, card("hitter", civs=(N,)))
held = hand(s, 0, redzone_z())
s = attack(s, hitter)
check("Danger Dash is offered when your creature attacks",
      waiting(s) and all(str(o).startswith("dash:") for o in options(s)), str(options(s)))
plain_option = next(o for o in options(s) if o.startswith("dash:-:"))
onto_option = next(o for o in options(s) if o.startswith(f"dash:{hitter.uid}:"))
alone = choose(s, plain_option)
check("It can be paid for and summoned by itself",
      sorted(on_field(alone)) == ["Redzone Z", "hitter"]
      and all(m.is_tapped for m in me(alone).mana_zone))
onto = choose(s, onto_option)
check("As G-NEO it can go on a nature creature and keep attacking",
      on_field(onto) == ["Redzone Z"] and me(onto).battle_zone[0].is_tapped)

s = make_state()
creature(s, 0, redzone_z())
s = put(s, card("their creature"), player=1)
check("Without another fire Command their creatures enter normally",
      on_field(s, 1) == ["their creature"])
creature(s, 0, command("fire command", civs=(F,)))
s = put(s, card("blocked creature"), player=1)
check("On your turn, with one, their creature goes to the graveyard",
      "blocked creature" in [c.definition.name for c in foe(s).graveyard])
s.turn_info.active_player = 1
s = put(s, card("later creature"), player=1)
check("On their own turn it does not", "later creature" in on_field(s, 1))
s = make_state()
creature(s, 0, redzone_z())
gone = foe(s).shield_zone.pop()
foe(s).hand.append(HandCard(gone.definition, uid=gone.uid))
s = resolve_pending_triggers(check_state_based_actions(s))
check("When their shield leaves you may draw", waiting(s) is not None)
s = choose(s, "yes")
check("You draw", len(me(s).hand) == 1)

print("\n== A declared Shield Trigger card that has left the hand")
from core.state import ShieldBreakWindow  # noqa: E402

s = make_state(Phase.END_OF_ATTACK)
gone = hand(s, 1, basara_hole())
s.effect_stack.shield_break_window = ShieldBreakWindow(
    defending_player=1, phase="resolve", declared_s_triggers={gone.uid},
    pending_resolutions=[("s_trigger", gone.uid, "")])
foe(s).hand.remove(gone)  # discarded, or moved, before it could be used
s = execute_action(s, get_legal_actions(s)[0])
check("The game does not wait for it", s.effect_stack.shield_break_window is None)

if FAILURES:
    print(f"\n{len(FAILURES)} check(s) failed: {FAILURES}")
    sys.exit(1)
print("\nAll checks passed")
