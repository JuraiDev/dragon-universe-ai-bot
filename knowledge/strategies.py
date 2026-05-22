"""
Pre-computed strategy library for Dragon Universe.

Contains optimal leveling paths, combat rotations, and build orders for every
supported race.  All lookups are pure dict / list operations — safe for the
main-loop hot path.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from brain.game_state import Action

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pre-computed leveling paths — tier ranges and optimal activities
# ---------------------------------------------------------------------------

LEVELING_PATHS: dict[str, list[dict[str, Any]]] = {
    "early": [  # tiers 1–10
        {"tier_range": (1, 3), "activity": "train", "location": "Earth", "notes": "Basic train verb, no risk"},
        {"tier_range": (3, 5), "activity": "shadow_spar", "location": "Earth", "notes": "Find a partner for sparring"},
        {"tier_range": (5, 8), "activity": "time_chamber", "location": "Time Chamber", "notes": "First chamber session — huge gains"},
        {"tier_range": (8, 10), "activity": "leech", "location": "Earth", "notes": "Find a stronger player to leech from"},
    ],
    "mid": [  # tiers 10–25
        {"tier_range": (10, 15), "activity": "leech", "location": "Earth", "notes": "Optimal leech range — find 3-4x BP players"},
        {"tier_range": (15, 20), "activity": "time_chamber", "location": "Time Chamber", "notes": "Chamber every cooldown"},
        {"tier_range": (20, 25), "activity": "shadow_spar", "location": "Space", "notes": "Group sparring in safe zone"},
    ],
    "late": [  # tiers 25–50
        {"tier_range": (25, 30), "activity": "leech", "location": "Space", "notes": "Leech from ascended players"},
        {"tier_range": (30, 35), "activity": "meditation", "location": "Sacred World", "notes": "Force training for god forms"},
        {"tier_range": (35, 40), "activity": "time_chamber", "location": "Time Chamber", "notes": "Pre-ascension grinding"},
        {"tier_range": (40, 45), "activity": "leech", "location": "God Realm", "notes": "Leech from gods/divine beings"},
        {"tier_range": (45, 50), "activity": "shadow_spar", "location": "God Realm", "notes": "Final push to max tier"},
    ],
    "post_50": [  # tiers 50+
        {"tier_range": (50, 99), "activity": "meditation", "location": "Any", "notes": "Post-max tier — maximize stats"},
    ],
}

# ---------------------------------------------------------------------------
# Combat rotations — race / form / opponent specific
# ---------------------------------------------------------------------------

COMBAT_ROTATIONS: dict[str, dict[str, dict[str, list[str]]]] = {
    "Saiyan": {
        "SSJ": {
            "pve": ["toggle_combo", "target_lock", "melee", "melee", "ki_blast", "power_up"],
            "pvp": ["target_lock", "dodge", "melee", "heavy_attack", "ki_wave", "transform"],
            "boss": ["toggle_combo", "target_lock", "melee", "ki_blast", "ki_blast", "dodge", "heal"],
        },
        "SSJ2": {
            "pve": ["toggle_combo", "target_lock", "melee", "ki_blast", "ki_wave", "power_up"],
            "pvp": ["target_lock", "dodge", "heavy_attack", "ki_wave", "transform", "ultimate"],
            "boss": ["toggle_combo", "target_lock", "ki_wave", "dodge", "ki_wave", "heal", "power_up"],
        },
        "Base": {
            "pve": ["train", "target_lock", "melee", "melee", "ki_blast"],
            "pvp": ["target_lock", "dodge", "melee", "flee"],
            "boss": ["target_lock", "melee", "dodge", "flee"],
        },
    },
    "Majin": {
        "Super Majin": {
            "pve": ["absorb", "target_lock", "melee", "energy_attack", "regenerate"],
            "pvp": ["target_lock", "absorb", "energy_attack", "melee", "regenerate"],
            "boss": ["absorb", "target_lock", "energy_attack", "regenerate", "dodge"],
        },
        "Base": {
            "pve": ["target_lock", "melee", "melee", "energy_attack"],
            "pvp": ["target_lock", "absorb", "flee"],
            "boss": ["target_lock", "melee", "dodge", "flee"],
        },
    },
    "Frost Lord": {
        "Final Form": {
            "pve": ["target_lock", "melee", "death_ball", "dodge", "ki_blast"],
            "pvp": ["target_lock", "dodge", "death_ball", "melee", "transform"],
            "boss": ["target_lock", "death_ball", "dodge", "death_ball", "heal"],
        },
        "Golden": {
            "pve": ["target_lock", "death_ball", "supernova", "dodge", "melee"],
            "pvp": ["target_lock", "dodge", "supernova", "death_ball", "melee"],
            "boss": ["target_lock", "supernova", "dodge", "death_ball", "heal", "power_up"],
        },
        "Base": {
            "pve": ["target_lock", "melee", "ki_blast"],
            "pvp": ["target_lock", "dodge", "flee"],
            "boss": ["target_lock", "melee", "dodge", "flee"],
        },
    },
    "Bio-Android": {
        "Perfect": {
            "pve": ["absorb", "target_lock", "melee", "kamehameha", "regenerate"],
            "pvp": ["target_lock", "absorb", "kamehameha", "regenerate", "dodge"],
            "boss": ["absorb", "target_lock", "kamehameha", "regenerate", "dodge"],
        },
        "Base": {
            "pve": ["target_lock", "melee", "ki_blast"],
            "pvp": ["target_lock", "absorb", "flee"],
            "boss": ["target_lock", "melee", "dodge", "flee"],
        },
    },
    "generic": {
        "Base": {
            "pve": ["target_lock", "melee", "melee", "ki_blast"],
            "pvp": ["target_lock", "dodge", "melee", "ki_blast", "flee"],
            "boss": ["target_lock", "melee", "dodge", "ki_blast", "heal"],
        },
    },
}

# ---------------------------------------------------------------------------
# Build orders — stat allocation per tier bracket
# ---------------------------------------------------------------------------

BUILD_ORDERS: dict[str, dict[str, dict[str, list[int]]]] = {
    "Saiyan": {
        "pvp": {
            "Str": [3, 3, 3, 2, 2, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Dur": [2, 2, 2, 3, 3, 3, 2, 2, 2, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1],
            "Speed": [1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Force": [0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 3, 3],
            "Off": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Def": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1],
            "Res": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        },
        "pve": {
            "Str": [3, 3, 3, 3, 3, 3, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 1, 1],
            "Dur": [2, 2, 2, 2, 2, 2, 3, 3, 3, 3, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Speed": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Force": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 2, 2, 3, 3],
            "Off": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Def": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "Res": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        },
    },
    "Majin": {
        "pvp": {
            "Dur": [3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3],
            "Force": [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Str": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Res": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Def": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Off": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "Speed": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        },
        "pve": {
            "Dur": [3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3],
            "Force": [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Str": [2, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Res": [1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Def": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "Off": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "Speed": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        },
    },
    "Frost Lord": {
        "pvp": {
            "Speed": [3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3],
            "Str": [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Off": [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Dur": [0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Force": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "Def": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "Res": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        },
        "pve": {
            "Speed": [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Str": [3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 2, 2, 2, 2, 2, 2],
            "Off": [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Dur": [0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2],
            "Force": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "Def": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "Res": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        },
    },
    "generic": {
        "balanced": {
            "Str": [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Dur": [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            "Speed": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Force": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Off": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Def": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
            "Res": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        },
    },
}

# Tier bracket names for lookups
TIER_BRACKETS = [
    (1, 10, "early"),
    (10, 25, "mid"),
    (25, 50, "late"),
    (50, 99, "post_50"),
]


# ---------------------------------------------------------------------------
# StrategyLibrary class
# ---------------------------------------------------------------------------


class StrategyLibrary:
    """Pre-computed strategy library for common Dragon Universe scenarios.

    All methods return concrete Action lists or build dicts that the
    orchestrator can feed directly into the input controller.
    """

    # -- leveling strategies ---------------------------------------------------

    @staticmethod
    def get_leveling_strategy(
        current_tier: int, race: str, play_style: str = "efficient"
    ) -> list[Action]:
        """Return a sequence of actions for optimal leveling.

        Args:
            current_tier: Player's current tier (1–50+).
            race: Player race — influences training preferences.
            play_style: "efficient" (fastest BP), "safe" (low risk),
                or "pvp" (ready for combat).

        Returns:
            List of Action objects describing the recommended activities.
        """
        # Determine tier bracket
        bracket = "early"
        for low, high, name in TIER_BRACKETS:
            if low <= current_tier < high:
                bracket = name
                break

        path_entries = LEVELING_PATHS.get(bracket, LEVELING_PATHS["early"])
        actions: list[Action] = []

        for entry in path_entries:
            low_tier, high_tier = entry["tier_range"]
            if low_tier <= current_tier < high_tier:
                activity = entry["activity"]
                location = entry["location"]

                # Adjust based on play style
                if play_style == "safe" and activity == "leech":
                    activity = "shadow_spar"
                if play_style == "pvp" and current_tier >= 10:
                    # Add combat practice
                    actions.append(
                        Action(
                            type_="combat",
                            params={
                                "mode": "pvp_practice",
                                "duration": 300,
                            },
                        )
                    )

                actions.append(
                    Action(
                        type_="train",
                        params={
                            "method": activity,
                            "location": location,
                            "duration": 600,
                            "notes": entry.get("notes", ""),
                        },
                    )
                )

                logger.debug(
                    "Leveling strategy for tier %d (%s): %s @ %s",
                    current_tier,
                    bracket,
                    activity,
                    location,
                )
                return actions

        # Fallback — no specific bracket matched
        actions.append(
            Action(
                type_="train",
                params={"method": "train", "location": "Earth", "duration": 300},
            )
        )
        return actions

    # -- combat rotations ------------------------------------------------------

    @staticmethod
    def get_combat_rotation(
        race: str, form: str, opponent_type: str = "pve"
    ) -> list[str]:
        """Return the optimal ability sequence for a combat scenario.

        Args:
            race: Player race.
            form: Current transformation name (or "Base").
            opponent_type: "pve", "pvp", or "boss".

        Returns:
            Ordered list of ability names (e.g. ["target_lock", "melee", ...]).
        """
        race_rotations = COMBAT_ROTATIONS.get(race, COMBAT_ROTATIONS["generic"])
        form_rotations = race_rotations.get(form, race_rotations.get("Base"))
        if form_rotations is None:
            form_rotations = COMBAT_ROTATIONS["generic"]["Base"]

        rotation = form_rotations.get(opponent_type, form_rotations.get("pve", []))

        logger.debug(
            "Combat rotation for %s/%s/%s: %s",
            race,
            form,
            opponent_type,
            rotation,
        )
        return list(rotation)

    # -- build orders ----------------------------------------------------------

    @staticmethod
    def get_build_order(race: str, goal: str = "pve") -> dict[str, Any]:
        """Return the recommended stat point allocation per tier bracket.

        Args:
            race: Player race.
            goal: "pvp", "pve", or "balanced".

        Returns:
            Dict mapping stat names to lists of point allocations (one per
            tier bracket, 20 entries each covering tiers 1–50+).
        """
        race_builds = BUILD_ORDERS.get(race, BUILD_ORDERS["generic"])
        build = race_builds.get(goal, race_builds.get("pve"))
        if build is None:
            build = BUILD_ORDERS["generic"]["balanced"]

        logger.debug("Build order for %s/%s: %d stats", race, goal, len(build))
        return dict(build)

    # -- convenience helpers ---------------------------------------------------

    @staticmethod
    def get_next_tier_target(current_tier: int) -> dict[str, Any]:
        """Return info about what to focus on for reaching the next tier.

        Args:
            current_tier: Current tier.

        Returns:
            Dict with 'target_tier', 'focus_activity', 'estimated_time', and
            'notes'.
        """
        targets = {
            (1, 5): {
                "target_tier": 5,
                "focus_activity": "train / shadow_spar",
                "estimated_time": "30 min",
                "notes": "Focus on basic training. Unlock Time Chamber at tier 5.",
            },
            (5, 10): {
                "target_tier": 10,
                "focus_activity": "time_chamber + leech",
                "estimated_time": "1 hour",
                "notes": "Use every chamber cooldown. Leech from stronger players.",
            },
            (10, 20): {
                "target_tier": 20,
                "focus_activity": "leech (optimal)",
                "estimated_time": "2-3 hours",
                "notes": "Find 3-4x BP players to leech from. Chamber on cooldown.",
            },
            (20, 30): {
                "target_tier": 30,
                "focus_activity": "shadow_spar / meditation",
                "estimated_time": "3-4 hours",
                "notes": "Group training. Raise Force for god forms.",
            },
            (30, 40): {
                "target_tier": 40,
                "focus_activity": "leech + chamber",
                "estimated_time": "4-5 hours",
                "notes": "Leech from ascended players. Prepare for ascension.",
            },
            (40, 50): {
                "target_tier": 50,
                "focus_activity": "shadow_spar / god realm",
                "estimated_time": "5+ hours",
                "notes": "Final push. Group spar in God Realm.",
            },
        }
        for (low, high), info in targets.items():
            if low <= current_tier < high:
                return dict(info)

        return {
            "target_tier": current_tier + 1,
            "focus_activity": "meditation",
            "estimated_time": "variable",
            "notes": "Post-max tier — raise stats via meditation.",
        }

    @staticmethod
    def should_ascend(race: str, bp: int, tier: int) -> bool:
        """Return whether the player meets ascension requirements.

        Args:
            race: Player race.
            bp: Current battle power.
            tier: Current tier.

        Returns:
            True if the player should consider ascending.
        """
        from knowledge.game_db import GameDatabase

        if tier < 40:
            return False  # Ascension typically available at tier 40+

        try:
            race_data = GameDatabase.get_race_data(race)
        except ValueError:
            return False

        ascension_cost = race_data.get("ascension_cost")
        if ascension_cost is None:
            bp_mod = race_data.get("bp_mod", 2.0)
            ascension_cost = GameDatabase.get_ascension_cost(bp_mod)

        return bp >= ascension_cost
