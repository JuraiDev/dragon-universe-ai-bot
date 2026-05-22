"""
Knowledge module — game mechanics database for Dragon Universe.

Exports:
    GameDatabase      — central repository for races, training, formulas
    StrategyLibrary   — pre-computed strategies (leveling, combat, builds)
"""

from knowledge.game_db import GameDatabase
from knowledge.strategies import StrategyLibrary

__all__ = [
    "GameDatabase",
    "StrategyLibrary",
]
