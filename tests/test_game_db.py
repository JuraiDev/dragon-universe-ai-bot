"""
Tests for knowledge.game_db — GameDatabase lookups for all races, training
methods, damage formulas, and stat calculations.

All methods are pure lookups with no side effects — no mocking needed.
"""

from __future__ import annotations

import pytest

from knowledge.game_db import BASE_ASCENSION, GameDatabase, RACES, STATS, TRAINING_METHODS


# ---------------------------------------------------------------------------
# Race data queries
# ---------------------------------------------------------------------------


class TestRaceData:
    """Test race data lookups."""

    @pytest.mark.parametrize("race", list(RACES.keys()))
    def test_get_race_data_all_races(self, race: str) -> None:
        """Every race should return a valid data dict."""
        data = GameDatabase.get_race_data(race)
        assert isinstance(data, dict)
        assert "bp_mod" in data
        assert "energy_mod" in data
        assert "recovery_mod" in data
        assert "forms" in data
        assert "form_bp_multipliers" in data
        assert "special" in data
        assert isinstance(data["bp_mod"], float)
        assert data["bp_mod"] > 0

    def test_get_race_data_unknown_raises(self) -> None:
        """Unknown race should raise ValueError."""
        with pytest.raises(ValueError, match="Unknown race"):
            GameDatabase.get_race_data("NotARace")

    def test_saiyan_bp_mod(self) -> None:
        """Saiyan should have the expected BP modifier."""
        data = GameDatabase.get_race_data("Saiyan")
        assert data["bp_mod"] == 2.0
        assert data["zenkai"] == 3.0
        assert "SSJ" in data["forms"]
        assert "Ultra Instinct" in data["forms"]

    def test_majin_bp_mod(self) -> None:
        """Majin should have the expected BP modifier."""
        data = GameDatabase.get_race_data("Majin")
        assert data["bp_mod"] == 2.55
        assert "Super Majin" in data["forms"]

    def test_human_bp_mod(self) -> None:
        """Human should have the lowest BP modifier."""
        data = GameDatabase.get_race_data("Human")
        assert data["bp_mod"] == 1.5

    def test_frost_lord_ascension_cost(self) -> None:
        """Frost Lord should have a specific ascension cost."""
        data = GameDatabase.get_race_data("Frost Lord")
        assert data["ascension_cost"] == 5_600_000

    def test_all_races_have_base_form_multiplier(self) -> None:
        """Every race should have a 'Base' form multiplier of 1.0."""
        for race in RACES:
            data = GameDatabase.get_race_data(race)
            assert data["form_bp_multipliers"]["Base"] == 1.0

    def test_list_races(self) -> None:
        """list_races should return all known race names."""
        races = GameDatabase.list_races()
        assert len(races) == len(RACES)
        assert "Saiyan" in races
        assert "Human" in races
        assert "Majin" in races


# ---------------------------------------------------------------------------
# Optimal builds
# ---------------------------------------------------------------------------


class TestOptimalBuilds:
    """Test optimal build recommendations."""

    @pytest.mark.parametrize("race", list(RACES.keys()))
    def test_get_optimal_build_all_races(self, race: str) -> None:
        """Every race should return a build recommendation."""
        build = GameDatabase.get_optimal_build(race)
        assert isinstance(build, dict)
        assert "stats" in build
        assert "play_style" in build
        assert "notes" in build
        assert isinstance(build["stats"], list)

    def test_saiyan_build_priority(self) -> None:
        """Saiyan build should prioritize Str first."""
        build = GameDatabase.get_optimal_build("Saiyan")
        assert build["stats"][0] == "Str"
        assert "Melee" in build["play_style"]

    def test_majin_build_priority(self) -> None:
        """Majin build should prioritize Dur first."""
        build = GameDatabase.get_optimal_build("Majin")
        assert build["stats"][0] == "Dur"

    def test_unknown_build_returns_generic(self) -> None:
        """Unknown race should return a generic build."""
        build = GameDatabase.get_optimal_build("UnknownRace")
        assert build["play_style"] == "Balanced"


# ---------------------------------------------------------------------------
# Transformation priority
# ---------------------------------------------------------------------------


