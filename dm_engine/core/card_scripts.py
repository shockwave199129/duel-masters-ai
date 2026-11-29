"""
core/card_scripts.py — hand-written abilities for cards the parsed format cannot express.

A scripted card's abilities replace its parsed effects. Each ability is a list of
steps; a step is (operation, parameters) and is run by engine/card_script_runner.py.
Steps are plain data, so a game paused on a player choice can still be copied.

Abilities that are not implemented yet are listed in UNSUPPORTED. They do nothing,
which is safer than running a wrong parsed effect. Cards are keyed by database slug.

This module holds data only and must not import the engine.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.cards import CardEffect
from core.enums import (
    INFINITY, Civilization, EffectAction, EffectType, Keyword, TriggerEvent,
)

PUT = TriggerEvent.ON_ENTER_BATTLE_ZONE
ATTACK = TriggerEvent.ON_ATTACK
DESTROYED = TriggerEvent.ON_DESTROY
CAST = TriggerEvent.ON_CAST
SUMMON = TriggerEvent.ON_SUMMON
TURN_END = TriggerEvent.END_OF_TURN
# Not a game event the trigger registry knows: the engine queues it by its key
EX_LIFE_SHIELD_LEFT = TriggerEvent.NONE
EX_LIFE_SHIELD_LEFT_KEY = "ex_life_shield_left"


@dataclass(frozen=True)
class Ability:
    key: str
    event: TriggerEvent
    steps: tuple[tuple[str, dict], ...]
    text: str
    # Whose event runs it: "self" (this card), "own_abyss" (any of your Abyss
    # creatures), "own_dragon_summon", "own_turn_end", "own_cast" (any spell you cast while this is in the battle zone) or
    # "own_turn_end_after_cast" (the end of your turn, if you cast a spell that turn)
    watch: str = "self"


def _draw(count, who="self"):
    return ("draw", {"count": count, "who": who})


def _mill(count):
    return ("mill", {"count": count})


def _reanimate(max_cost, kind="creature", optional=False):
    return ("reanimate", {"max_cost": max_cost, "kind": kind, "optional": optional})


def _to_mana(count=1, tapped=False):
    return ("deck_to_mana", {"count": count, "tapped": tapped})


def _debuff(amount):
    return ("debuff", {"amount": amount})


_MAY_MILL_2 = (("may", {"then": [_mill(2)], "prompt": "Put the top 2 cards into your graveyard?"}),)

ATER_MODES = {
    "mode:weaken": [_debuff(-4000)],
    "mode:mill": [_mill(4)],
    "mode:reanimate": [_reanimate(4)],
}

TRIPLE_THREE_MODES = {
    "mode:tap": [("tap_opposing", {"left": 3})],
    "mode:draw": [_draw(3)],
    "mode:discount": [("next_creature_discount", {"amount": 3})],
}


PETENCY_MODES = {
    "mode:draw_discard": [_draw(2), ("discard_own", {"count": 1})],
    "mode:shield_trigger": [("play_from_graveyard",
                             {"max_cost": None, "kind": "shield_trigger", "optional": False})],
    "mode:shieldify": [("shieldify_creature", {})],
}

_ENDLESS_STEPS = (
    ("may", {"then": [_draw(1)], "prompt": "Draw a card?"}),
    ("put_under_from_hand", {}),
)

# Abilities the engine queues itself, found by key
QUEUED = TriggerEvent.NONE
FREE_PLAY_KEY = "free_play"
HAND_TURN_END_KEY = "from_hand_at_turn_end"
# A card with a Super Shield Trigger has an ability with this key
SUPER_SHIELD_TRIGGER_KEY = "super_shield_trigger"

_ZADAN_PLAY = (("play_from_graveyard", {
    "max_cost": "graveyard", "kind": "darkness", "optional": True,
    # "use its Super Shield Trigger ability as if you had no shields"
    "super_as_if_no_shields": True,
}),)

def _mana_drive(count, civilization, *steps):
    """"Mana Drive N": only with N mana cards, one or more of that civilization."""
    return ("mana_drive", {"count": count, "civilization": civilization, "then": list(steps)})


def _may(prompt, *steps):
    return ("may", {"prompt": prompt, "then": list(steps)})


def _look_and_discard(max_cost=None):
    """Look at the opponent's hand and choose a card for them to discard."""
    return ("look_and_discard", {"max_cost": max_cost})


GR_SUMMON = ("gr_summon", {})

PERFECT_WATER_MODES = {
    "mode:draw": [_draw(1)],
    "mode:gr_summon": [GR_SUMMON],
    "mode:bounce": [("bounce_opposing", {})],
}
WAVE_GO_MODES = {
    "mode:bounce_small": [("bounce_opposing_cards", {"max_cost": 5})],
    "mode:destroy_big": [("destroy", {"max_cost": None, "min_cost": 6, "optional": False})],
}

def _seal_opposing():
    return ("seal_opposing", {})


def _put_psychic(*limits):
    """Put a Psychic Creature from your Hyperspatial Zone: (most cost, civilizations or None)."""
    return ("put_psychic", {"limits": [list(limit) for limit in limits]})


_FIRE_DARK = frozenset({Civilization.DARKNESS, Civilization.FIRE})
_FIRE_NATURE = frozenset({Civilization.FIRE, Civilization.NATURE})
# Rules text asks the player about a card at the start of their turn
TURN_START_KEY = "turn_start"
# Asked of the creature being attacked, as the attack is declared
ATTACKED_KEY = "attacked"

BASARA_MODES = {
    "mode:discard_two": [("opponent_discards", {"count": 2})],
    "mode:seal": [_seal_opposing()],
}

