"""
tests/test_deck5_cards.py - the cards of Training Deck 5, played through the
engine's legal moves.
"""

import itertools
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.card_scripts import EXTRA_KEYWORDS, REMOVED_KEYWORDS, SCRIPTS, scripted_effects
from core.cards import CardDefinition
from core.continuous_rules import creature_has_race, shield_has_trigger
from core.enums import (
    ActionType, CardSubtype, CardType, Civilization, GameResult, Keyword, Phase,
)
from core.player_state import PlayerState
from core.state import GameState, TurnInfo
from core.zones import Creature, GraveyardCard, HandCard, ManaCard, ShieldCard
from engine.action_executor import execute_action
from engine.action_generator import get_legal_actions
from engine.sba_checker import check_state_based_actions
from engine.shield_resolver import resolve_shield_break_choice
from engine.trigger_resolver import resolve_pending_triggers
from engine.zone_mover import move_battle_to_graveyard, move_battle_to_zone, move_hand_to_battle

FAILURES: list[str] = []
_ids = itertools.count(20000)
D, W, N = Civilization.DARKNESS, Civilization.WATER, Civilization.NATURE


def check(name: str, condition: bool, detail: str = "") -> bool:
    status = "✅ PASS" if condition else "❌ FAIL"
    print(f"{status}: {name}" + (f" - {detail}" if detail else ""))
    if not condition:
        FAILURES.append(name)
    return condition