class TestTransformationPriority:
    """Test transformation priority lookups."""

    def test_saiyan_transformations(self) -> None:
        """Saiyan should return transformations in base -> powerful order."""
        forms = GameDatabase.get_transformation_priority("Saiyan", bp=1_000_000)
        assert forms[0] == "Base"
        assert "SSJ" in forms
        assert "SSJB" in forms

    def test_all_races_return_base_first(self) -> None:
        """Every race should return Base as the first transformation."""
        for race in RACES:
            forms = GameDatabase.get_transformation_priority(race, bp=100_000)
            assert forms[0] == "Base"

    def test_get_form_bp_multiplier(self) -> None:
        """SSJ multiplier for Saiyan should be 50x."""
        mult = GameDatabase.get_form_bp_multiplier("Saiyan", "SSJ")
        assert mult == 50.0

    def test_unknown_form_returns_one(self) -> None:
        """Unknown form should return 1.0 multiplier."""
        mult = GameDatabase.get_form_bp_multiplier("Saiyan", "NotAForm")
        assert mult == 1.0


# ---------------------------------------------------------------------------
# Training methods
# ---------------------------------------------------------------------------


class TestTrainingMethods:
    """Test training method lookups and efficiency calculations."""

    def test_list_training_methods(self) -> None:
        """list_training_methods should return all methods."""
        methods = GameDatabase.list_training_methods()
        assert "leech" in methods
        assert "time_chamber" in methods
        assert "shadow_spar" in methods
        assert "meditation" in methods
        assert "train" in methods

    def test_leech_is_highest_efficiency(self) -> None:
        """Leech should have the highest base efficiency."""
        methods = GameDatabase.list_training_methods()
        assert methods["leech"]["efficiency"] == 5.0

    def test_train_is_lowest_efficiency(self) -> None:
        """Basic train should have the lowest base efficiency."""
        methods = GameDatabase.list_training_methods()
        assert methods["train"]["efficiency"] == 1.0

    def test_training_efficiency_leech_optimal_ratio(self) -> None:
        """Leech at 3x ratio should be near peak efficiency."""
        eff = GameDatabase.get_training_efficiency("leech", player_bp=1000, target_bp=3000)
        assert eff > 0  # Should return a positive value

    def test_training_efficiency_leech_bad_ratio(self) -> None:
        """Leech outside 2-5x ratio should have reduced efficiency."""
        eff_good = GameDatabase.get_training_efficiency("leech", player_bp=1000, target_bp=3000)
        eff_bad = GameDatabase.get_training_efficiency("leech", player_bp=1000, target_bp=50_000)
        assert eff_bad < eff_good

    def test_training_efficiency_leech_zero_target(self) -> None:
        """Leech with zero target BP should return 0."""
        eff = GameDatabase.get_training_efficiency("leech", player_bp=1000, target_bp=0)
        assert eff == 0.0

    def test_training_efficiency_unknown_method(self) -> None:
        """Unknown training method should return 0.0."""
        eff = GameDatabase.get_training_efficiency("not_a_method", player_bp=1000, target_bp=1000)
        assert eff == 0.0

    def test_training_efficiency_time_chamber_is_fixed(self) -> None:
        """Time chamber should return fixed base efficiency."""
        eff = GameDatabase.get_training_efficiency("time_chamber", player_bp=1000, target_bp=0)
        assert eff == 4.0

    def test_training_efficiency_train_is_fixed(self) -> None:
        """Basic train should return fixed base efficiency."""
        eff = GameDatabase.get_training_efficiency("train", player_bp=1000, target_bp=0)
        assert eff == 1.0


# ---------------------------------------------------------------------------
# Optimal training method selection
# ---------------------------------------------------------------------------


class TestOptimalTrainingMethod:
    """Test get_optimal_training_method priority logic."""

    def test_prefers_leech_when_available(self) -> None:
        """Should prefer leech when available and tier >= 3."""
        method = GameDatabase.get_optimal_training_method(
            bp=100_000, tier=10, available_methods=["leech", "shadow_spar", "train"]
        )
        assert method == "leech"

    def test_leech_too_low_tier_fallback(self) -> None:
        """Should skip leech if tier < 3."""
        method = GameDatabase.get_optimal_training_method(
            bp=10_000, tier=1, available_methods=["leech", "shadow_spar", "train"]
        )
        assert method == "shadow_spar"  # tier < 3 for leech, shadow_spar is fine

    def test_prefers_time_chamber(self) -> None:
        """Should prefer time_chamber when available and tier >= 5."""
        method = GameDatabase.get_optimal_training_method(
            bp=500_000, tier=10, available_methods=["time_chamber", "shadow_spar", "train"]
        )
        assert method == "time_chamber"

    def test_time_chamber_too_low_tier(self) -> None:
        """Should skip time_chamber if tier < 5."""
        method = GameDatabase.get_optimal_training_method(
            bp=50_000, tier=3, available_methods=["time_chamber", "shadow_spar", "train"]
        )
        assert method != "time_chamber"

    def test_fallback_to_train(self) -> None:
        """Should fall back to basic train when nothing else is available."""
        method = GameDatabase.get_optimal_training_method(
            bp=10_000, tier=1, available_methods=["train"]
        )
        assert method == "train"

    def test_meditation_tier_gated(self) -> None:
        """Meditation should require tier >= 8."""
        method = GameDatabase.get_optimal_training_method(
            bp=100_000, tier=5, available_methods=["meditation", "train"]
        )
        assert method == "train"  # meditation skipped, tier < 8

        method_high = GameDatabase.get_optimal_training_method(
            bp=100_000, tier=10, available_methods=["meditation", "train"]
        )
        assert method_high == "meditation"