SCRIPTS: dict[str, tuple[Ability, ...]] = {
    # Not cards: effects the rules themselves create
    "_rules": (
        Ability("finish_spell", QUEUED, (("finish_spell", {}),),
                "The spell finishes resolving."),
        Ability("last_burst", QUEUED, (("last_burst", {}),),
                "You may cast this card's spell side for no cost."),
        Ability("decide_loss", QUEUED, (("decide_loss", {}),),
                "You would lose the game. Replace it?"),
        Ability("g_strike", QUEUED, (("g_strike", {}),),
                "G-Strike: choose an opposing creature. It can't attack this turn."),
        Ability("decide_leave", QUEUED, (("decide_leave", {}),),
                "Choose how this creature leaves."),
        Ability("invade", QUEUED, (("invade", {}),),
                "Invasion: you may put this card onto your attacking creature."),
        Ability("danger_dash", QUEUED, (("danger_dash", {}),),
                "Dedede Danger Dash: you may pay to play this card from your hand."),
        Ability("remove_seal", QUEUED, (("remove_seal", {}),),
                "A Command entered: put one seal into your graveyard."),
    ),
    # ── Deck 6 ──
    "Blackzone,_Forbidden_Lightning_Sonic": (
        Ability("put", PUT, (("seal_lowest_power", {}),),
                "Your opponent puts a seal on all their creatures with the lowest power."),
    ),
    "Deadzone,_S-Rank_Zombie": (
        Ability("put", PUT, (_debuff(-9000),),
                "An opposing creature gets -9000 power until the end of the turn."),
    ),
    "Dorbro,_Final_Forbidden_Gamma_/_Bone_Dance_Charger": (
        Ability("twin_spell", QUEUED, (_mill(2),),
                "Bone Dance Charger: put your top 2 cards into your graveyard."),
        Ability("won_battle", TriggerEvent.ON_WIN_BATTLE, (("destroy_self", {}),),
                "When this wins a battle, destroy it."),
    ),
    "Dorhakaba,_Final_Forbidden_Delta": (),  # see SUMMON_FROM_GRAVEYARD_WITH_FIELD
    "Evil_Heat,_Screaming_Demon_Dragon": (
        Ability("put", PUT, (_mill(1), ("return_from_graveyard",
                                        {"kind": "creature", "optional": False})),
                "Put your top card into your graveyard, then return a creature from it to hand."),
    ),
    "Final_Forbidden_Redtron,_D2V3_/_Forbidden_Hand": (
        Ability("twin_spell", QUEUED,
                (("destroy", {"max_cost": None, "max_power": 9999, "optional": False}),
                 ("if_field", {"then": [_seal_opposing()]})),
                "Forbidden Hand: destroy an opposing creature with power 9999 or less; with a "
                "field, seal one."),
        Ability("put", PUT, (("may_battle", {}),),
                "You may choose an opposing creature; this and that creature battle."),
    ),
    "Hyperspatial_Basara_Hole": (
        Ability("cast", CAST, (_seal_opposing(), _put_psychic((9, _FIRE_DARK))),
                "Seal an opposing creature. Put a darkness or fire Psychic Creature costing 9 "
                "or less."),
    ),
    "Redzone_Formula,_Overlordless_Invasion": (),  # see UNTAPS_AFTER_FIRST_ATTACK
    "Redzone_X,_Forbidden_Lightning_Sonic": (
        Ability("put", PUT, (_seal_opposing(),), "Seal an opposing creature."),
    ),
    "Redzone_Z,_Passionate_Heresy": (
        Ability("opponent_shield_left", QUEUED, (_may("Draw a card?", _draw(1)),),
                "Whenever an opposing shield leaves, you may draw a card."),
    ),
    "The_Black_V,_Roaring_Sound": (
        Ability("attack", ATTACK, (("opponent_discards", {"count": 1}),),
                "When this attacks, your opponent discards a card of their choice."),
    ),
    "The_Red,_Lightning_Sonic_/_Hyperspatial_Kill_Hole": (
        Ability("twin_spell", QUEUED,
                (("destroy", {"max_cost": None, "max_power": 4000, "blocker": True,
                              "optional": False}),
                 _put_psychic((2, None), (4, _FIRE_NATURE))),
                "Hyperspatial Kill Hole: destroy a small blocker, then put a Psychic Creature."),
    ),
    "The_ZERO,_Black_Speed": (
        Ability(HAND_TURN_END_KEY, QUEUED, (("may_put_this", {}),),
                "ZERO: at the end of your opponent's turn, if they put a creature for no cost, "
                "you may put this from your hand."),
    ),
    "Redzone_X,_Temporal_Forbidden": (
        Ability("put", PUT, (("if_on_non_evolution", {
                    "then": [("discard_own", {"count": 1}), _debuff(-9000)]}),),
                "Put on a non-evolution creature: discard a card, then give an opposing "
                "creature -9000."),
        Ability(TURN_START_KEY, QUEUED, (("meteorburn_awaken", {}),),
                "Meteorburn Awaken: bury the cards underneath and turn over."),
    ),
    "Redzone_Basara,_Final_Awakened": (
        Ability("attack", ATTACK, (("modes", {"table": "basara", "count": 1, "chosen": []}),),
                "When this attacks, your opponent discards 2, or you seal one of their "
                "creatures."),
    ),
    "Black_X,_Temporal_Impulse": (
        Ability(TURN_START_KEY, QUEUED, (("awaken_if_opponent_sealed", {}),),
                "At the start of your turn, if your opponent has a seal, turn this over."),
    ),
    "Dokindam_BLACK,_Awakened_Black_End": (
        Ability("attack", ATTACK, (("summon_command_if_sealed", {}),),
                "When this attacks, if your opponent has a seal, summon a darkness or fire "
                "Command from your graveyard."),
    ),
    "STARSCREAM_-ALT_MODE-": (
        Ability("attack", ATTACK, (("gachinko_flip", {}),),
                "When this attacks, play Gachinko Judge; if you win, turn it over."),
    ),
    "STARSCREAM_-BOT_MODE-": (
        Ability(ATTACKED_KEY, QUEUED, (("dodge_attack", {}),),
                "When this is attacked, you may turn it over, untap it and stop the attack."),
    ),
    # ── Deck 5 ──
    "Upheaval": (
        Ability("cast", CAST, (("swap_mana_and_hand", {}),),
                "Each player swaps their mana zone with their hand; the new mana is tapped."),
    ),
    "Adamski,_S-Rank_Space": (),
    "Jenny,_the_Dismantling_Puppet": (
        Ability("put", PUT, (_look_and_discard(),),
                "Look at your opponent's hand and discard a card from it."),
    ),
    "Cyber_K_Wozurek_/_Wozurek's_Inquisition": (
        Ability("twin_spell", QUEUED, (_look_and_discard(3),),
                "Wozurek's Inquisition: look at your opponent's hand and discard a card costing "
                "3 or less."),
        Ability("put", PUT, (("cast_from_any_graveyard", {"left": 2, "max_cost": 3}),),
                "Choose up to 2 spells costing 3 or less from either graveyard. Cast them for no "
                "cost, then put them on the bottom of their owner's deck."),
    ),
    "Takonchu,_Space": (),
    "George_Barbstein_/_Ghost_Touch": (
        Ability("twin_spell", QUEUED, (("random_discard", {"count": 1}),),
                "Ghost Touch: your opponent discards a card at random."),
        Ability("smash_burst", ATTACK, (("smash_burst", {}),),
                "Smash Burst: when this attacks, you may cast its spell side for no cost."),
        Ability("opponent_discarded", QUEUED, (_debuff(-3000),),
                "Whenever your opponent discards a card, one of their creatures gets -3000 power."),
    ),
    "Brain_Touch": (
        Ability("cast", CAST, (("random_discard", {"count": 1}), _draw(1)),
                "Your opponent discards a card at random. Draw a card."),
    ),
    "Team_Tech's_Wave_Go!": (
        Ability("cast", CAST, (("modes", {"table": "wave_go", "count": 1, "chosen": []}),),
                "Return opposing cards costing 5 or less, or destroy a creature costing 6 or more."),
    ),
    "Exhaust_Two_Four": (
        Ability("put", PUT,
                (("cast_from_graveyard", {"max_cost": 4, "to_deck_bottom": True}),),
                "You may cast a spell costing 4 or less from your graveyard for no cost, then put "
                "it on the bottom of your deck."),
        Ability("spell_cast", CAST, (("lock", {}),),
                "Whenever you cast a spell, an opposing creature can't attack or block until your "
                "next turn.", watch="own_cast"),
    ),
    "Perfect_Water": (
        Ability("cast", CAST,
                (("modes", {"table": "perfect_water", "count": 2, "chosen": []}),),
                "Choose 2, the same one twice if you like: draw a card; Gacharange summon; return "
                "an opposing creature to its owner's hand."),
    ),
    "Way_Wave": (
        Ability("summoned", SUMMON,
                (("cast_from_graveyard", {"max_cost": 4, "to_deck_bottom": False}),),
                "When you summon this, you may cast a spell costing 4 or less from your graveyard."),
        Ability("first_spell", CAST, (("if_first_spell", {"then": [GR_SUMMON]}),),
                "Whenever you cast your first spell each turn, Gacharange summon.",
                watch="own_cast"),
    ),
    "Fakepital": (
        Ability("cast", CAST, (("opponent_discards", {"count": 1}),
                               ("return_from_graveyard", {"kind": "creature", "optional": False})),
                "Your opponent discards a card of their choice. Return a creature from your "
                "graveyard to your hand."),
    ),
    "TE-10,_Salvage": (
        Ability("put", PUT, (_mana_drive(
                    5, Civilization.WATER,
                    ("return_from_graveyard", {"kind": "spell", "optional": True})),),
                "Mana Drive 5 (water): you may return a spell from your graveyard to your hand."),
    ),
    "CX-20,_Energy": (
        Ability("put", PUT, (_mana_drive(
                    6, Civilization.WATER, _may("Draw 3 cards?", _draw(3))),),
                "Mana Drive 6 (water): you may draw 3 cards."),
    ),
    "Hei-Nishiki,_Cut": (
        Ability("put", PUT, (_mana_drive(
                    5, Civilization.DARKNESS,
                    ("may_destroy_self", {"prompt": "Destroy this to discard from their hand?",
                                          "then": [_look_and_discard()]})),),
                "Mana Drive 5 (darkness): you may destroy this. If you do, look at your "
                "opponent's hand and discard a card from it."),
    ),
    "TS-10,_Shell": (),   # Mana Drive blocker: see MANA_DRIVE_KEYWORDS
    "Poktamatama": (
        Ability("put", PUT, (_may("Shuffle your opponent's graveyard under their deck?",
                                  ("graveyard_to_deck_bottom", {})),),
                "You may shuffle your opponent's graveyard onto the bottom of their deck."),
    ),
    "Southern_A": (
        Ability("put", PUT, (_mana_drive(
                    4, Civilization.WATER,
                    ("may_destroy_self", {"prompt": "Destroy this to draw 2 cards?",
                                          "then": [_draw(2)]})),),
                "Mana Drive 4 (water): you may destroy this. If you do, draw 2 cards."),
    ),
    # ── Deck 1 ──
    "Astral_Reef": (
        Ability("put", PUT, (("may", {"then": [_draw(3)], "prompt": "Draw 3 cards?"}),),
                "When you put this creature, you may draw 3 cards."),
    ),
    "Dragon%27s_Sign": (
        Ability("cast", CAST, (("put_dragon_from_hand", {"max_cost": 7}),),
                "Put a non-evolution Light Dragon costing 7 or less from your hand. It gets "
                "blocker until the start of your next turn."),
    ),
    "Holy_Awe": (
        Ability("cast", CAST, (("tap_all_opposing", {}),),
                "Tap all your opponent's creatures."),
    ),
    "Mariflo-1,_Viral": (),
    "T_Anago": (),
    # ── Deck 2 ──
    "Aegis_Boost,_Matchless_Dragon_Saint": (
        Ability("put", PUT, (_to_mana(),),
                "When you put this creature, put the top card of your deck into your mana zone."),
    ),
    "Bolbalzak_Ex": (
        Ability("put", PUT, (("untap_mana", {}),),
                "When you put this creature, untap all cards in your mana zone."),
    ),
    "Bolmeteus_Sapphire_Dragon": (),
    "Codeking_Mozart": (
        Ability("put", PUT, (("destroy_all_without_race", {"race": "Dragon"}),),
                "When you put this creature, destroy all non-Dragons."),
    ),
    "Mendelssohn": (
        Ability("cast", CAST, (("reveal_dragons_to_mana", {"count": 2}),),
                "Reveal your top 2 cards: Dragons into your mana zone tapped, the rest into your "
                "graveyard."),
    ),
    "Meteorite_Ryusei_the_Flash": (
        Ability("put", PUT, (("tap_all_opposing", {}),),
                "When you put this creature, tap all your opponent's creatures."),
    ),
    "Mystery_Cube": (
        Ability("cast", CAST, (("mystery_cube", {}),),
                "Shuffle, reveal the top card: you may put it if it is a creature, else it goes "
                "into your mana zone."),
    ),
    "Ryusei_Kaiser,_the_Eternal": (
        Ability("instead_of_discard", QUEUED, (("put_instead_of_discard", {}),),
                "When an opponent's effect would discard this, you may put it instead."),
    ),
    "Seventh_Tower": (
        Ability("cast", CAST, (("metamorph_mana", {"needed": 7, "normal": 1, "morphed": 3}),),
                "Put the top card of your deck into your mana zone; with 7 or more mana, the top 3."),
    ),
    "Shura_Beethoven,_Zenith_of_%22Hadou%22": (
        Ability("dragon_summon", SUMMON,
                (("may", {"then": [_to_mana(2)], "prompt": "Put your top 2 cards into mana?"}),),
                "Whenever you summon a Dragon, you may put the top 2 cards of your deck into your "
                "mana zone.", watch="own_dragon_summon"),
    ),
    "Teranesque,_Hard_Battling_Ancient_Dragon": (
        Ability("put", PUT, (("reveal_creatures_to_hand", {"left": 3}),),
                "Reveal your top 3: any creatures into your hand, the rest into mana tapped."),
    ),
    "Top_of_Romanesque": (
        Ability("put", PUT, (("may", {"then": [_to_mana(2, tapped=True)],
                                      "prompt": "Put your top 2 cards into mana tapped?"}),),
                "When you put this creature, you may put your top 2 cards into mana tapped."),
    ),
    "VAN_Beethoven,_Zenith_of_%22Shura%22": (
        Ability("summoned", SUMMON, (("bounce_all_opposing", {}),),
                "When you summon this creature, return all your opponent's creatures."),
    ),
    "Memento_Guardian_Shrine,_Prison_Court_of_D": (
        Ability("denjara_switch", QUEUED, (("may", {
                    "prompt": "Turn this D2 Field upside down and tap all opposing creatures?",
                    "then": [("denjara_switch", {})]}),),
                "When a player draws their first card on their turn, you may turn this upside "
                "down for the rest of the game; if you do, tap all opposing creatures."),
    ),
    # ── Deck 4 additions ──
    "Hustle_Castle,_Garde_Seventh_Floor": (
        Ability("face_up_self", QUEUED, (_to_mana(1, tapped=True),),
                "When this is put face up into your shields, put your top card into mana tapped."),
    ),
    "Endless_Justice_Romanov_Bible": (
        Ability("put", PUT, _ENDLESS_STEPS,
                "When you put this, you may draw; then you may put a card from hand under it."),
        Ability("turn_end", TURN_END, _ENDLESS_STEPS,
                "At the end of your turn, you may draw; then you may put a card from hand under it.",
                watch="own_turn_end"),
        Ability("left_under", QUEUED, (("modes", {"table": "endless", "count": 1, "chosen": []}),),
                "When a card leaves from under this: shieldify your top card, or destroy an "
                "opposing creature."),
    ),
    "Kuuzen,_Sinister_General_of_Thunderbolt_/_Dark_Life": (
        Ability("twin_spell", QUEUED,
                (("look_top", {"look": 2, "places": ["mana", "graveyard"]}),),
                "Dark Life: look at your top 2; one into mana, the other into your graveyard."),
    ),
    "Perfect_Petency": (
        Ability("cast", CAST, (("modes", {"table": "petency", "count": 2, "chosen": []}),),
                "Choose 2, the same one twice if you like: draw 2 and discard 1; play a shield "
                "trigger card from your graveyard; shieldify a creature."),
        Ability(HAND_TURN_END_KEY, QUEUED, (("may_play_this", {}),),
                "At the end of your opponent's turn, if 3 or more creatures were put, you may cast "
                "this for free."),
    ),
    "Romanov_the_4th,_Demonic_Eye_Gaia": (
        Ability("face_up_shield", QUEUED,
                (("destroy", {"max_cost": None, "optional": True}),),
                "When you put a card face up into your shields, you may destroy an opposing "
                "creature."),
        Ability("put", PUT, (("mill_up_to", {"count": 3}),
                             ("play_from_graveyard", {"max_cost": 4, "kind": "non_creature",
                                                      "optional": True})),
                "Put up to 3 top cards into your graveyard, then you may play a non-creature card "
                "costing 4 or less from it."),
    ),
    "Kaiser_Victory,_Secret_Extreme_Triumph": (
        Ability("cast", CAST, (("deck_to_mana", {}), ("mana_to_hand", {})),
                "Put the top card of your deck into your mana zone, then you may return a card from "
                "your mana zone to your hand."),
    ),
    "Just_In_You": (
        Ability("cast", CAST, (_mill(4), _reanimate(4, "abyss")),
                "Put the top 4 cards into your graveyard, then put an Abyss costing 4 or less from it."),
    ),
    "Seven%27s_Gate_Zadan,_Demon_King": (
        Ability("put", PUT, _ZADAN_PLAY,
                "When you put this, you may play a darkness card from your graveyard costing no more "
                "than the number of cards there."),
        Ability("attack", ATTACK, _ZADAN_PLAY,
                "When this attacks, you may play a darkness card from your graveyard costing no more "
                "than the number of cards there."),
    ),
    "Abyssal_Counterattack": (
        Ability("cast", CAST, (_debuff(-INFINITY),),
                "An opposing creature loses infinite power until the end of the turn."),
    ),
    "Magnum,_Allshot_Puppet": (
        Ability(FREE_PLAY_KEY, QUEUED, (("destroy_own", {}),),
                "Whoever puts a creature or cross gear, or casts a spell, without tapping mana "
                "destroys one of their creatures."),
    ),
    # Continuous abilities only: see the tables below
    "Spell_Del_Fin,_Light_Divine_Dragon": (),
    "Million_Vejita,_Tyrant_T": (),
    "Abyssbell_=_Jashin_Emperor": (),
    "The_Triple_Three": (
        Ability("cast", CAST, (("modes", {"table": "triple_three", "count": 1, "chosen": []}),),
                "Choose one: tap 3 opposing creatures; draw 3; your next creature this turn costs "
                "up to 3 less (not below 1) and gets speed attacker."),
    ),
    "Galingmar,_Hybrid_Starve_Mobile": (
        Ability("spell_cast", CAST, (("untap_self", {}),),
                "Whenever you cast a spell, untap this creature.", watch="own_cast"),
    ),
    "Bau_Mad_Romaion,_Concatenated_True_Wicked": (
        Ability("put", PUT, (("return_spells", {"left": 2}),),
                "When you put this creature, return up to 2 spells from your graveyard to your hand."),
        Ability("attack", ATTACK, (("cast_from_hand", {"max_cost": 8}),),
                "Whenever this attacks, you may cast a spell costing 8 or less from your hand for free."),
        Ability(EX_LIFE_SHIELD_LEFT_KEY, EX_LIFE_SHIELD_LEFT, (("cast_from_hand", {"max_cost": 8}),),
                "When this creature's EX Life shield leaves your shield zone, you may cast a spell "
                "costing 8 or less from your hand for free."),
    ),
    "Zardiclica,_Hybrid_Winds_Dragon": (
        Ability("put", PUT, (("cast_then_bottom", {"max_cost": 7}),),
                "When you put this creature, you may cast a spell costing 7 or less from your hand "
                "or graveyard for free, then put it on the bottom of your deck."),
        Ability("turn_end", TURN_END,
                (("destroy", {"max_cost": None, "max_power": 5500, "optional": True,
                              "then_if_destroyed": [_draw(1)]}),),
                "At the end of your turn, if you cast a spell that turn, you may destroy an opposing "
                "creature with power 5500 or less, then draw a card.",
                watch="own_turn_end_after_cast"),
    ),
    "Digorpion,_Ground_Digging_Snakekind": (
        Ability("put", PUT, (("mana_or_leave", {"race": "Dragon"}),),
                "If you have another Dragon, put the top card of your deck into your mana zone. "
                "Otherwise, put this creature into your mana zone."),
    ),
    "Onimaru_%22Head%22,_Victory_Rush": (
        Ability("attack", ATTACK, (("gachinko_extra_turn", {}),),
                "When this attacks, play Gachinko Judge; if you win, take an extra turn after this one."),
    ),
    "Mitsurugi_Boost,_Matchless_Dragon_Demon": (
        Ability("put", PUT, (("may", {
                    "prompt": "Put this creature into your mana zone?",
                    "then": [("self_to_mana", {"then": [
                        ("destroy", {"max_cost": None, "max_power": 6000, "optional": False})]})],
                }),),
                "You may put this into your mana zone. If you do, destroy an opposing creature with "
                "power 6000 or less."),
    ),
    "Emotional_Hardcore,_Sacred_Dragon": (
        Ability("put", PUT, (("name_card", {"except_name": "Emotional Hardcore, Sacred Dragon"}),),
                "Choose a creature card name; abilities of creatures with that name are ignored."),
    ),
    # Their only ability is continuous: see PUT_TRIGGER_SUPPRESSORS
    "Wald_Brachio,_Absolute_World_King": (),
    "Brachiodrange": (),
    "Oa:Nateha": (
        Ability("put", PUT, (("random_discard", {"count": 1}),),
                "When you put this creature, discard a card at random from your opponent's hand."),
        Ability("destroyed", DESTROYED, (_draw(1, "opponent"),),
                "When this creature is destroyed, your opponent draws a card."),
    ),
    "Kawagutsu_=_Aguus": (
        Ability("grave_left", QUEUED, (("may", {
                    "prompt": "Put the top 3 cards of your deck into your graveyard?",
                    "then": [_mill(3)]}),),
                "Each turn, when a card first leaves your graveyard, you may mill 3."),
        Ability("put", PUT, (_debuff(-2000),),
                "When you put this creature, an opposing creature gets -2000 power this turn."),
    ),
    "Cobra,_Snake_Ninja_Holy_Chaos": (
        Ability("put", PUT, (_mill(2), _reanimate(5), ("destroy_self_unless_shields_broken", {"count": 2})),
                "Mill 2, put a creature costing 5 or less from your graveyard. Put on the opponent's "
                "turn, destroy this unless 2 or more of your shields were broken this turn."),
    ),
    "Ater_Gorghini": (
        Ability("put", PUT, (("modes", {"table": "ater", "count": 2, "chosen": []}),),
                "Choose 2: -4000 power; mill 4; put a creature costing 4 or less from your graveyard."),
    ),
    "Disaster_Tune": (
        Ability("cast", CAST, (("look_top", {"look": 4, "places": ["hand", "mana", "graveyard"]}),),
                "Look at your top 4: one each to hand, mana, graveyard and the bottom of your deck."),
    ),
    "Broom_=_Proof": (
        Ability("put", PUT, (_mill(1),), "When you put this creature, put the top card into your graveyard."),
    ),
    "Kernel,_Blue_Stagnation_Dragon_Elemental_/_Silent_Jealousy": (
        Ability("twin_spell", QUEUED,
                (("random_discard", {"count": 1}), ("shield_to_hand", {})),
                "Silent Jealousy: your opponent discards a card at random; add one of your "
                "shields to your hand without using its Shield Trigger."),
        Ability("put", PUT, (("lock", {}),),
                "An opposing creature can't attack or block until the start of your next turn."),
    ),
    "Gaiash_Kaiser,_the_Meteor": (
        Ability("put", PUT, (_draw(2),), "When you put this creature, draw 2 cards."),
        Ability(HAND_TURN_END_KEY, QUEUED, (("may_play_this", {}),),
                "At the end of your opponent's turn, if they played something without tapping mana "
                "and you have no copy of this, you may summon it for free."),
    ),
    "Jashin_Emperor,_Abyssal_Darkness": (
        Ability("put", PUT, (_mill(1), ("destroy", {"max_cost": "graveyard", "optional": False, "tamaseeds": True})),
                "Mill 1, then destroy an opposing card costing no more than your graveyard size."),
        Ability("attack", ATTACK, (_reanimate(6, "non_evolution", optional=True),),
                "When this attacks, you may put a non-evolution creature costing 6 or less from your graveyard."),
    ),
    "Gotsunma_=_Dhamma,_Soul_Abyss": (
        Ability("attack", ATTACK, (("opponent_discards", {"count": 2}),),
                "When this attacks, your opponent chooses and discards 2 cards.",
                watch="self_hyper"),
    ),
    "Gigandydanos,_Big_Tree_King": (
        Ability("put", PUT, (("opponent_hand_to_mana", {}),),
                "When you put this creature, your opponent puts their hand into their mana zone."),
    ),
    "Jablood,_Wicked_Dragon": (
        Ability("put", PUT, _MAY_MILL_2, "When you put this, you may mill 2."),
        Ability("abyss_attack", ATTACK, _MAY_MILL_2, "When your Abyss attacks, you may mill 2.",
                watch="own_abyss"),
    ),
    "Jabibirublood,_Wicked_Soul_Dragon": (
        Ability("first_abyss_attack", ATTACK,
                (("once_per_turn", {"flag": "first_abyss_attack"}), _mill(2),
                 _reanimate(3, "abyss", optional=True)),
                "The first time your Abyss attacks each turn: mill 2, then you may put an Abyss "
                "costing 3 or less from your graveyard.", watch="own_abyss_hyper"),
    ),
    "Felix_Misery": (
        Ability("attack", ATTACK, (_mill(2), _reanimate(6, "non_evolution_darkness", optional=True)),
                "When this attacks, mill 2, then you may put a non-evolution darkness creature "
                "costing 6 or less from your graveyard."),
    ),
    "Babelginus,_Demonic_Dragon": (
        Ability("put", PUT, (("babelginus", {"except_name": "Babelginus, Demonic Dragon"}),),
                "You may destroy a creature; if you do, its owner's graveyard returns a "
                "non-evolution creature to the battle zone."),
    ),
    "CRYMAX_Jaouga": (
        Ability("put", PUT, (("keep_shields", {"keep": 3, "seat": "self"}),
                             ("keep_shields", {"keep": 3, "seat": "opponent"})),
                "Each player keeps 3 shields; the rest go to the graveyard."),
        Ability("attack", ATTACK, (("destroy", {"max_cost": None, "optional": False}),
                                   ("random_discard", {"count": 2})),
                "When this attacks, destroy an opposing creature, then they discard 2 at random."),
    ),
    "Saga_In_Zenaku": (
        Ability("opponent_discarded_spell", QUEUED, (("cast_discarded", {}),),
                "When your opponent discards a spell, you may cast it for free."),
        Ability("put", PUT, (_draw(3), ("discard_then_random", {"left": 2, "discarded": 0})),
                "Draw 3, discard up to 2; the opponent discards that many at random."),
    ),
}