def card(name, cost=3, power=3000, slug=None, civs=(W,), races=(),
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


# The deck's cards, with their printed details
def jenny():
    return card("Jenny", 4, 1000, "Jenny,_the_Dismantling_Puppet", (D,))


def adamski():
    return card("Adamski", 7, 7000, "Adamski,_S-Rank_Space", (W,),
                ("Magic Command", "S-Rank Invader"), subtype=CardSubtype.EVOLUTION,
                keywords=(Keyword.DOUBLE_BREAKER,))


def wozurek():
    return card("Cyber K Wozurek", 6, 6000, "Cyber_K_Wozurek_/_Wozurek's_Inquisition", (W,))


def george():
    return card("George Barbstein", 4, 3000, "George_Barbstein_/_Ghost_Touch", (D,))


def takonchu():
    return card("Takonchu", 5, 5000, "Takonchu,_Space", (W,), ("Magic Command", "Invader"))


def spell(slug, cost, civs=(W,), **kwargs):
    return card(slug, cost, slug=slug, civs=civs, card_type=CardType.SPELL, **kwargs)


def gr(slug, cost, power, civs=(W,)):
    return card(slug, cost, power, slug, civs, subtype=CardSubtype.GACHARANGE)


def make_state(phase=Phase.MAIN, deck=14):
    players = [
        PlayerState(player_index=i, player_name=f"P{i}",
                    deck=[card(f"filler{i}-{n}", civs=(N,)) for n in range(deck)],
                    shield_zone=[ShieldCard(card(f"shield{i}-{n}", civs=(N,)))
                                 for n in range(5)])
        for i in range(2)
    ]
    return GameState(players=players,
                     turn_info=TurnInfo(turn_number=3, active_player=0, phase=phase),
                     game_id="deck5")


def hand(state, player, definition):
    held = HandCard(definition)
    state.players[player].hand.append(held)
    return held


def mana(state, player, count, *civs):
    civs = civs or (W,)
    for number in range(count):
        state.players[player].mana_zone.append(
            ManaCard(card(f"mana{number}", civs=(civs[number % len(civs)],))))


def grave(state, player, definition):
    dead = GraveyardCard(definition=definition, died_from="test", died_on_turn=1)
    state.players[player].graveyard.insert(0, dead)
    return dead


def creature(state, player, definition, **kwargs):
    kwargs.setdefault("has_summoning_sickness", False)
    made = Creature(definition=definition, controller=player, owner=player, **kwargs)
    state.players[player].battle_zone.append(made)
    made.apply_static_effects(state)
    return made


def resolve(state):
    return resolve_pending_triggers(state)


def waiting(state):
    return state.effect_stack.awaited_choice


def options(state):
    choice = waiting(state)
    return list(choice.valid_options) if choice else []


def choose(state, option):
    """Answer the waiting choice. None declines an optional one."""
    actions = get_legal_actions(state)
    if option is None:
        action = next(a for a in actions if a.action_type == ActionType.PASS)
    else:
        action = next(a for a in actions if a.target_uid == option)
    return execute_action(state, action)


def use(state, uid, kind=None, twin=False):
    """Take the first legal way to play the card with this uid."""
    for action in get_legal_actions(state):
        if action.card_uid == uid and (kind is None or action.action_type == kind) \
                and bool(action.get_extra().get("twinpact_spell")) == twin:
            return execute_action(state, action)
    raise AssertionError(f"No legal action for {uid}: {get_legal_actions(state)}")


def cast(state, uid, **kwargs):
    return use(state, uid, ActionType.CAST_SPELL, **kwargs)


def names(cards):
    return [c.definition.name for c in cards]


def me(state):
    return state.players[0]


def foe(state):
    return state.players[1]


print("\n== Every Deck 5 card has its abilities")
deck_file = Path(__file__).resolve().parents[1] / "decks" / "training_decks_5_6.json"
deck5 = json.loads(deck_file.read_text(encoding="utf-8"))["players"][0]
slugs = [*deck5["main"], *deck5["ultra_gr"]]
check("The deck file lists 18 different cards", len(slugs) == 18, str(len(slugs)))
check("All of them are scripted", all(s in SCRIPTS for s in slugs),
      str([s for s in slugs if s not in SCRIPTS]))

print("\n== Simple spells")
s = make_state()
mana(s, 0, 4, D, W)
hand(s, 1, card("their card"))
touch = hand(s, 0, spell("Brain_Touch", 3, (D, W)))
s = cast(s, touch.uid)
check("Brain Touch discards at random and draws",
      not foe(s).hand and len(me(s).hand) == 1 and len(foe(s).graveyard) == 1)

s = make_state()
mana(s, 0, 4, D)
keep, lose = hand(s, 1, card("keep")), hand(s, 1, card("lose"))
dead = grave(s, 0, card("dead one", civs=(D,)))
pital = hand(s, 0, spell("Fakepital", 3, (D,)))
s = cast(s, pital.uid)
check("Fakepital: the opponent chooses what to discard", waiting(s).player == 1)
s = choose(s, lose.uid)
check("Fakepital returns a creature from your graveyard",
      "dead one" in names(me(s).hand) and names(foe(s).hand) == ["keep"])

s = make_state()
mana(s, 0, 7, D, W)
small = creature(s, 1, card("small", 5))
gear = creature(s, 1, card("gear", 3, card_type=CardType.CROSS_GEAR))
big = creature(s, 1, card("big", 6))
wave_go = hand(s, 0, spell("Team_Tech's_Wave_Go!", 7, (D, W)))
base = cast(s, wave_go.uid)
s = choose(base, "mode:bounce_small")
check("Wave Go returns every opposing card costing 5 or less",
      names(foe(s).battle_zone) == ["big"] and sorted(names(foe(s).hand)) == ["gear", "small"])
s = choose(base, "mode:destroy_big")
check("Wave Go destroys a creature costing 6 or more",
      sorted(names(foe(s).battle_zone)) == ["gear", "small"] and "big" in names(foe(s).graveyard))
check("Wave Go has Shield Trigger",
      shield_has_trigger(s, 0, spell("Team_Tech's_Wave_Go!", 7)))

print("\n== Upheaval")
s = make_state()
mana(s, 0, 6, D)
mana(s, 1, 3, N)
mine = hand(s, 0, card("my hand card"))
for n in range(2):
    hand(s, 1, card(f"their hand {n}"))
upheaval = hand(s, 0, spell("Upheaval", 6, (D,)))
mana_names = names(me(s).mana_zone)
s = cast(s, upheaval.uid)
check("Each player's mana goes to hand", sorted(names(me(s).hand)) == sorted(mana_names)
      and len(foe(s).hand) == 3)
check("Each old hand becomes tapped mana",
      names(me(s).mana_zone) == ["my hand card"] and len(foe(s).mana_zone) == 2
      and all(m.is_tapped for m in [*me(s).mana_zone, *foe(s).mana_zone]))

print("\n== Looking at the opponent's hand")
s = make_state()
mana(s, 0, 4, D)
cheap, dear = hand(s, 1, card("cheap", 2)), hand(s, 1, card("dear", 8))
puppet = hand(s, 0, jenny())
s = use(s, puppet.uid, ActionType.SUMMON_CREATURE)
check("Jenny lets you choose from their whole hand",
      waiting(s).player == 0 and sorted(options(s)) == sorted([cheap.uid, dear.uid]))
s = choose(s, dear.uid)
check("The chosen card is discarded", names(foe(s).hand) == ["cheap"])
check("The cards seen are remembered", {cheap.uid, dear.uid} <= s.public_uids)

print("\n== Perfect Water")
water = spell("Perfect_Water", 4)
s = make_state()
check("No Shield Trigger without 4 spells in the graveyard",
      not shield_has_trigger(s, 0, water))
for n in range(4):
    grave(s, 0, spell(f"old spell {n}", 1))
check("Shield Trigger with 4 spells in the graveyard", shield_has_trigger(s, 0, water))
s = make_state()
mana(s, 0, 4)
victim = creature(s, 1, card("victim"))
me(s).ultra_gr_zone = [gr("Southern_A", 2, 1000)]
held = hand(s, 0, water)
s = cast(s, held.uid)
s = choose(s, "mode:gr_summon")
s = choose(s, "mode:gr_summon" if me(s).ultra_gr_zone and waiting(s)
           and "mode:gr_summon" in options(s) else "mode:draw")
check("A mode may be chosen twice; GR summoning from one card works once",
      names(me(s).battle_zone) == ["Southern_A"] and not me(s).ultra_gr_zone)
s = make_state()
mana(s, 0, 4)
victim = creature(s, 1, card("victim"))
held = hand(s, 0, water)
s = cast(s, held.uid)
s = choose(s, "mode:bounce")
s = choose(s, "mode:draw")
if waiting(s):
    s = choose(s, victim.uid)
check("Perfect Water returns a creature and draws",
      "victim" in names(foe(s).hand) and len(me(s).hand) == 1)

print("\n== GR creatures")
s = make_state()
me(s).ultra_gr_zone = [gr("Southern_A", 2, 1000), gr("Southern_A", 2, 1000)]
mana(s, 0, 8)
check("GR creatures cannot be summoned by paying mana",
      not any(a.action_type == ActionType.SUMMON_CREATURE for a in get_legal_actions(s)))
s = make_state()
unit = creature(s, 0, gr("TS-10,_Shell", 3, 1000))
move_battle_to_zone(s, 0, unit.uid, reason="returned", to_zone="hand")
s = check_state_based_actions(s)
check("A GR creature returned to hand goes to the bottom of the GR zone",
      not me(s).hand and names([type("C", (), {"definition": d}) for d in me(s).ultra_gr_zone])
      == ["TS-10,_Shell"])
s = make_state()
unit = creature(s, 0, gr("CX-20,_Energy", 4, 2000))
move_battle_to_graveyard(s, 0, unit.uid)
s = check_state_based_actions(s)
check("A destroyed GR creature goes to the GR zone, not the graveyard",
      not me(s).graveyard and len(me(s).ultra_gr_zone) == 1)


def put(state, definition):
    held = hand(state, 0, definition)
    move_hand_to_battle(state, 0, held.uid)
    return resolve(state)


s = make_state()
mana(s, 0, 2)
s = put(s, gr("TS-10,_Shell", 3, 1000))
s = check_state_based_actions(s)
check("Shell is no blocker below Mana Drive 3",
      not me(s).battle_zone[0].has_keyword(Keyword.BLOCKER))
mana(s, 0, 1)
s = check_state_based_actions(s)
check("Shell is a blocker with Mana Drive 3",
      me(s).battle_zone[0].has_keyword(Keyword.BLOCKER))
s = make_state()
mana(s, 0, 5, N)
for n in range(1):
    grave(s, 0, spell("lost spell", 2))
s = put(s, gr("TE-10,_Salvage", 3, 1000))
check("Mana Drive needs a card of its civilization", waiting(s) is None)
s = make_state()
mana(s, 0, 5)
lost = grave(s, 0, spell("lost spell", 2))
s = put(s, gr("TE-10,_Salvage", 3, 1000))
s = choose(s, lost.uid)
check("Salvage returns a spell", names(me(s).hand) == ["lost spell"])
s = make_state()
mana(s, 0, 6)
s = put(s, gr("CX-20,_Energy", 4, 2000))
s = choose(s, "yes")
check("Energy draws 3", len(me(s).hand) == 3)
s = make_state()
mana(s, 0, 4)
s = put(s, gr("Southern_A", 2, 1000))
s = choose(s, "yes")
s = check_state_based_actions(s)
check("Southern A destroys itself to draw 2, back into the GR zone",
      len(me(s).hand) == 2 and not me(s).battle_zone and len(me(s).ultra_gr_zone) == 1)
s = make_state()
mana(s, 0, 5, D)
target = hand(s, 1, card("target"))
s = put(s, gr("Hei-Nishiki,_Cut", 3, 2000, (D,)))
s = choose(s, "yes")
s = choose(s, target.uid) if waiting(s) else s
check("Hei-Nishiki destroys itself to discard a card you choose",
      not foe(s).hand and not me(s).battle_zone)
s = make_state()
for n in range(3):
    grave(s, 1, card(f"their dead {n}"))
before = len(foe(s).deck)
s = put(s, gr("Poktamatama", 3, 2000, ()))
s = choose(s, "yes")
check("Poktamatama puts their graveyard under their deck",
      not foe(s).graveyard and len(foe(s).deck) == before + 3
      and all(d.name.startswith("their dead") for d in foe(s).deck[-3:]))

print("\n== Way Wave")
s = make_state()
mana(s, 0, 5)
me(s).ultra_gr_zone = [gr("Poktamatama", 3, 2000, ()), gr("Southern_A", 2, 1000)]
old = grave(s, 0, spell("Brain_Touch", 3, (D, W)))
wave = hand(s, 0, card("Way Wave", 5, 5000, "Way_Wave", (W,)))
s = use(s, wave.uid, ActionType.SUMMON_CREATURE)
check("Way Wave may cast a spell from the graveyard when summoned", old.uid in options(s))
s = choose(s, old.uid)
while waiting(s):  # the GR creature's own optional ability
    s = choose(s, None)
check("The first spell of the turn GR summons",
      len(me(s).ultra_gr_zone) == 1 and len(me(s).battle_zone) == 2,
      f"{names(me(s).battle_zone)}")
check("Cast this way the spell returns to the graveyard",
      "Brain_Touch" in names(me(s).graveyard))
again = hand(s, 0, spell("Brain_Touch", 3, (D, W)))
for held_mana in me(s).mana_zone:
    held_mana.untap()
s.players[0].mana_zone.append(ManaCard(card("dark", civs=(D,))))
s = cast(s, again.uid)
while waiting(s):
    s = choose(s, None)
check("A second spell does not GR summon again", len(me(s).ultra_gr_zone) == 1)

print("\n== Exhaust Two Four")
s = make_state()
mana(s, 0, 4)
enemy = creature(s, 1, card("enemy"))
other = creature(s, 1, card("other"))
old = grave(s, 0, spell("cheap spell", 4))
too_dear = grave(s, 0, spell("dear spell", 5))
two_four = hand(s, 0, card("Exhaust", 4, 3000, "Exhaust_Two_Four", (W,)))
s = use(s, two_four.uid, ActionType.SUMMON_CREATURE)
check("Only spells costing 4 or less may be cast", options(s) == [old.uid], str(options(s)))
s = choose(s, old.uid)
check("Casting a spell lets you lock an opposing creature", enemy.uid in options(s))
s = choose(s, enemy.uid)
locked = s.players[1].find_creature(enemy.uid)
check("The locked creature cannot attack", not locked.can_attack(ignore_sickness=True))
check("A spell cast this way goes to the bottom of the deck",
      me(s).deck[-1].name == "cheap spell")

print("\n== Cyber K Wozurek")
s = make_state()
mana(s, 0, 6)
mine_old = grave(s, 0, spell("my spell", 2))
theirs_old = grave(s, 1, spell("their spell", 3))
big_old = grave(s, 1, spell("big spell", 4))
woz = hand(s, 0, wozurek())
s = use(s, woz.uid, ActionType.SUMMON_CREATURE)
check("It has double breaker", me(s).battle_zone[0].shields_broken_on_attack() == 2)
check("It may use spells costing 3 or less from either graveyard",
      sorted(options(s)) == sorted([mine_old.uid, theirs_old.uid]), str(options(s)))
s = choose(s, theirs_old.uid)
s = choose(s, mine_old.uid) if waiting(s) else s
check("Both go to the bottom of their owners' decks",
      foe(s).deck[-1].name == "their spell" and me(s).deck[-1].name == "my spell")
s = make_state()
mana(s, 0, 2, D)
low, high = hand(s, 1, card("low", 3)), hand(s, 1, card("high", 4))
woz = hand(s, 0, wozurek())
s = cast(s, woz.uid, twin=True)
check("Wozurek's Inquisition discards a card costing 3 or less, chosen by you",
      names(foe(s).hand) == ["high"], str(names(foe(s).hand)))
check("The Twinpact card goes to the graveyard", "Cyber K Wozurek" in names(me(s).graveyard))

print("\n== George Barbstein")
s = make_state()
mana(s, 0, 2, D)
hand(s, 1, card("random one"))
hit = creature(s, 1, card("hit", power=3000))
barb = creature(s, 0, george())
touch = hand(s, 0, george())
s = cast(s, touch.uid, twin=True)
check("Ghost Touch discards at random", not foe(s).hand)
check("George punishes the discard with -3000", waiting(s) is None
      or hit.uid in options(s))
s = choose(s, hit.uid) if waiting(s) else s
s = check_state_based_actions(s)
check("A creature reduced to 0 power is destroyed", "hit" in names(foe(s).graveyard))

s = make_state(Phase.ATTACK)
hand(s, 1, card("burst target"))
barb = creature(s, 0, george())
s = execute_action(s, next(a for a in get_legal_actions(s)
                           if a.action_type == ActionType.ATTACK_PLAYER))
check("Smash Burst offers the spell side on attack", waiting(s) is not None)
s = choose(s, "yes")
while waiting(s):
    s = choose(s, options(s)[0])
check("Smash Burst casts Ghost Touch and George stays",
      not foe(s).hand and names(me(s).battle_zone) == ["George Barbstein"]
      and not me(s).resolving and me(s).spells_cast_this_turn == 1)

s = make_state()
broken = ShieldCard(george())
check("A broken George has Shield Trigger", shield_has_trigger(s, 0, broken.definition))
from engine.shield_break_window import execute_free_from_hand  # noqa: E402

held = hand(s, 0, george())
hand(s, 1, card("to lose"))
execute_free_from_hand(s, 0, held.uid, reason="shield_trigger")
s = resolve(s)
check("Its Shield Trigger casts Ghost Touch, not the creature",
      not me(s).battle_zone and not foe(s).hand and "George Barbstein" in names(me(s).graveyard))

print("\n== Takonchu, Space")
s = make_state()
tako = creature(s, 0, takonchu())
fish = creature(s, 0, card("fish", civs=(W,)))
shade = creature(s, 0, card("shade", civs=(D,)))
check("Your water creatures are Magic Commands",
      creature_has_race(s, fish, "Command") and not creature_has_race(s, shade, "Command"))
s = make_state()
s.turn_info.active_player = 1
tako = creature(s, 0, takonchu())
move_battle_to_graveyard(s, 0, tako.uid, reason="effect")
s = check_state_based_actions(s)
check("On the opponent's turn it survives and they draw 5",
      names(me(s).battle_zone) == ["Takonchu"] and len(foe(s).hand) == 5)
check("It gets +5000 power", me(s).battle_zone[0].compute_power(s) == 10000)
s = make_state()
tako = creature(s, 0, takonchu())
move_battle_to_graveyard(s, 0, tako.uid, reason="effect")
check("On your own turn it is destroyed normally",
      not me(s).battle_zone and not foe(s).hand)
s = make_state()
s.turn_info.active_player = 1
tako = creature(s, 0, takonchu())
from core.zones import PowerModifier  # noqa: E402

tako.power_modifiers.append(PowerModifier(amount=-20000, source_uid="x", duration="until_end_of_turn"))
s = resolve(check_state_based_actions(s))
check("At 0 power even with +5000 it is destroyed, drawing once",
      not me(s).battle_zone and len(foe(s).hand) == 5, f"{len(foe(s).hand)} drawn")

print("\n== Adamski, S-Rank Space")
s = make_state(Phase.ATTACK)
fish = creature(s, 0, card("water command", civs=(W,), races=("Magic Command",)))
adam = hand(s, 0, adamski())
s = execute_action(s, next(a for a in get_legal_actions(s)
                           if a.action_type == ActionType.ATTACK_PLAYER))
check("Invasion is offered when a water command attacks",
      waiting(s) is not None and adam.uid in options(s))
declined = choose(s, None)
check("It may be declined", len(declined.players[0].hand) == 1)
s = choose(s, adam.uid)
top = me(s).battle_zone[0]
check("Adamski goes on the attacker and keeps attacking",
      top.definition.name == "Adamski" and top.uid == fish.uid and top.is_tapped
      and s.attack_context.attacker_uid == fish.uid and len(top.evolution_stack) == 1)
check("It cannot be blocked", not top.can_be_blocked())

s = make_state(Phase.ATTACK)
fish = creature(s, 0, card("plain water", civs=(W,)))
hand(s, 0, adamski())
s = execute_action(s, next(a for a in get_legal_actions(s)
                           if a.action_type == ActionType.ATTACK_PLAYER))
check("No Invasion without a Command", waiting(s) is None)
s = make_state(Phase.ATTACK)
creature(s, 0, takonchu())
fish = creature(s, 0, card("plain water", civs=(W,)))
adam = hand(s, 0, adamski())
s = execute_action(s, next(a for a in get_legal_actions(s)
                           if a.action_type == ActionType.ATTACK_PLAYER
                           and a.card_uid == fish.uid))
check("Takonchu's granted race allows the Invasion", adam.uid in options(s))
s = make_state(Phase.ATTACK)
fish = creature(s, 0, card("water command", civs=(W,), races=("Magic Command",)))
waiting_adam = creature(s, 0, adamski())
s = execute_action(s, next(a for a in get_legal_actions(s)
                           if a.action_type == ActionType.ATTACK_PLAYER
                           and a.card_uid == fish.uid))
s = choose(s, waiting_adam.uid)
check("S-Rank Invasion also works from the battle zone",
      len(me(s).battle_zone) == 1 and me(s).battle_zone[0].definition.name == "Adamski")

s = make_state(Phase.DIRECT_ATTACK)
adam = creature(s, 0, adamski(), is_tapped=True)
from core.state import AttackContext  # noqa: E402

s.attack_context = AttackContext(attacker_uid=adam.uid, attacker_player=0,
                                 target_type="player", target_uid="player_1")
deck_before = len(foe(s).deck)
after = resolve_shield_break_choice(s, 0)
if after.turn_info.phase == Phase.DIRECT_ATTACK:
    after = resolve_shield_break_choice(after, 1)
check("Instead of breaking 2 shields, 4 deck cards go to their graveyard",
      len(foe(after).shield_zone) == 5 and len(foe(after).graveyard) == 4
      and len(foe(after).deck) == deck_before - 4,
      f"shields={len(foe(after).shield_zone)} grave={len(foe(after).graveyard)}")
check("Evolving Adamski needs a water creature",
      [c.definition.name for c in
       __import__("engine.evolution_rules", fromlist=["x"]).get_valid_evolution_bases(
           adamski(), [Creature(card("w", civs=(W,))), Creature(card("d", civs=(D,)))])]
      == ["w"])
check("The game is still running", after.result == GameResult.IN_PROGRESS)

if FAILURES:
    print(f"\n{len(FAILURES)} check(s) failed: {FAILURES}")
    sys.exit(1)
print("\nAll checks passed")