# ---------------------------------------------------------------------------
# Damage formulas
# ---------------------------------------------------------------------------


class TestDamageFormula:
    """Test the damage calculation formula."""

    def test_basic_melee_damage(self) -> None:
        """Basic melee damage should be positive."""
        dmg = GameDatabase.get_damage_formula(
            strength=12, force=6, tier=5,
            target_def=6, target_res=6,
            attack_type="melee",
        )
        assert dmg > 0

    def test_energy_attack(self) -> None:
        """Energy attack should use Force vs Resistance."""
        dmg = GameDatabase.get_damage_formula(
            strength=6, force=15, tier=5,
            target_def=6, target_res=6,
            attack_type="energy",
        )
        assert dmg > 0

    def test_defense_reduces_damage(self) -> None:
        """Higher target defense should reduce damage."""
        dmg_low_def = GameDatabase.get_damage_formula(
            strength=15, force=6, tier=5,
            target_def=6, target_res=6,
            attack_type="melee",
        )
        dmg_high_def = GameDatabase.get_damage_formula(
            strength=15, force=6, tier=5,
            target_def=15, target_res=6,
            attack_type="melee",
        )
        assert dmg_high_def < dmg_low_def

    def test_minimum_damage_one(self) -> None:
        """Damage should be at least 1.0 even with weak attacker."""
        dmg = GameDatabase.get_damage_formula(
            strength=6, force=6, tier=1,
            target_def=100, target_res=100,
            attack_type="melee",
        )
        assert dmg >= 1.0

    def test_unknown_attack_type(self) -> None:
        """Unknown attack type should use max of str/force."""
        dmg = GameDatabase.get_damage_formula(
            strength=15, force=6, tier=5,
            target_def=6, target_res=6,
            attack_type="unknown",
        )
        assert dmg > 0

    def test_tier_scales_damage(self) -> None:
        """Higher tier should increase damage."""
        dmg_tier1 = GameDatabase.get_damage_formula(
            strength=20, force=10, tier=1,
            target_def=6, target_res=6,
            attack_type="melee",
        )
        dmg_tier50 = GameDatabase.get_damage_formula(
            strength=20, force=10, tier=50,
            target_def=6, target_res=6,
            attack_type="melee",
        )
        assert dmg_tier50 > dmg_tier1


# ---------------------------------------------------------------------------
# Stat system
# ---------------------------------------------------------------------------


class TestStatSystem:
    """Test stat modifier calculations."""

    def test_stat_modifier_base(self) -> None:
        """Stat of 6 should give modifier 0."""
        assert GameDatabase.get_stat_modifier(6) == 0

    def test_stat_modifier_9(self) -> None:
        """Stat of 9 should give modifier 1."""
        assert GameDatabase.get_stat_modifier(9) == 1

    def test_stat_modifier_12(self) -> None:
        """Stat of 12 should give modifier 2."""
        assert GameDatabase.get_stat_modifier(12) == 2

    def test_stat_modifier_below_base(self) -> None:
        """Stat below 6 should give modifier 0 (not negative)."""
        assert GameDatabase.get_stat_modifier(3) == 0

    def test_base_ascension_constant(self) -> None:
        """Base ascension should be 800,000."""
        assert BASE_ASCENSION == 800_000

    def test_ascension_cost_formula(self) -> None:
        """Ascension cost should be base * bp_mod."""
        cost = GameDatabase.get_ascension_cost(bp_mod=2.0)
        assert cost == 1_600_000

    def test_saiyan_ascension_cost(self) -> None:
        """Saiyan ascension cost should be 1.6M (800k * 2.0)."""
        data = GameDatabase.get_race_data("Saiyan")
        bp_mod = data["bp_mod"]
        cost = GameDatabase.get_ascension_cost(bp_mod)
        assert cost == 800_000 * bp_mod