ENDLESS_MODES = {
    "mode:shieldify_top": [("deck_to_shield", {})],
    "mode:destroy": [("destroy", {"max_cost": None, "optional": False})],
}


def _mode_tables():
    return {"ater": ATER_MODES, "triple_three": TRIPLE_THREE_MODES, "petency": PETENCY_MODES,
            "endless": ENDLESS_MODES, "perfect_water": PERFECT_WATER_MODES,
            "wave_go": WAVE_GO_MODES, "basara": BASARA_MODES}


MODE_TABLES = _mode_tables()

# Continuous abilities, checked by the engine where the rule applies
OPPONENT_HAND_REVEALED = frozenset({"Spell_Del_Fin,_Light_Divine_Dragon"})
OPPONENT_CANT_CAST = frozenset({"Spell_Del_Fin,_Light_Divine_Dragon"})
POWER_PER_OPPONENT_SPELL = {"Spell_Del_Fin,_Light_Divine_Dragon": 2000}
BREAKER_COUNTS = {"Brachiodrange": 4, "Million_Vejita,_Tyrant_T": 4}
# "You can't be attacked by creatures with less power than this creature"
WEAKER_CANT_ATTACK_YOU = frozenset({"Gigandydanos,_Big_Tree_King"})
# "Your opponent's creatures can't attack you the turn they are put"
NEW_CREATURES_CANT_ATTACK_YOU = frozenset({"Gaiash_Kaiser,_the_Meteor"})
# Your creatures with this cost or more cost less to summon: (minimum cost, reduction)
BIG_SUMMON_DISCOUNT = {"Gaiash_Kaiser,_the_Meteor": (10, 4)}
# This card costs less while your graveyard is large: (cards needed, reduction)
GRAVEYARD_SELF_DISCOUNT = {"Seven%27s_Gate_Zadan,_Demon_King": (7, 7)}
OPPONENT_MANA_ENTERS_TAPPED = frozenset({"Gotsunma_=_Dhamma,_Soul_Abyss"})
# Your creatures put from the graveyard have no summoning sickness that turn
GRAVEYARD_CREATURES_RUSH = frozenset({"Jabibirublood,_Wicked_Soul_Dragon"})
# Not a creature without 4 darkness creatures and/or tamaseeds
CREATURE_ONLY_WITH_DARKNESS = {
    "Jashin_Emperor,_Abyssal_Darkness": 4,
    "Jablood,_Wicked_Dragon": 4,
}
DESTROYS_UNSUMMONED = frozenset({"Broom_=_Proof"})
ELEMENTS_ONLY_PLAYED_FROM_HAND = frozenset({"Million_Vejita,_Tyrant_T"})
# Playable from hand as the opponent's turn ends
HAND_AT_OPPONENT_TURN_END = {
    "Perfect_Petency": {"kind": "creatures_put", "count": 3, "ability": HAND_TURN_END_KEY},
    "Gaiash_Kaiser,_the_Meteor": {"kind": "opponent_played_free", "ability": HAND_TURN_END_KEY},
    "The_ZERO,_Black_Speed": {"kind": "opponent_put_free_creature",
                              "ability": HAND_TURN_END_KEY},
}

