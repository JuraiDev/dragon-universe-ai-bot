"""
Character Manager package for DU AI Bot.

Manages multiple characters across accounts with optimal build selection,
progression tracking, skill learning, and strategy-aware character matching.

Example::

    from character_manager import CharacterManager, CharacterFactory

    cm = CharacterManager("data/characters.db")
    factory = CharacterFactory(cm)

    # Create an optimal character
    char = factory.create_optimal_character("my_account", strategy="pvp")

    # Track progression
    cm.update_progression(char["char_id"], {
        "power_level": 50000,
        "tier": "C",
        "level": 25,
    })

    # Find best character for a strategy
    best = cm.get_character_for_strategy("pvp")
"""

from character_manager.manager import (
    BUILDS,
    RACE_MODIFIERS,
    RACE_STRATEGIES,
    Character,
    CharacterFactory,
    CharacterManager,
    calculate_level,
    calculate_tier,
    xp_for_next_level,
)

__all__ = [
    "BUILDS",
    "RACE_MODIFIERS",
    "RACE_STRATEGIES",
    "Character",
    "CharacterFactory",
    "CharacterManager",
    "calculate_level",
    "calculate_tier",
    "xp_for_next_level",
]
