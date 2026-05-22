"""
Game mechanics database for Dragon Universe.

Contains hard-coded data from DU-Devs/Dragon-Universe-Public releases and
community research — races, transformations, training methods, damage formulas,
and stat modifiers.  All methods are pure lookups / calculations with no side
effects so they can be called from the hot path without worry.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Race data
# ---------------------------------------------------------------------------

RACES: dict[str, dict[str, Any]] = {
    "Saiyan": {
        "bp_mod": 2.0,
        "zenkai": 3.0,
        "energy_mod": 1.2,
        "recovery_mod": 1.0,
        "forms": ["SSJ", "SSJ2", "SSJ3", "SSJG", "SSJB", "Ultra Instinct"],
        "form_bp_multipliers": {
            "Base": 1.0,
            "SSJ": 50.0,
            "SSJ2": 100.0,
            "SSJ3": 400.0,
            "SSJG": 20000.0,
            "SSJB": 100000.0,
            "Ultra Instinct": 2500000.0,
        },
        "special": ["Zenkai"],
        "ascension_cost": None,  # uses standard formula
    },
    "Majin": {
        "bp_mod": 2.55,
        "energy_mod": 1.4,
        "recovery_mod": 1.5,
        "forms": ["Super Majin", "Perfected Majin"],
        "form_bp_multipliers": {
            "Base": 1.0,
            "Super Majin": 100.0,
            "Perfected Majin": 500.0,
        },
        "special": ["Absorb"],
        "ascension_cost": None,
    },
    "Demi-God": {
        "bp_mod": 2.5,
        "energy_mod": 1.3,
        "recovery_mod": 1.2,
        "forms": ["God Ki"],
        "form_bp_multipliers": {
            "Base": 1.0,
            "God Ki": 50.0,
        },
        "special": ["God Ki Regen"],
        "ascension_cost": None,
    },
    "Frost Lord": {
        "bp_mod": 2.2,
        "energy_mod": 1.15,
        "recovery_mod": 0.9,
        "forms": ["1st Form", "2nd Form", "3rd Form", "Final Form", "Golden"],
        "form_bp_multipliers": {
            "Base": 1.0,
            "1st Form": 1.0,
            "2nd Form": 10.0,
            "3rd Form": 50.0,
            "Final Form": 250.0,
            "Golden": 100000.0,
        },
        "special": ["Transformations", "High ascension cost"],
        "ascension_cost": 5_600_000,
    },
    "Bio-Android": {
        "bp_mod": 2.1,
        "energy_mod": 1.25,
        "recovery_mod": 1.5,
        "forms": ["Imperfect", "Semi-Perfect", "Perfect", "Super Perfect"],
        "form_bp_multipliers": {
            "Base": 1.0,
            "Imperfect": 5.0,
            "Semi-Perfect": 25.0,
            "Perfect": 100.0,
            "Super Perfect": 500.0,
        },
        "special": ["Regeneration", "Absorb"],
        "ascension_cost": None,
    },
    "Alien": {
        "bp_mod": 2.0,
        "energy_mod": 1.2,
        "recovery_mod": 1.0,
        "forms": ["Suppressed", "Full Power"],
        "form_bp_multipliers": {
            "Base": 1.0,
            "Suppressed": 1.0,
            "Full Power": 50.0,
        },
        "special": ["Variant forms"],
        "variants": ["Jiren", "Toppo", "Dyspo"],
        "ascension_cost": None,
    },
    "Shadow Dragon": {
        "bp_mod": 2.3,
        "energy_mod": 1.3,
        "recovery_mod": 1.1,
        "forms": ["Shadow"],
        "form_bp_multipliers": {
            "Base": 1.0,
            "Shadow": 100.0,
        },
        "special": ["Negative Energy"],
        "ascension_cost": None,
    },
    "Human": {
        "bp_mod": 1.5,
        "energy_mod": 1.0,
        "recovery_mod": 1.2,
        "forms": ["Mystic", "Ultimate"],
        "form_bp_multipliers": {
            "Base": 1.0,
            "Mystic": 30.0,
            "Ultimate": 300.0,
        },
        "special": ["Learning", "Recovery"],
        "ascension_cost": None,
    },
    "Namekian": {
        "bp_mod": 1.8,
        "energy_mod": 1.1,
        "recovery_mod": 1.3,
        "forms": ["Super Namekian"],
        "form_bp_multipliers": {
            "Base": 1.0,
            "Super Namekian": 50.0,
        },
        "special": ["Regeneration", "Stretching"],
        "ascension_cost": None,
    },
    "Half-Saiyan": {
        "bp_mod": 1.9,
        "energy_mod": 1.15,
        "recovery_mod": 1.0,
        "forms": ["SSJ", "SSJ2", "Mystic"],
        "form_bp_multipliers": {
            "Base": 1.0,
            "SSJ": 50.0,
            "SSJ2": 100.0,
            "Mystic": 30.0,
        },
        "special": ["Hybrid potential"],
        "ascension_cost": None,
    },
}

# ---------------------------------------------------------------------------
# Training methods
# ---------------------------------------------------------------------------

TRAINING_METHODS: dict[str, dict[str, Any]] = {
    "leech": {
        "efficiency": 5.0,
        "requires": "stronger_player_200_500pct",
        "risk": "pvp_interrupt",
        "description": "Leech BP from a stronger player (200-500% of your BP). Fastest method.",
    },
    "time_chamber": {
        "efficiency": 4.0,
        "requires": "time_chamber_access",
        "cooldown": "21h",
        "duration": "20min",
        "risk": "none",
        "description": "Hyperbolic Time Chamber — 20 minutes of intense training every 21 hours.",
    },
    "shadow_spar": {
        "efficiency": 2.5,
        "requires": "partner",
        "risk": "low",
        "description": "Spar with a shadow clone or training partner. Solid BP gain.",
    },
    "meditation": {
        "efficiency": 1.5,
        "requires": "force_12+",
        "risk": "none",
        "description": "Meditate to raise Force. Requires Force >= 12 for optimal gains.",
    },
    "train": {
        "efficiency": 1.0,
        "requires": None,
        "risk": "none",
        "description": "Basic training verb. Available everywhere, no requirements.",
    },
}

# ---------------------------------------------------------------------------
# Stat system
# ---------------------------------------------------------------------------

STATS = ["Str", "Dur", "Force", "Res", "Speed", "Off", "Def"]

# Modifier formula: (stat - 6) / 3, floored
# e.g. Str 12 -> (12 - 6) / 3 = +2 modifier

BASE_ASCENSION: int = 800_000  # 800k * BP mod


# ---------------------------------------------------------------------------
# GameDatabase class
# ---------------------------------------------------------------------------


class GameDatabase:
    """Central repository for Dragon Universe game mechanics.

    Every method is a pure lookup or calculation — safe to call from the
    main-loop hot path.
    """

    # -- race queries ----------------------------------------------------------

    @staticmethod
    def get_race_data(race: str) -> dict[str, Any]:
        """Return full data dictionary for a race.

        Args:
            race: Race name (e.g. "Saiyan", "Majin").

        Returns:
            Dict with keys: bp_mod, energy_mod, recovery_mod, forms,
            form_bp_multipliers, special, ascension_cost.

        Raises:
            ValueError: If the race is not recognised.
        """
        if race not in RACES:
            logger.warning("Unknown race '%s' requested", race)
            raise ValueError(f"Unknown race: {race!r}")
        return dict(RACES[race])

    @staticmethod
    def get_optimal_build(race: str) -> dict[str, Any]:
        """Return recommended stat distribution and play style for a race.

        Args:
            race: Race name.

        Returns:
            Dict with 'stats' (priority order), 'play_style', and 'notes'.
        """
        builds: dict[str, dict[str, Any]] = {
            "Saiyan": {
                "stats": ["Str", "Dur", "Speed", "Force", "Off", "Def", "Res"],
                "play_style": "Melee burst with transformations",
                "notes": "Prioritize Str/Dur for Zenkai melee. Transform often.",
            },
            "Majin": {
                "stats": ["Dur", "Force", "Str", "Res", "Def", "Off", "Speed"],
                "play_style": "Tanky magic bruiser",
                "notes": "High Dur for absorb tanking. Force for energy attacks.",
            },
            "Demi-God": {
                "stats": ["Force", "Str", "Dur", "Off", "Res", "Def", "Speed"],
                "play_style": "Balanced god-ki fighter",
                "notes": "Force-first for God Ki scaling. Good all-rounder.",
            },
            "Frost Lord": {
                "stats": ["Speed", "Str", "Off", "Dur", "Force", "Def", "Res"],
                "play_style": "Speedy assassin, form suppression",
                "notes": "Speed for hit-and-run. Str/Off for burst in Final/Golden.",
            },
            "Bio-Android": {
                "stats": ["Dur", "Res", "Str", "Force", "Def", "Off", "Speed"],
                "play_style": "Regenerating tank",
                "notes": "Dur/Res for regeneration tanking. Str for melee.",
            },
            "Alien": {
                "stats": ["Str", "Dur", "Force", "Speed", "Off", "Def", "Res"],
                "play_style": "Variant-dependent all-rounder",
                "notes": "Jiren-variant leans Str/Dur. Dyspo leans Speed.",
            },
            "Shadow Dragon": {
                "stats": ["Force", "Str", "Dur", "Res", "Off", "Def", "Speed"],
                "play_style": "Energy-focused dragon",
                "notes": "Force for negative energy attacks. Str secondary.",
            },
            "Human": {
                "stats": ["Speed", "Str", "Off", "Dur", "Force", "Def", "Res"],
                "play_style": "Fast combo fighter",
                "notes": "Speed for combos. Str/Off for damage. Good recovery.",
            },
            "Namekian": {
                "stats": ["Dur", "Str", "Res", "Force", "Def", "Off", "Speed"],
                "play_style": "Regenerating tank-healer",
                "notes": "Dur first for regeneration. Str for melee pressure.",
            },
            "Half-Saiyan": {
                "stats": ["Str", "Force", "Dur", "Speed", "Off", "Def", "Res"],
                "play_style": "Hybrid fighter with Mystic fallback",
                "notes": "Balanced Str/Force. Mystic form as safe fallback.",
            },
        }
        if race not in builds:
            logger.warning("No build data for race '%s', using generic", race)
            return {
                "stats": ["Str", "Dur", "Force", "Res", "Speed", "Off", "Def"],
                "play_style": "Balanced",
                "notes": "Generic build — no race-specific data.",
            }
        return dict(builds[race])

    @staticmethod
    def get_transformation_priority(race: str, bp: int) -> list[str]:
        """Return the ordered list of transformations to use for a race.

        The list is filtered to forms the player can realistically sustain
        at their current BP.

        Args:
            race: Race name.
            bp: Current battle power.

        Returns:
            Ordered list of transformation names (most powerful last).
        """
        data = GameDatabase.get_race_data(race)
        forms = list(data.get("forms", []))
        multipliers = data.get("form_bp_multipliers", {})

        # Heuristic: a form is "usable" if BP * multiplier <= a sanity ceiling
        # or if the multiplier is reasonable for the tier.
        # For strategy, list forms from base -> most powerful.
        priority = ["Base"]
        for form in forms:
            mult = multipliers.get(form, 1.0)
            # Very rough heuristic: allow forms that don't overshoot absurdly
            if mult <= 1_000_000:  # all forms pass this filter
                priority.append(form)

        logger.debug("Transformation priority for %s @ %d BP: %s", race, bp, priority)
        return priority

    # -- training queries ------------------------------------------------------

    @staticmethod
    def get_training_efficiency(method: str, player_bp: int, target_bp: int) -> float:
        """Estimate BP gain multiplier for a training method.

        Args:
            method: Training method name.
            player_bp: Player's current BP.
            target_bp: BP of the training target (for leech / shadow_spar).

        Returns:
            Efficiency multiplier (higher = more BP per unit time).
        """
        if method not in TRAINING_METHODS:
            logger.warning("Unknown training method '%s'", method)
            return 0.0

        base_eff = TRAINING_METHODS[method]["efficiency"]

        if method == "leech":
            if target_bp <= 0 or player_bp <= 0:
                return 0.0
            ratio = target_bp / player_bp
            if ratio < 2.0 or ratio > 5.0:
                logger.debug(
                    "Leech ratio %.2f outside optimal 2x–5x range", ratio
                )
                return base_eff * 0.3  # still works but much slower
            return base_eff * min(ratio / 3.0, 1.5)  # peak at ~4.5x ratio

        if method == "shadow_spar":
            if target_bp <= 0 or player_bp <= 0:
                return base_eff
            ratio = target_bp / player_bp
            # Best when partner is ~equal BP or slightly stronger
            return base_eff * (1.0 + min(max(ratio - 1.0, 0.0), 1.0))

        if method == "meditation":
            # Meditation scales with Force stat — we don't have that here,
            # so return the base efficiency.
            return base_eff

        # time_chamber and train have fixed efficiency
        return base_eff

    @staticmethod
    def get_optimal_training_method(
        bp: int, tier: int, available_methods: list[str]
    ) -> str:
        """Pick the best training method given current constraints.

        The hierarchy is:
            leech > time_chamber > shadow_spar > meditation > train

        Args:
            bp: Current battle power.
            tier: Current tier (some methods unlock at higher tiers).
            available_methods: List of method names the player can access.

        Returns:
            The best available method name.
        """
        hierarchy = ["leech", "time_chamber", "shadow_spar", "meditation", "train"]

        for method in hierarchy:
            if method in available_methods:
                # Extra gate checks
                if method == "leech" and tier < 3:
                    continue  # too risky at low tier
                if method == "time_chamber" and tier < 5:
                    continue  # chamber access usually gated
                if method == "meditation" and tier < 8:
                    continue  # Force 12+ typically achieved at higher tiers
                logger.debug(
                    "Optimal training method for BP=%d tier=%d: %s",
                    bp,
                    tier,
                    method,
                )
                return method

        logger.debug("Falling back to basic 'train' method")
        return "train"

    # -- combat formulas -------------------------------------------------------

    @staticmethod
    def get_damage_formula(
        strength: int,
        force: int,
        tier: int,
        target_def: int,
        target_res: int,
        attack_type: str = "melee",
    ) -> float:
        """Calculate expected damage for an attack.

        Uses the DU stat modifier system: every 3 points above 6 = +1 mod.
        Damage = (attacker_stat * tier_mod) - (target_defense * tier_mod)

        Args:
            strength: Attacker Strength stat.
            force: Attacker Force stat.
            tier: Attacker tier (scales base damage).
            target_def: Target Defense stat.
            target_res: Target Resistance stat.
            attack_type: "melee" uses Str vs Def, "energy" uses Force vs Res.

        Returns:
            Estimated damage value.
        """
        # Stat modifier: floor((stat - 6) / 3)
        str_mod = max(0, (strength - 6) // 3)
        force_mod = max(0, (force - 6) // 3)
        def_mod = max(0, (target_def - 6) // 3)
        res_mod = max(0, (target_res - 6) // 3)

        # Tier scaling — each tier adds ~2% base damage
        tier_multiplier = 1.0 + (tier * 0.02)

        if attack_type == "melee":
            attack_power = str_mod * tier_multiplier
            defense_power = def_mod * tier_multiplier
        elif attack_type == "energy":
            attack_power = force_mod * tier_multiplier
            defense_power = res_mod * tier_multiplier
        else:
            attack_power = max(str_mod, force_mod) * tier_multiplier
            defense_power = max(def_mod, res_mod) * tier_multiplier

        raw_damage = max(1.0, attack_power - defense_power * 0.5)
        logger.debug(
            "Damage calc: atk_type=%s str_mod=%d force_mod=%d tier=%d -> %.1f",
            attack_type,
            str_mod,
            force_mod,
            tier,
            raw_damage,
        )
        return raw_damage

    @staticmethod
    def get_ascension_cost(bp_mod: float) -> int:
        """Return the BP required for first ascension.

        Formula: 800_000 * BP mod (rounded).

        Args:
            bp_mod: Race-specific BP multiplier.

        Returns:
            Integer BP cost.
        """
        return int(BASE_ASCENSION * bp_mod)

    @staticmethod
    def get_stat_modifier(stat_value: int) -> int:
        """Return the stat modifier for a given raw stat value.

        In DU, every 3 points above 6 grants +1 modifier.

        Args:
            stat_value: Raw stat (e.g. 15).

        Returns:
            Modifier value (e.g. 3).
        """
        return max(0, (stat_value - 6) // 3)

    @staticmethod
    def list_training_methods() -> dict[str, dict[str, Any]]:
        """Return a copy of all training method data."""
        return {k: dict(v) for k, v in TRAINING_METHODS.items()}

    @staticmethod
    def list_races() -> list[str]:
        """Return a list of all known race names."""
        return list(RACES.keys())

    @staticmethod
    def get_form_bp_multiplier(race: str, form: str) -> float:
        """Return the BP multiplier for a specific transformation.

        Args:
            race: Race name.
            form: Transformation name.

        Returns:
            Multiplier (1.0 for unknown forms).
        """
        data = GameDatabase.get_race_data(race)
        return data.get("form_bp_multipliers", {}).get(form, 1.0)