# ── Ways to summon ────────────────────────────────────────────────────────
# Summoning from these zones costs mana as usual
SUMMON_FROM_GRAVEYARD = frozenset({"Felix_Misery", "Seven%27s_Gate_Zadan,_Demon_King"})
SUMMON_FROM_MANA = frozenset({"Million_Vejita,_Tyrant_T"})
# While this is in the battle zone, your creatures of the race may be summoned from mana
SUMMON_FROM_MANA_GRANTS = {"Shura_Beethoven,_Zenith_of_%22Hadou%22": "Dragon"}
# Abyss Rush: summon from the graveyard, no summoning sickness, and put on the
# bottom of the deck at the end of the turn. Granted to your creatures of the race.
ABYSS_RUSH_GRANTS = {"Abyssbell_=_Jashin_Emperor": "Abyss"}
# Your creatures cost this much less to summon from the graveyard (not below 1)
GRAVEYARD_SUMMON_DISCOUNT = {"Abyssbell_=_Jashin_Emperor": 2}
# Neo and G-Neo creatures may be summoned as they are, or on one of your creatures
# sharing a listed civilization, which makes them Evolution Creatures. G-Neo
# differs by allowing more kinds of base.
_G_NEO_BASES = frozenset({Civilization.LIGHT, Civilization.WATER, Civilization.DARKNESS})
NEO_EVOLUTION = {
    "Felix_Misery": {"civilizations": frozenset({Civilization.DARKNESS}), "discount": 2},
    "Redzone_Z,_Passionate_Heresy": {"civilizations": frozenset({
        Civilization.DARKNESS, Civilization.FIRE, Civilization.NATURE}), "discount": 0},
    "Saga_In_Zenaku": {"civilizations": _G_NEO_BASES, "discount": 0},
    "Endless_Justice_Romanov_Bible": {"civilizations": _G_NEO_BASES, "discount": 0},
}

