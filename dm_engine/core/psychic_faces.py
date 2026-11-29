"""
core/psychic_faces.py - the other side of double-sided Psychic Creatures (rule 805).

The card database holds only the side a card starts with. The other side is the
same physical card, so it keeps the card id; its printed details are listed here.

This module imports only core modules.
"""

from __future__ import annotations

from dataclasses import replace

from core.card_scripts import PSYCHIC_BACK_FACES, scripted_effects
from core.cards import CardDefinition

_backs: dict[str, CardDefinition] = {}
_fronts: dict[str, CardDefinition] = {}


def has_back_face(definition) -> bool:
    return definition.slug in PSYCHIC_BACK_FACES


def back_face(front: CardDefinition) -> CardDefinition:
    """The side a Psychic Creature turns to."""
    slug, details = PSYCHIC_BACK_FACES[front.slug]
    built = _backs.get(front.slug)
    if built is None or _fronts[slug] is not front:
        built = replace(
            front, slug=slug, effects=scripted_effects(slug, front.id) or (), **details)
        _backs[front.slug] = built
        _fronts[slug] = front
    return built


def front_face(definition: CardDefinition) -> CardDefinition:
    """The side the card shows in the Hyperspatial Zone."""
    return _fronts.get(definition.slug, definition)
