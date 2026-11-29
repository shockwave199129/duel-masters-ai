"""core/zones/creature.py — Creature, PowerModifier, EvolutionStackEntry."""

from __future__ import annotations
from core.card_scripts import (
    BREAKER_COUNTS, HYPER_MODE, POWER_ATTACKERS, POWER_PER_OPPONENT_SPELL,
)
from dataclasses import dataclass, field
from typing import Optional

from ..enums import Civilization, Keyword, CardSubtype, CDAFormulaType, EffectAction, GlobalEffectType, INFINITY

# Import _new_uid and number_calc
from .cards import _new_uid
from ..cards import CardDefinition, CardEffect
from core.number_calc import CalculationOp, calculate_dm


# ── Power Modifier ────────────────────────────────────────────────────────────


@dataclass
class PowerModifier:
    """
    A single power modification on a creature.
    Tracks source so it can be removed when source leaves play,
    and duration so it expires at the right time.
    """
    source_uid:    str            # uid of the card that granted this
    amount:        int            # positive = buff, negative = debuff
    duration:      str            # "permanent" | "until_end_of_turn" | "while_in_play"
    is_per_card:   bool = False   # True for "Power Attacker +1000 per fire card"
    per_card_zone: Optional[str] = None   # zone to count (e.g. "mana_zone")
    per_card_civ:  Optional[Civilization] = None  # civilization filter
    calc_op:       CalculationOp = CalculationOp.ADDITION  # rule 108.2 operation type

    def __repr__(self) -> str:
        sign = "+" if self.amount >= 0 else ""
        return f"<PowerMod:{sign}{self.amount} [{self.duration}] from:{self.source_uid}>"


# ── Evolution Stack Entry ──────────────────────────────────────────────────────

@dataclass
class EvolutionStackEntry:
    """
    A single card in an evolution stack (rule 801).
    Stores card identity (uid + definition) and context needed for reconstruction.

    When an evolution creature is built:
      - The top card (newest) is stored in Creature.definition + Creature.uid
      - Previous cards are pushed into evolution_base as EvolutionStackEntry
      - Index 0 = card directly underneath, last = bottom of stack

    IMPORTANT (rule 801.2): The Creature object is the same creature, even after evolution.
    The uid remains the same. Only definition changes at the top.

    For reconstruction (rule 801.4), if the top card leaves:
      - Check next entry: if it can exist standalone, promote it to top
      - Apply rule 801.4c: no re-entry, inherit effects, no new summoning sickness
        (unless under-card was placed via NEO ability same turn — rule 802.3)
      - Apply rule 801.4d: orientation matches the leaving creature
    """
    definition:            CardDefinition
    uid:                   str  = field(default_factory=_new_uid)
    owner:                 int  = 0              # usually same as creature owner
    entered_turn:          int  = 0              # turn this card entered evolution stack
    neo_evolution_placed:  bool = False          # True if placed via NEO Evolution ability (rule 802.3)

    def __repr__(self) -> str:
        return f"<EvolutionEntry:{self.definition.name}[{self.uid}]>"


# ── Creature (Battle Zone Card) ───────────────────────────────────────────────