# More continuous abilities
PUT_TRIGGER_SUPPRESSORS = frozenset({"Wald_Brachio,_Absolute_World_King", "Brachiodrange"})
ENTERS_TAPPED = frozenset({"Galingmar,_Hybrid_Starve_Mobile"})
# EX Life: "As you put this creature, shieldify the top card of your deck. When this
# creature would leave, put that shield into your graveyard instead."
EX_LIFE = frozenset({
    "Galingmar,_Hybrid_Starve_Mobile",
    "Bau_Mad_Romaion,_Concatenated_True_Wicked",
    "Zardiclica,_Hybrid_Winds_Dragon",
})
# "While attacking, this creature gets +N power"
POWER_ATTACKERS = {
    "Onimaru_%22Head%22,_Victory_Rush": 5000,
    "Bolmeteus_Sapphire_Dragon": 3000,
}
# Creatures of the name these chose have their abilities ignored
NAMES_TO_IGNORE = frozenset({"Emotional_Hardcore,_Sacred_Dragon"})
# Opponents can't choose these while their controller has another creature of the race
CHOICE_PROTECTION = {"Emotional_Hardcore,_Sacred_Dragon": "Oracle"}
DOES_NOT_UNTAP = frozenset({"Galingmar,_Hybrid_Starve_Mobile"})

# Printed abilities these scripts do not cover yet
UNSUPPORTED: dict[str, tuple[str, ...]] = {
}

# Keywords given while the source is in the battle zone:
# slug -> ((whose creatures: "own" | "opponent" | "self", race or None, keywords), ...)
GRANTS = {
    "Memento_Guardian_Shrine,_Prison_Court_of_D": (("own", None, (Keyword.BLOCKER,)),),
    "Meteorite_Ryusei_the_Flash": (("own", None, (Keyword.SPEED_ATTACKER,)),),
    "Ryusei_Kaiser,_the_Eternal": (("own", None, (Keyword.SPEED_ATTACKER,)),),
    "Shura_Beethoven,_Zenith_of_%22Hadou%22": (
        ("own", "Dragon", (Keyword.SPEED_ATTACKER, Keyword.SLAYER)),),
    "Codeking_Mozart": (("opponent", "Dragon", (Keyword.CANNOT_ATTACK,)),),
    "Mariflo-1,_Viral": (("self", None, (Keyword.CANNOT_ATTACK,)),),
    "T_Anago": (("self", None, (Keyword.CANNOT_ATTACK,)),),
}
# "Your opponent's creatures are put tapped"
OPPONENT_CREATURES_ENTER_TAPPED = frozenset({"Ryusei_Kaiser,_the_Eternal"})
# "Your opponent would put a command or dragon creature: into their graveyard instead"
OPPONENT_RACES_TO_GRAVEYARD = {"VAN_Beethoven,_Zenith_of_%22Shura%22": ("Command", "Dragon")}
# Face up in the shields: opposing creatures not summoned go to the mana zone instead
UNSUMMONED_TO_MANA = frozenset({"Hustle_Castle,_Garde_Seventh_Floor"})
# Sasagale N: while summoning a creature of the race, you may destroy this to
# reduce its cost by N (not to 0 or less)
SASAGALE = {"Mariflo-1,_Viral": (1, "Dispector")}
# Super Soul X (rule 818): the ability also belongs to a creature this is under
SUPER_SOUL = {"Kawagutsu_=_Aguus": "grave_left"}
# Evolution cards that must go on a creature of one race
EVOLUTION_BASE_RACE = {"Astral_Reef": "Cyber Virus"}