@dataclass
class Creature:
    """
    A creature card in the battle zone.
    This is the most complex zone object — tracks all in-play state.

    IMPORTANT: current_power is NOT stored here. It is always computed
    fresh from base_power + active modifiers. This prevents stale values.
    """
    definition:          CardDefinition
    uid:                 str  = field(default_factory=_new_uid)

    # Tap state
    is_tapped:           bool = False

    # Summoning sickness — can't attack until next turn (unless Speed Attacker)
    has_summoning_sickness: bool = True
    entered_turn:        int  = 0     # which turn it entered play

    # Power modifications active on this creature
    power_modifiers:     list[PowerModifier] = field(default_factory=list)

    # Evolution stack — cards underneath this creature (rule 801)
    # Index 0 = directly underneath, last = bottom of stack
    # Stores EvolutionStackEntry for full card identity + context
    evolution_stack:     list[EvolutionStackEntry] = field(default_factory=list)

    # Attached cards (cross gear, aura effects)
    attached_cards:      list[CardDefinition] = field(default_factory=list)

    # Temporary boolean flags set by effects
    # e.g. "cannot_attack", "cannot_be_blocked", "cannot_be_destroyed"
    temp_flags:          dict[str, bool] = field(default_factory=dict)

    # Tracks whether this creature attacked this turn (for once-per-turn checks)
    has_attacked_this_turn: bool = False

    # For "on_block" tracking
    is_blocking:         bool = False
    blocking_uid:        Optional[str] = None   # uid of creature it's blocking

    # Hyper Mode (rule 816)
    hyper_mode_released: bool = False

    # Sealed state (rule 116.2) — creature with seal is "ignored"
    # ignored = cannot attack/block, no abilities, cannot be chosen, doesn't tap/untap
    seals:               list = field(default_factory=list)  # list[CardDefinition] face-down

    @property
    def is_ignored(self) -> bool:
        """Rule 116.2: a creature with any seal attached is ignored."""
        return len(self.seals) > 0

    # God linking (rule 804) — component cards of a linked God
    linked_cards:        list = field(default_factory=list)  # list[CardDefinition]

    # Psychic / Dragheart double-face state (rules 805, 807)
    # face = 0: lower-cost face (default); face = 1: awakened/creature face
    # Preserved through flips per rule 805.5 / 807 (same creature object, uid unchanged)
    face:                int = 0

    # Psychic Super / Dragheart Super cell tracking (rules 806, 808)
    is_psychic_cell:     bool = False        # True when this is part of a linked Super Creature
    linked_cells:        list["Creature"] = field(default_factory=list)  # component cells for Super Creatures

    # King Cell combine tracking (rule 814)
    is_king_cell:        bool = False        # True when part of a combined King Creature

    # Twinpact face selection (Rule 810.3) — which face was chosen at summon time
    twinpact_face:       int = 0

    # Static ability tracking — which CardEffect refs are currently applied
    static_effects:      list = field(default_factory=list)  # list[CardEffect] currently active

    # Controller — usually the owner but can change with some effects
    controller:          int = 0   # player index (0 or 1)
    owner:               int = 0   # who owns the card (for "return to owner's hand")

    # Field orientation (rule 308.3 / 701.28) — only meaningful for Field card types
    field_orientation:   str = "upright"  # "upright" | "upside_down"

    # ── Properties ────────────────────────────────────────────────────────────

    @property
    def id(self) -> int:
        return self.definition.id

    @property
    def name(self) -> str:
        return self.definition.name

    @property
    def base_power(self) -> int:
        return self.definition.power or 0

    @property
    def civilizations(self) -> frozenset[Civilization]:
        # Rule 806.1f / 808.1e: Psychic/Dragheart Cells carry the full Super Creature's civilizations.
        # When part of a Super Creature, return the civilizations of all constituent cells combined.
        if self.is_psychic_cell and self.linked_cells:
            civs = set()
            for cell in self.linked_cells:
                civs.update(cell.definition.civilizations)
            return frozenset(civs)
        return self.definition.civilizations

    @property
    def races(self) -> frozenset[str]:
        """Effective races — includes races from evolution base if relevant."""
        return self.definition.races

    def compute_power(self, game_state_ref=None) -> int:
        """
        Always call this to get current power. Never cache.
        game_state_ref needed for per-card modifiers (Power Attacker) and CDA formulas.
        
        Rule 108.1c: ∞ power is treated as larger than any finite number.
        If a creature has ∞ power and receives -∞, it is destroyed.
        """
        # ── Infinity power check (Rule 108.1c) ─────────────────────────────────
        # Check for -∞ modifier first (destroys creature)
        for mod in self.power_modifiers:
            if mod.amount == -INFINITY:
                return -INFINITY  # sentinel for "should be destroyed"
        
        if self.definition.is_infinite_power:
            return INFINITY

        # ── Power fix (from POWER_FIX effect action) ──────────────────────────────
        # Highest priority — overrides everything including CDA
        fixed_power = self.temp_flags.get("_power_fix")
        if fixed_power is not None:
            return int(fixed_power)

        # ── Global power fix (ALL_CREATURES_POWER_FIX) ────────────────────────────
        # Same priority as per-card power fix — overrides CDA and standard computation
        if game_state_ref is not None:
            global_fix = game_state_ref.global_effects.get_all_creatures_power_fix(self.controller)
            if global_fix is not None:
                return global_fix

        # ── CDA (Characteristic-Defining Ability) ────────────────────────────────
        # Released Hyper Mode power replaces the normal power (rule 816.2b)
        hyper = HYPER_MODE.get(self.definition.slug) if self.hyper_mode_released else None
        cda = self.definition.cda_formula_type
        if cda != CDAFormulaType.NONE:
            cda_base = self._compute_cda_power(game_state_ref)
            # CDA base replaces printed base_power; power_modifiers still apply on top
            total = cda_base
            for mod in self.power_modifiers:
                if mod.is_per_card and game_state_ref is not None:
                    count = game_state_ref.count_cards_in_zone(
                        player=self.controller,
                        zone=mod.per_card_zone,
                        civilization=mod.per_card_civ
                    )
                    total += mod.amount * count
                else:
                    total += mod.amount
            # Add global power bonus (e.g. "all your creatures get +2000 power")
            if game_state_ref is not None:
                total += game_state_ref.global_effects.get_global_power_bonus(self.controller, self.controller)
            # Apply layer 7 power modifiers on top of CDA base (Rule 613)
            return self._apply_layer_power_modifiers(total, game_state_ref)

        # ── Standard power computation (Rule 108.2) ───────────────────────────────
        # Build modifier list with calculation operations
        modifiers: list[tuple[int, CalculationOp]] = []
        for mod in self.power_modifiers:
            if mod.is_per_card and game_state_ref is not None:
                count = game_state_ref.count_cards_in_zone(
                    player=self.controller,
                    zone=mod.per_card_zone,
                    civilization=mod.per_card_civ
                )
                modifiers.append((mod.amount * count, mod.calc_op))
            else:
                # Negative amounts are treated as subtraction per Rule 108.2
                if mod.amount < 0:
                    modifiers.append((abs(mod.amount), CalculationOp.SUBTRACTION))
                else:
                    modifiers.append((mod.amount, mod.calc_op))
        # Add per-card global power bonuses (static aura effects)
        if game_state_ref is not None:
            bonus = game_state_ref.global_effects.get_per_card_power_bonus(self)
            if bonus > 0:
                modifiers.append((bonus, CalculationOp.ADDITION))
            # Add global power bonus (e.g. "all creatures get +2000 power")
            g_bonus = game_state_ref.global_effects.get_global_power_bonus(self.controller, self.controller)
            if g_bonus > 0:
                modifiers.append((g_bonus, CalculationOp.ADDITION))

        # ── POWER_ATTACKER (rule 112.3g): +N power when attacking ──────────────
        # Set by action_executor when attack is declared; cleared end of turn
        if self.temp_flags.get("power_attacker_active"):
            for effect in self.definition.effects:
                if effect.effect_action == EffectAction.POWER_ATTACKER:
                    try:
                        amount = int(effect.effect_value.get("amount", 0))
                    except (ValueError, TypeError):
                        amount = 0
                    if amount:
                        modifiers.append((amount, CalculationOp.ADDITION))

        # Scripted "Power attacker +N": only while this creature is the attacker
        bonus = POWER_ATTACKERS.get(self.definition.slug)
        attack = getattr(game_state_ref, "attack_context", None)
        if (bonus and attack is not None and attack.attacker_uid == self.uid
                and not self.temp_flags.get("abilities_ignored")):
            modifiers.append((bonus, CalculationOp.ADDITION))

        per_spell = POWER_PER_OPPONENT_SPELL.get(self.definition.slug)
        if (per_spell and game_state_ref is not None
                and not self.temp_flags.get("abilities_ignored")):
            opposing_hand = game_state_ref.players[1 - self.controller].hand
            held = sum(1 for card in opposing_hand if card.definition.is_spell())
            if held:
                modifiers.append((per_spell * held, CalculationOp.ADDITION))

        base = calculate_dm(hyper["power"] if hyper else self.base_power, modifiers)

        # ── Layer 7 power modifiers (Rule 613) ──────────────────────────────────
        # After standard computation, apply layer-ordered power modifications.
        # Layer 7a fixes override the computed value; Layer 7b modifiers stack on top.
        return self._apply_layer_power_modifiers(base, game_state_ref)

    def _apply_layer_power_modifiers(self, base_power: int, game_state_ref=None) -> int:
        """
        Apply Layer 7 (POWER_TOUGHNESS) effects from the layer system (Rule 613).

        Layer 7a: Fix power effects — override the computed value entirely.
        Layer 7b: Increment/decrement modifiers — stack in timestamp order.

        If no layer effects are registered, returns base_power unchanged.
        This makes the layer system a live, deterministic ordering mechanism
        for power modifications.
        """
        if game_state_ref is None:
            return base_power

        try:
            from engine.layers import Layer
            layer_mods = game_state_ref.layer_effects.get_layer_power_modifiers(
                player=self.controller, controller=self.controller
            )
        except (ImportError, AttributeError):
            return base_power

        if not layer_mods:
            return base_power

        # Layer 7a: Check for fix effects (highest priority within Layer 7)
        for layered in layer_mods:
            eff = layered.effect
            if eff.effect_type == GlobalEffectType.ALL_CREATURES_POWER_FIX:
                if eff.target_player is not None and eff.target_player != self.controller:
                    continue
                return eff.power_mod_amount

        # Layer 7b: Apply increment/decrement modifiers in timestamp order
        power = base_power
        for layered in layer_mods:
            eff = layered.effect
            if eff.effect_type == GlobalEffectType.ALL_CREATURES_POWER_MOD:
                if eff.target_player is not None and eff.target_player != self.controller:
                    continue
                power += eff.power_mod_amount
        return max(power, 0)  # Rule 108.1b: treat negative as 0

    def effective_power(self, game_state_ref=None) -> int:
        """
        Rule 108.1b: When referencing a creature's power, a negative value
        is treated as 0. The actual compute_power() can return negative
        values (so the SBA can detect and destroy the creature), but any
        caller that is *referencing* the power for comparison, battle, or
        arithmetic purposes should use this method.

        Examples:
          - Battle: attacker 5000 vs defender -1000 → defender treated as 0,
            so attacker wins (and defender is then destroyed by the SBA).
          - Card effect "choose creatures whose total power equals 11000":
            a -1000-power creature contributes 0, not -1000.
        """
        # -∞ is the explicit "destroyed" sentinel — preserve it
        actual = self.compute_power(game_state_ref)
        if actual == -INFINITY:
            return -INFINITY
        return max(0, actual)

    def _compute_cda_power(self, game_state_ref=None) -> int:
        """
        Compute the CDA base power from the card's CDA formula.
        Called by compute_power() when cda_formula_type != NONE.
        """
        cda = self.definition.cda_formula_type

        if cda == CDAFormulaType.FIXED:
            return self.definition.cda_fixed_value

        if cda == CDAFormulaType.HAND_COUNT_MULT:
            if game_state_ref is None:
                return 0
            count = game_state_ref.count_cards_in_zone(
                player=self.controller,
                zone="hand",
                civilization=self.definition.cda_filter_civ
            )
            return count * self.definition.cda_multiplier

        if cda == CDAFormulaType.BATTLE_ZONE_COUNT_MULT:
            if game_state_ref is None:
                return 0
            count = game_state_ref.count_cards_in_zone(
                player=self.controller,
                zone="battle_zone",
                civilization=self.definition.cda_filter_civ
            )
            return count * self.definition.cda_multiplier

        if cda == CDAFormulaType.MANA_COUNT_MULT:
            if game_state_ref is None:
                return 0
            count = game_state_ref.count_cards_in_zone(
                player=self.controller,
                zone="mana_zone",
                civilization=self.definition.cda_filter_civ
            )
            return count * self.definition.cda_multiplier

        if cda == CDAFormulaType.SHIELD_COUNT_MULT:
            if game_state_ref is None:
                return 0
            count = game_state_ref.count_cards_in_zone(
                player=self.controller,
                zone="shield_zone",
                civilization=self.definition.cda_filter_civ
            )
            return count * self.definition.cda_multiplier

        # Fallback (should not reach here if cda != NONE)
        return self.base_power

    # ── Keyword checks (delegate to definition + temp flags) ──────────────────

    def has_keyword(self, kw: Keyword) -> bool:
        # Ignored abilities hide printed keywords, not ones another card grants
        printed = (self.definition.has_keyword(kw)
                   and not self.temp_flags.get("abilities_ignored") and not self.seals)
        return bool(printed or self.temp_flags.get(kw.value, False)
                    or kw.value in self.temp_flags.get("granted_keywords", ()))

    def can_attack(self, *, ignore_sickness: bool = False) -> bool:
        if self.is_ignored:          # rule 116.2: ignored creatures cannot attack
            return False
        if "locked_until_turn_of" in self.temp_flags:
            return False
        if self.temp_flags.get("cannot_attack", False) or self.has_keyword(Keyword.CANNOT_ATTACK):
            return False
        if self.is_tapped:
            return False

        # Rule 805.6: Awakened Psychic Creatures have no summoning sickness
        if self.face == 1 and self.definition.card_subtype == CardSubtype.PSYCHIC:
            # face=1 indicates awakened Psychic; no sickness check needed
            return True

        # Rule 808.1a: Dragheart Super Creatures have no summoning sickness
        if (self.definition.card_subtype == CardSubtype.DRAGHEART 
            and self.linked_cells):
            # Dragheart Super Creature (has linked cells); no sickness check needed
            return True

        # Rule 805.6a: Even if awakened Psychic flips back, it has no sickness if in BZ since turn start
        # This is already handled by checking face=1 above, but keep the standard sickness check as fallback
        if (not ignore_sickness and self.has_summoning_sickness
                and not self.has_keyword(Keyword.SPEED_ATTACKER)):
            return False
        return True

    def can_attack_players(self) -> bool:
        if self.has_keyword(Keyword.CANNOT_ATTACK_PLAYERS):
            return False
        return not self.temp_flags.get("cannot_attack_players", False)

    def can_be_blocked(self) -> bool:
        return not (
            self.has_keyword(Keyword.CANNOT_BE_BLOCKED)
            or self.temp_flags.get("cannot_be_blocked", False)
        )

    def can_be_destroyed(self) -> bool:
        return not self.temp_flags.get("cannot_be_destroyed", False)

    def is_protected_from(self, effect_source_civ: str | None = None, effect_source_race: str | None = None) -> bool:
        """
        Check if this creature is protected from an effect based on civilization or race.
        
        Rule: Protection prevents targeting/destruction by effects from specific civilizations/races.
        Returns True if this creature has protection that blocks the effect source.
        
        Args:
            effect_source_civ: Civilization of the effect source (or None)
            effect_source_race: Race of the effect source (or None)
        
        Returns:
            True if protected from the source, False otherwise
        """
        protection_info = self.temp_flags.get("protection")
        if not protection_info or not isinstance(protection_info, dict):
            return False
        
        from_civs = protection_info.get("from_civ", [])
        from_races = protection_info.get("from_race", [])

        def _as_str(value) -> str | None:
            if value is None:
                return None
            if hasattr(value, "value"):
                return str(value.value)
            return str(value)

        # Check civilization protection
        source_civ = _as_str(effect_source_civ)
        if source_civ and from_civs:
            if isinstance(from_civs, str):
                from_civs = [from_civs]
            if source_civ.lower() in [_as_str(c).lower() for c in from_civs if _as_str(c)]:
                return True

        # Check race protection
        source_race = _as_str(effect_source_race)
        if source_race and from_races:
            if isinstance(from_races, str):
                from_races = [from_races]
            if source_race.lower() in [_as_str(r).lower() for r in from_races if _as_str(r)]:
                return True
        
        return False
    
    def has_protection(self) -> bool:
        """Quick check: does this creature have ANY protection active?"""
        protection_info = self.temp_flags.get("protection")
        if not protection_info or not isinstance(protection_info, dict):
            return False
        from_civs = protection_info.get("from_civ", [])
        from_races = protection_info.get("from_race", [])
        return bool(from_civs or from_races)

    def is_blocker(self) -> bool:
        """Rule 116.2: ignored creatures cannot block."""
        return self.has_keyword(Keyword.BLOCKER) and not self.is_ignored

    def is_guardman(self) -> bool:
        return self.has_keyword(Keyword.GUARDMAN) and not self.is_ignored

    def shields_broken_on_attack(self) -> int:
        if self.temp_flags.get("abilities_ignored"):
            return 1
        hyper = HYPER_MODE.get(self.definition.slug)
        if hyper and self.hyper_mode_released:
            return hyper["breaker"]
        return BREAKER_COUNTS.get(self.definition.slug) or self.definition.shields_broken()

    def set_flag(self, flag: str, value: bool = True) -> None:
        self.temp_flags[flag] = value

    def clear_flag(self, flag: str) -> None:
        self.temp_flags.pop(flag, None)

    def clear_eot_flags(self) -> None:
        """
        Clear all temporary flags that expire end of turn (rule 512.1).
        
        Includes:
        - Combat restrictions (cannot_attack, cannot_be_blocked, cannot_be_destroyed, cannot_attack_players)
        - Mandatory actions (must_attack, must_block, cannot_block) — rule 506.1b / 507.1b
        - Protection (when duration is until_end_of_turn) — rule 701 / TODO 11
        - Power attacker active flag
        - Gained control: revert controller + owner if duration is until_end_of_turn (TODO 11)
        """
        eot_flags = {
            "cannot_attack", "cannot_be_blocked", "cannot_be_destroyed",
            "cannot_attack_players", "power_attacker_active",
            # Tier 3 additions
            "must_attack", "must_block", "cannot_block",
            "protection",  # protection itself; _until_end_of_turn variants handled separately
            "over_drive_used",
        }
        for flag in list(self.temp_flags):
            if flag in eot_flags:
                del self.temp_flags[flag]

    def remove_eot_power_modifiers(self) -> None:
        """Remove power modifiers that expire at end of turn."""
        self.power_modifiers = [
            m for m in self.power_modifiers
            if m.duration != "until_end_of_turn"
        ]

    def revert_gained_control_if_eot(self) -> tuple[bool, int, int] | None:
        """
        If this creature has gained_control with until_end_of_turn duration, revert it.
        
        Returns (was_reverted, original_controller, original_owner) or None if not reverted.
        Caller must move creature back to original player's battle zone and restore effects.
        
        Rule: gained control expires at end of turn (standard unless effect says "permanent").
        """
        gained_control_info = self.temp_flags.get("gained_control")
        if not gained_control_info or not isinstance(gained_control_info, dict):
            return None
        
        duration = gained_control_info.get("duration", "until_end_of_turn")
        if duration != "until_end_of_turn":
            # "permanent" control effects survive EOT
            return None
        
        original_controller = gained_control_info.get("original_controller")
        if original_controller is None:
            return None
        
        # Revert controller and owner
        self.controller = original_controller
        self.owner = original_controller
        
        # Clear the gained_control flag
        self.temp_flags.pop("gained_control", None)
        
        return (True, original_controller, original_controller)

    def tap(self) -> None:
        self.is_tapped = True

    def untap(self) -> None:
        self.is_tapped = False

    def clear_summoning_sickness(self) -> None:
        self.has_summoning_sickness = False

    # ── Evolution stack helpers (rule 801) ─────────────────────────────────────

    def is_evolution_creature(self) -> bool:
        """True if this creature has cards stacked underneath it."""
        return len(self.evolution_stack) > 0

    def is_field(self) -> bool:
        """True if this battle-zone object is a Field card (rule 308)."""
        from ..enums import CardType
        return self.definition.card_type == CardType.FIELD

    def get_evolution_base_definitions(self) -> list[CardDefinition]:
        """
        Backward-compatibility helper: return all definitions in the evolution stack.
        Used for rule checks that reference "evolution base card".
        Rule 200.3a: characteristics of under-cards are ignored during normal gameplay.
        """
        return [entry.definition for entry in self.evolution_stack]

    def get_under_card_uids(self) -> list[str]:
        """Return list of UIDs for all cards in evolution stack (top to bottom)."""
        return [entry.uid for entry in self.evolution_stack]

    def push_to_evolution_stack(self, entry: EvolutionStackEntry) -> None:
        """Push a card onto the evolution stack (becomes the new 'directly underneath')."""
        self.evolution_stack.insert(0, entry)

    def pop_from_evolution_stack(self) -> Optional[EvolutionStackEntry]:
        """Remove and return the top card from evolution stack, or None if empty."""
        if self.evolution_stack:
            return self.evolution_stack.pop(0)
        return None

    def peek_under_card(self) -> Optional[EvolutionStackEntry]:
        """Look at the top card in the evolution stack without removing it."""
        if self.evolution_stack:
            return self.evolution_stack[0]
        return None

    def get_all_under_cards(self) -> list[EvolutionStackEntry]:
        """Return copy of entire evolution stack (for iteration, inspection)."""
        return list(self.evolution_stack)

    # ── NEO Evolution state helpers (rule 802) ─────────────────────────────────

    def is_neo_evolution_creature(self) -> bool:
        """
        Rule 802.2: A NEO Creature is treated as a "NEO Evolution Creature" while it
        is in the Battle Zone with a card underneath it via the NEO Evolution ability,
        or while it is attempting to enter the Battle Zone as a NEO Evolution Creature.
        While in other zones, it is treated as a non-evolution creature.
        """
        # Must have the NEO or G-NEO subtype
        if self.definition.card_subtype not in (CardSubtype.NEO, CardSubtype.G_NEO):
            return False
        
        # Must have an underlying card
        return self.is_evolution_creature()

    def check_neo_summoning_sickness_recovery(self, current_turn: int) -> bool:
        """
        Rule 802.3: If a NEO Creature has a card underneath it, it is treated as a
        "NEO Evolution Creature" and does not suffer from summoning sickness. However,
        if the underlying card is removed by some method during the same turn it was
        played, it is no longer a "NEO Evolution Creature" and cannot attack due to
        "summoning sickness."

        This helper checks if a NEO creature that lost its underlying card during the
        same turn it was NEO-evolved should have summoning sickness restored.

        Returns True if summoning sickness should be restored (i.e., the creature was
        NEO-evolved this turn and now has no underlying card).
        """
        # Only applies to NEO creatures
        if self.definition.card_subtype not in (CardSubtype.NEO, CardSubtype.G_NEO):
            return False
        
        # Must have entered this turn (to check same-turn rule)
        if self.entered_turn != current_turn:
            return False
        
        # Now has no underlying card
        if self.is_evolution_creature():
            return False
        
        # Check if there was a NEO-evolution card placed this turn
        # (This is checked via the temp_flags set when the card was evolved)
        if self.temp_flags.get("_neo_evolved_this_turn", False):
            return True
        
        return False

    def get_neo_underlying_entry_info(self) -> Optional[tuple[EvolutionStackEntry, bool]]:
        """
        Helper to get the current underlying card and whether it was placed via
        NEO Evolution ability (rule 802.3).

        Rule 802.3: Whether the underlying card was placed via NEO ability matters
        for determining if summoning sickness applies when it's removed.

        Returns: Tuple of (EvolutionStackEntry, was_placed_via_neo_ability) or None
        """
        under_entry = self.peek_under_card()
        if not under_entry:
            return None
        
        return (under_entry, under_entry.neo_evolution_placed)

    # ── Static ability application ───────────────────────────────────────────────

    def apply_static_effects(self, game_state) -> None:
        """
        Read this creature's static effects from its CardDefinition and apply them
        to the game state. Called when the creature enters the battle zone.

        Handles:
          - Power modifiers to other creatures (via GlobalEffectRegistry)
          - Keyword grants to other creatures (via GlobalEffectRegistry)
          - Registration of per-card global effects
          - Registration of triggered effects in TriggerRegistry

        NOTE: Phase filtering is applied at entry time. For proper phase-gated
        static effects (e.g., effects that only work during MAIN phase), the engine
        would need to re-evaluate static effects on phase changes. This is a
        partial implementation - effects with active_in_phase restrictions will
        only be applied if the creature enters during an active phase.
        """
        from core.card_scripts import ENTERS_TAPPED, EX_LIFE, OPPONENT_CREATURES_ENTER_TAPPED
        from core.continuous_rules import controls, has_abilities, sync_ignored_abilities
        from core.enums import CardType
        from core.global_effects import GlobalEffect, GlobalEffectType
        from core.enums import Phase, TriggerEvent

        sync_ignored_abilities(game_state)
        # Only on arrival: effects are re-applied later, which must not tap again
        tapped_by_card = (self.definition.card_type == CardType.CREATURE
                          and controls(game_state, 1 - self.controller, OPPONENT_CREATURES_ENTER_TAPPED))
        if ((has_abilities(self) and self.definition.slug in ENTERS_TAPPED or tapped_by_card)
                and not self.temp_flags.get("put_tapped")):
            self.temp_flags["put_tapped"] = True
            self.is_tapped = True
        # "As you put this creature": part of entering, so it is not a trigger that
        # could be delayed or stopped
        if has_abilities(self) and self.definition.slug in EX_LIFE and not self.temp_flags.get("ex_life_used"):
            self.temp_flags["ex_life_used"] = True
            owner = game_state.players[self.controller]
            if owner.deck:
                from core.zones.cards import ShieldCard
                shield = ShieldCard(definition=owner.deck.pop(0))
                owner.note_deck()
                owner.shield_zone.append(shield)
                self.temp_flags["ex_life_shield"] = shield.uid

        # Inline phase filtering to avoid circular import with engine.action_generator
        def _effect_active_in_phase(effect, phase: Phase) -> bool:
            active_phases = effect.active_in_phase
            if not active_phases:
                return False
            if "any" in active_phases:
                return True
            phase_name = phase.name.lower()
            if phase_name in active_phases:
                return True
            if phase.is_attack_subphase() and "attack" in active_phases:
                return True
            return False

        def _filter_effects_by_phase(effects, phase):
            return [e for e in effects if _effect_active_in_phase(e, phase)]

        current_phase = game_state.current_phase
        effects = self.definition.get_static_effects()
        effects = _filter_effects_by_phase(effects, current_phase)

        # Register triggered effects in the trigger registry
        # Get ALL triggered effects (not phase-filtered for registration - they'll be filtered at fire time)
        all_effects = self.definition.get_triggered_effects()
        for i, card_effect in enumerate(all_effects):
            if card_effect.trigger_event != TriggerEvent.NONE:
                game_state.trigger_registry.register(
                    source_uid=self.uid,
                    source_card_id=self.id,
                    ability_index=i,
                    effect=card_effect,
                )

        for card_effect in effects:
            self.static_effects.append(card_effect)

            action = card_effect.effect_action
            target = card_effect.effect_target
            value = card_effect.effect_value

            if action == EffectAction.POWER_MODIFY:
                # e.g. "your other Fire creatures get +1000 power"
                amount = value.get("amount", 0)
                filter_civ = target.get("civilization")
                filter_race = target.get("race")
                target_scope = target.get("scope", "own")  # "own" | "opponent" | "all"
                exclude_self = target.get("exclude_self", True)

                eff = GlobalEffect(
                    effect_type=GlobalEffectType.PER_CARD_POWER_MOD,
                    applied_by_uid=self.uid,
                    applied_by_card=self.id,
                    controller=self.controller,
                    target_player=None if target_scope == "all" else self.controller,
                    duration="while_in_play",
                    power_mod_amount=amount,
                    power_mod_target=target_scope,
                    per_card_filter_civ=filter_civ,
                    per_card_filter_race=filter_race,
                    per_card_filter_self=exclude_self,
                )
                game_state.global_effects.add(eff)

                # Also register in layer_effects for deterministic ordering (Rule 613)
                try:
                    from engine.layers import Layer
                    game_state.layer_effects.add(eff, Layer.POWER_TOUGHNESS)
                except (ImportError, AttributeError):
                    pass

            elif action == EffectAction.GIVE_KEYWORD:
                # e.g. "your creatures gain Blocker"
                keyword = value.get("keyword")
                if keyword is None:
                    keyword = value.get("granted_keyword")
                if keyword is None:
                    continue
                filter_civ = target.get("civilization")
                filter_race = target.get("race")
                target_scope = target.get("scope", "own")

                eff = GlobalEffect(
                    effect_type=GlobalEffectType.PER_CARD_KEYWORD_GRANT,
                    applied_by_uid=self.uid,
                    applied_by_card=self.id,
                    controller=self.controller,
                    target_player=None if target_scope == "all" else self.controller,
                    duration="while_in_play",
                    grant_keyword=keyword,
                    grant_to_civ=filter_civ,
                    grant_to_race=filter_race,
                    grant_to_controller=self.controller if target_scope == "own" else None,
                )
                game_state.global_effects.add(eff)

            elif action == EffectAction.COST_REDUCE:
                # e.g. "Your spells cost 1 less to cast"
                amount = value.get("amount", 0)
                target_scope = target.get("scope", "own")
                eff = GlobalEffect(
                    effect_type=GlobalEffectType.COST_REDUCE,
                    applied_by_uid=self.uid,
                    applied_by_card=self.id,
                    controller=self.controller,
                    target_player=self.controller if target_scope == "own" else (None if target_scope == "all" else 1 - self.controller),
                    duration="while_in_play",
                    cost_mod_amount=amount,
                )
                game_state.global_effects.add(eff)

            elif action == EffectAction.COST_INCREASE:
                # e.g. "Your opponent's spells cost 1 more to cast"
                amount = value.get("amount", 0)
                target_scope = target.get("scope", "opponent")
                eff = GlobalEffect(
                    effect_type=GlobalEffectType.COST_INCREASE,
                    applied_by_uid=self.uid,
                    applied_by_card=self.id,
                    controller=self.controller,
                    target_player=self.controller if target_scope == "own" else (None if target_scope == "all" else 1 - self.controller),
                    duration="while_in_play",
                    cost_mod_amount=amount,
                )
                game_state.global_effects.add(eff)

            elif (
                action == EffectAction.NONE
                and card_effect.is_replacement_effect()
                # The engine can only "prevent". Assuming it for any other
                # "instead" text would make the creature impossible to remove.
                and value.get("action") == "prevent"
            ):
                # Replacement effect — register with ReplacementEffectRegistry (rule 609)
                from engine.replacement import ReplacementEffect

                # Determine which event type this replacement applies to
                event_type = self._resolve_replacement_event_type(card_effect)
                if event_type is not None:
                    applies_to = card_effect.effect_target.get("scope", "self")
                    rep = ReplacementEffect(
                        event_type=event_type,
                        source_uid=self.uid,
                        source_card_id=self.id,
                        controller=self.controller,
                        condition=card_effect.trigger_condition,
                        replacement_action="prevent",
                        replacement_value=card_effect.effect_value,
                        applies_to=applies_to,
                    )
                    game_state.replacement_effects.register(rep)

    @staticmethod
    def _resolve_replacement_event_type(card_effect: CardEffect) -> Optional[str]:
        """
        Map a replacement CardEffect's trigger_event to an EventType constant.
        Returns None if the event type is not yet supported.
        """
        from engine.replacement import EventType
        from core.enums import TriggerEvent

        te = card_effect.trigger_event
        if te == TriggerEvent.ON_DESTROY:
            return EventType.DESTROY
        elif te == TriggerEvent.ON_LEAVE_BATTLE_ZONE:
            return EventType.LEAVE_BATTLE_ZONE
        elif te == TriggerEvent.ON_DRAW:
            return EventType.DRAW
        elif te == TriggerEvent.ON_BREAK_SHIELD:
            return EventType.SHIELD_BREAK
        elif te == TriggerEvent.BEFORE_BREAK:
            return EventType.SHIELD_BREAK
        # Other trigger events can be mapped as support expands
        return None

    def remove_static_effects(self, game_state) -> None:
        """
        Remove all static effects that this creature has applied to the game state.
        Called when the creature leaves the battle zone.

        Cleans up:
        - GlobalEffectRegistry (power mods, keyword grants, etc.)
        - LayerEffectRegistry (rule 613 layered power/keyword effects)
        - ReplacementEffectRegistry (rule 609 replacement effects)
        - TriggerRegistry (triggered effects)
        """
        self.static_effects.clear()
        game_state.global_effects.remove_by_source(self.uid)
        game_state.layer_effects.remove_by_source(self.uid)
        game_state.replacement_effects.unregister(self.uid)
        game_state.trigger_registry.unregister_source(self.uid)

    def reapply_static_effects(self, game_state) -> None:
        """
        Re-evaluate and re-apply static effects based on the current phase.
        
        This is called when the game phase changes, to handle static effects
        that have phase restrictions (active_in_phase != ("any",)).
        
        Only re-applies if the creature has static effects with non-"any" phase restrictions,
        to avoid unnecessary work for creatures with always-active static effects.
        """
        # Check if any static effects have phase restrictions
        has_phase_restricted = False
        for effect in self.definition.get_static_effects():
            active_phases = effect.active_in_phase
            if active_phases and "any" not in active_phases:
                has_phase_restricted = True
                break
        
        if not has_phase_restricted:
            return  # No phase-restricted effects, nothing to re-evaluate
        
        # Remove existing static effects and re-apply with current phase
        self.remove_static_effects(game_state)
        self.apply_static_effects(game_state)

    def __repr__(self) -> str:
        state = []
        if self.is_tapped: state.append("tapped")
        if self.has_summoning_sickness: state.append("sick")
        if self.temp_flags: state.append(str(self.temp_flags))
        state_str = f" ({', '.join(state)})" if state else ""
        return f"<Creature:{self.definition.name}[{self.uid}] {self.base_power}{state_str}>"