# ── Ways to use a card ──
# Attack Chance: free when a matching creature of yours attacks
ATTACK_CHANCE = {"Kaiser_Victory,_Secret_Extreme_Triumph": (Civilization.NATURE, 4000)}
# Recycle: cast from the graveyard for this cost, then to the bottom of the deck
RECYCLE = {"Kaiser_Victory,_Secret_Extreme_Triumph": 4}
# Counterattack: free when attacked; pay this at your next turn or lose
COUNTERATTACK = {"Abyssal_Counterattack": (3, Civilization.DARKNESS)}
# Civil Count: gets Shield Trigger with this many creatures/Tamaseeds of a civilization
CIVIL_COUNT_SHIELD_TRIGGER = {"Just_In_You": (Civilization.DARKNESS, 2)}
# Fushigiverse: tap one of your creatures into mana, summon from the graveyard for
# (base - that creature's cost), not below the minimum
_DARK_NATURE = frozenset({Civilization.DARKNESS, Civilization.NATURE})
FUSHIGIVERSE = {
    "Brachiodrange": (13, 1, frozenset({Civilization.NATURE})),
    "Gigandydanos,_Big_Tree_King": (14, 2, _DARK_NATURE),
    "Kuuzen,_Sinister_General_of_Thunderbolt_/_Dark_Life": (8, 2, _DARK_NATURE),
}
# The spell side of a Twinpact card: (cost, civilizations)
TWINPACT_SPELLS = {
    "Kuuzen,_Sinister_General_of_Thunderbolt_/_Dark_Life": (2, _DARK_NATURE),
    "Kernel,_Blue_Stagnation_Dragon_Elemental_/_Silent_Jealousy": (
        2, frozenset({Civilization.DARKNESS})),
    "Cyber_K_Wozurek_/_Wozurek's_Inquisition": (2, frozenset({Civilization.DARKNESS})),
    "George_Barbstein_/_Ghost_Touch": (2, frozenset({Civilization.DARKNESS})),
    "Dorbro,_Final_Forbidden_Gamma_/_Bone_Dance_Charger": (
        3, frozenset({Civilization.DARKNESS})),
    "Final_Forbidden_Redtron,_D2V3_/_Forbidden_Hand": (9, frozenset({Civilization.FIRE})),
    "The_Red,_Lightning_Sonic_/_Hyperspatial_Kill_Hole": (3, frozenset({Civilization.FIRE})),
}

# Optional "instead" abilities. "scope" is "self", or "own" for any of your
# creatures; "race" limits which ones. See engine/leave_rules.py.
LEAVE_REPLACEMENTS = {
    "Ater_Gorghini": {"kind": "destroy_other", "scope": "self"},
    "CRYMAX_Jaouga": {"kind": "destroy_face_up", "count": 3, "scope": "self"},
    "Abyssbell_=_Jashin_Emperor": {"kind": "discard", "count": 2, "scope": "self"},
    "Million_Vejita,_Tyrant_T": {"kind": "mana", "count": 3, "scope": "own"},
    "Jablood,_Wicked_Dragon": {"kind": "shuffle_grave", "count": 4, "scope": "own", "race": "Abyss"},
    "T_Anago": {"kind": "saver", "scope": "own", "civilization": Civilization.WATER},
    # Compulsory: during the opponent's turn, they draw 5 instead and it gets +5000
    "Takonchu,_Space": {"kind": "opponent_draws", "count": 5, "power": 5000, "scope": "self"},
}
LOSS_REPLACEMENTS = {"CRYMAX_Jaouga": 3}
# Eternal Omega: "When this creature would leave, return it to your hand instead."
ETERNAL_OMEGA = frozenset({"VAN_Beethoven,_Zenith_of_%22Shura%22"})

# Hyper Mode (rule 816). "Hyperify" is paid by tapping other creatures; while
# released, the creature has the hyper power, breaker and abilities.
HYPER_MODE = {
    "Gotsunma_=_Dhamma,_Soul_Abyss": {"power": 6000, "breaker": 2},
    "Jabibirublood,_Wicked_Soul_Dragon": {"power": 10000, "breaker": 2},
}
# Keywords the stored card data is missing
EXTRA_KEYWORDS = {
    "Jabibirublood,_Wicked_Soul_Dragon": (Keyword.BLOCKER,),
    "Kuuzen,_Sinister_General_of_Thunderbolt_/_Dark_Life": (
        Keyword.MACH_FIGHTER, Keyword.SLAYER, Keyword.DOUBLE_BREAKER, Keyword.LAST_BURST),
    "Brachiodrange": (),
    "Cyber_K_Wozurek_/_Wozurek's_Inquisition": (Keyword.DOUBLE_BREAKER,),
    "Team_Tech's_Wave_Go!": (Keyword.SHIELD_TRIGGER,),
    "Adamski,_S-Rank_Space": (Keyword.CANNOT_BE_BLOCKED,),
    "Dorbro,_Final_Forbidden_Gamma_/_Bone_Dance_Charger": (
        Keyword.BLOCKER, Keyword.SHIELD_TRIGGER),
    "The_Red,_Lightning_Sonic_/_Hyperspatial_Kill_Hole": (Keyword.SPEED_ATTACKER,),
    "Redzone_Z,_Passionate_Heresy": (Keyword.DOUBLE_BREAKER,),
    "Redzone_Formula,_Overlordless_Invasion": (Keyword.DOUBLE_BREAKER,),
}
# Keywords the stored card data gives a card that only has them on a condition
REMOVED_KEYWORDS = {
    "Perfect_Water": (Keyword.SHIELD_TRIGGER,),
    "TS-10,_Shell": (Keyword.BLOCKER,),
    "Hyperspatial_Basara_Hole": (Keyword.SHIELD_TRIGGER,),
}
# Shield Trigger while its owner's graveyard holds this many spells
SPELL_COUNT_SHIELD_TRIGGER = {"Perfect_Water": 4}
# Twinpact cards whose Shield Trigger belongs to the spell side only
SPELL_SIDE_SHIELD_TRIGGER = frozenset({
    "George_Barbstein_/_Ghost_Touch", "Final_Forbidden_Redtron,_D2V3_/_Forbidden_Hand"})
# Shield Trigger while its owner has a Command of one of these civilizations
COMMAND_SHIELD_TRIGGER = {
    "Hyperspatial_Basara_Hole": frozenset({Civilization.DARKNESS, Civilization.FIRE})}
# Charger: the spell goes to the mana zone instead of the graveyard
CHARGER_SPELL_SIDES = frozenset({"Dorbro,_Final_Forbidden_Gamma_/_Bone_Dance_Charger"})
# Keywords a card has while its Mana Drive is met: (mana cards, civilization, keywords)
MANA_DRIVE_KEYWORDS = {"TS-10,_Shell": (3, Civilization.WATER, (Keyword.BLOCKER,))}
# "Each of your <civilization> creatures gets the <race> race"
RACE_GRANTS = {"Takonchu,_Space": (Civilization.WATER, "Magic Command")}
# Invasion: when your attacking creature matches, this may be put onto it from these zones
def _invasion(civilizations, *zones, **extra):
    return {"race": "Command", "civilizations": frozenset(civilizations), "zones": zones, **extra}


INVASION = {
    "Adamski,_S-Rank_Space": _invasion({Civilization.WATER}, "hand", "battle_zone"),
    "Blackzone,_Forbidden_Lightning_Sonic": _invasion(
        {Civilization.DARKNESS, Civilization.FIRE}, "hand", "graveyard", "battle_zone"),
    "Redzone_X,_Forbidden_Lightning_Sonic": _invasion(
        {Civilization.DARKNESS, Civilization.FIRE}, "hand", "graveyard", "battle_zone"),
    "Deadzone,_S-Rank_Zombie": _invasion({Civilization.DARKNESS}, "hand", "graveyard"),
    "Redzone_Formula,_Overlordless_Invasion": _invasion({Civilization.FIRE}, "hand"),
    # Parallel Invasion: from the Hyperspatial Zone, onto a costlier non-Psychic Command
    "Redzone_X,_Temporal_Forbidden": _invasion(
        {Civilization.DARKNESS}, "hyperspatial", min_cost=5, non_psychic=True),
}
# Evolution cards that must go on a creature of one of these civilizations
EVOLUTION_BASE_CIVILIZATIONS = {
    "Adamski,_S-Rank_Space": frozenset({Civilization.WATER}),
    "Blackzone,_Forbidden_Lightning_Sonic": _FIRE_DARK,
    "Redzone_X,_Forbidden_Lightning_Sonic": _FIRE_DARK,
    "Deadzone,_S-Rank_Zombie": frozenset({Civilization.DARKNESS}),
    "Redzone_Formula,_Overlordless_Invasion": frozenset({Civilization.FIRE}),
    "Redzone_X,_Temporal_Forbidden": frozenset({Civilization.DARKNESS}),
}
# Dedede Danger Dash: when your creature attacks, pay this to play the card from hand
DANGER_DASH = {"Redzone_Z,_Passionate_Heresy": (4, Civilization.FIRE)}
# While summoning, you may discard a card to pay this much less
DISCARD_SUMMON_DISCOUNT = {"Final_Forbidden_Redtron,_D2V3_/_Forbidden_Hand": 2}
# May be summoned from the graveyard while its owner has a Field
SUMMON_FROM_GRAVEYARD_WITH_FIELD = frozenset({"Dorhakaba,_Final_Forbidden_Delta"})
# While this attacks, the opponent can't use Guard Strike
NO_GUARD_STRIKE_WHILE_ATTACKING = frozenset({"Redzone_Formula,_Overlordless_Invasion"})
# After it first attacks each turn: untap it and destroy its top card
UNTAPS_AFTER_FIRST_ATTACK = frozenset({"Redzone_Formula,_Overlordless_Invasion"})
# During your turn, if you have another fire Command, creatures your opponent would
# put go to the graveyard instead
OPPONENT_CREATURES_TO_GRAVEYARD_ON_YOUR_TURN = frozenset({"Redzone_Z,_Passionate_Heresy"})
# Opponents can't choose these with creature abilities or spells costing this or less
UNCHOOSABLE_BY_COST = {"Black_X,_Temporal_Impulse": 5}
# Protects its controller's creatures whose names contain the word: (word, most cost)
NAMED_UNCHOOSABLE_BY_COST = {"Dokindam_BLACK,_Awakened_Black_End": ("Forbidden", 5)}
# The other side of each Psychic Creature that can turn over (core/psychic_faces.py)
PSYCHIC_BACK_FACES = {
    "Redzone_X,_Temporal_Forbidden": ("Redzone_Basara,_Final_Awakened", {
        "name": "Redzone Basara, Final Awakened", "cost": 12, "power": 15000,
        "civilizations": frozenset({Civilization.DARKNESS}),
        "races": frozenset({"Sonic Command", "Invader", "Initials X"}),
        "keywords": frozenset({Keyword.TRIPLE_BREAKER})}),
    "Black_X,_Temporal_Impulse": ("Dokindam_BLACK,_Awakened_Black_End", {
        "name": "Dokindam BLACK, Awakened Black End", "cost": 99, "power": 99999,
        "civilizations": _FIRE_DARK,
        "races": frozenset({"Forbidden Sonic Command", "Initials X"}),
        "keywords": frozenset({Keyword.BLOCKER, Keyword.TRIPLE_BREAKER})}),
    "STARSCREAM_-ALT_MODE-": ("STARSCREAM_-BOT_MODE-", {
        "name": "STARSCREAM -BOT MODE-", "cost": 6, "power": 6000,
        "civilizations": _FIRE_DARK,
        "races": frozenset({"Sonic Command", "Alien"}),
        "keywords": frozenset({Keyword.DOUBLE_BREAKER})}),
}
# "Whenever this would break a shield, the opponent puts N cards from their deck into
# their graveyard instead"
BREAKS_TO_MILL = {"Adamski,_S-Rank_Space": 2}
# "Whenever this would break a shield, your opponent puts it into their graveyard instead"
BREAKS_TO_GRAVEYARD = frozenset({"Bolmeteus_Sapphire_Dragon"})

# Printed Evolution cards whose card type the loader does not recognize as Evolution
EVOLUTION_SLUGS = frozenset({"CRYMAX_Jaouga"})


def scripted_effects(slug: str, card_id: int) -> tuple[CardEffect, ...] | None:
    """Effects that replace the parsed ones for this card, or None if it is not scripted."""
    abilities = SCRIPTS.get(slug)
    if abilities is None:
        return None
    effects = []
    for index, ability in enumerate(abilities):
        effects.append(
            CardEffect(
                card_id=card_id,
                ability_index=index,
                raw_text=ability.text,
                # A spell's own text is a SPELL effect; watching other spells is a trigger
                effect_type=(
                    EffectType.SPELL if ability.event == CAST and ability.watch == "self"
                    else EffectType.TRIGGERED
                ),
                trigger_event=ability.event,
                effect_action=EffectAction.NONE,
                trigger_condition={},
                effect_target={},
                effect_value={"script": f"{slug}#{ability.key}", "watch": ability.watch},
                is_optional=False,
                is_replacement=False,
                active_in_phase=("any",),
                active_in_zone=("battle_zone",),
                parse_confidence=1.0,
            )
        )
    return tuple(effects)


def script_steps(script_id: str) -> list[tuple[str, dict]]:
    slug, key = script_id.rsplit("#", 1)
    return list(next(a for a in SCRIPTS[slug] if a.key == key).steps)
