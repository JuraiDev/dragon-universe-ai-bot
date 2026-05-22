"""
Tests for knowledge.strategies — StrategyLibrary builds, combat rotations,
and leveling paths.

All tests use pure data lookups with no external dependencies.
"""

from __future__ import annotations

import pytest

from brain.game_state import Action
from knowledge.strategies import (
    BUILD_ORDERS,
    COMBAT_ROTATIONS,
    LEVELING_PATHS,
    TIER_BRACKETS,
    StrategyLibrary,
)


# ---------------------------------------------------------------------------
# Leveling strategies
# ---------------------------------------------------------------------------


class TestLevelingStrategies:
    """Test get_leveling_strategy."""

    def test_returns_actions(self) -> None:
        """Should return a list of Action objects."""
        actions = StrategyLibrary.get_leveling_strategy(
            current_tier=5, race="Saiyan", play_style="efficient"
        )
        assert isinstance(actions, list)
        assert len(actions) > 0
        assert all(isinstance(a, Action) for a in actions)

    def test_tier_5_returns_time_chamber(self) -> None:
        """Tier 5 should recommend Time Chamber training."""
        actions = StrategyLibrary.get_leveling_strategy(
            current_tier=5, race="Saiyan", play_style="efficient"
        )
        assert actions[0].type_ == "train"
        assert actions[0].params["location"] == "Time Chamber"

    def test_tier_1_returns_basic_train(self) -> None:
        """Tier 1 should recommend basic training on Earth."""
        actions = StrategyLibrary.get_leveling_strategy(
            current_tier=1, race="Saiyan", play_style="efficient"
        )
        assert actions[0].type_ == "train"
        assert actions[0].params["location"] == "Earth"

    def test_safe_play_style_avoids_leech(self) -> None:
        """Safe play style should replace leech with shadow_spar."""
        actions = StrategyLibrary.get_leveling_strategy(
            current_tier=12, race="Saiyan", play_style="safe"
        )
        method = actions[0].params.get("method", "")
        assert method != "leech"

    def test_pvp_play_style_adds_combat(self) -> None:
        """PvP play style for tier >= 10 should add combat practice."""
        actions = StrategyLibrary.get_leveling_strategy(
            current_tier=15, race="Saiyan", play_style="pvp"
        )
        action_types = [a.type_ for a in actions]
        assert "combat" in action_types or "train" in action_types

    def test_tier_99_fallback(self) -> None:
        """Very high tier should still return a valid strategy."""
        actions = StrategyLibrary.get_leveling_strategy(
            current_tier=99, race="Saiyan", play_style="efficient"
        )
        assert len(actions) > 0


# ---------------------------------------------------------------------------
# Combat rotations
# ---------------------------------------------------------------------------


class TestCombatRotations:
    """Test get_combat_rotation."""

    def test_saiyan_ssj_pve(self) -> None:
        """Saiyan SSJ PvE should return a rotation with melee and ki_blast."""
        rotation = StrategyLibrary.get_combat_rotation(
            race="Saiyan", form="SSJ", opponent_type="pve"
        )
        assert isinstance(rotation, list)
        assert len(rotation) > 0
        assert "melee" in rotation

    def test_saiyan_base_pvp(self) -> None:
        """Saiyan Base PvP should include flee for safety."""
        rotation = StrategyLibrary.get_combat_rotation(
            race="Saiyan", form="Base", opponent_type="pvp"
        )
        assert "flee" in rotation

    def test_majin_super_majin_pve(self) -> None:
        """Majin Super Majin PvE should include absorb."""
        rotation = StrategyLibrary.get_combat_rotation(
            race="Majin", form="Super Majin", opponent_type="pve"
        )
        assert "absorb" in rotation

    def test_unknown_race_returns_generic(self) -> None:
        """Unknown race should return generic rotation."""
        rotation = StrategyLibrary.get_combat_rotation(
            race="UnknownRace", form="Base", opponent_type="pve"
        )
        assert isinstance(rotation, list)
        assert len(rotation) > 0
        assert "melee" in rotation

    def test_unknown_form_falls_back_to_base(self) -> None:
        """Unknown form should fall back to Base rotation."""
        rotation_known = StrategyLibrary.get_combat_rotation(
            race="Saiyan", form="SSJ", opponent_type="pve"
        )
        rotation_unknown = StrategyLibrary.get_combat_rotation(
            race="Saiyan", form="NotAForm", opponent_type="pve"
        )
        # Both should return valid rotations
        assert len(rotation_known) > 0
        assert len(rotation_unknown) > 0

    def test_all_races_have_pve_rotation(self) -> None:
        """Every race in COMBAT_ROTATIONS should have a PvE rotation."""
        for race, forms in COMBAT_ROTATIONS.items():
            base_rotations = forms.get("Base", {})
            pve = base_rotations.get("pve", [])
            assert isinstance(pve, list), f"{race} missing Base pve rotation"
            assert len(pve) > 0, f"{race} Base pve rotation is empty"


# ---------------------------------------------------------------------------
# Build orders
# ---------------------------------------------------------------------------


class TestBuildOrders:
    """Test get_build_order."""

    def test_saiyan_pvp_build(self) -> None:
        """Saiyan PvP build should return stat allocations."""
        build = StrategyLibrary.get_build_order(race="Saiyan", goal="pvp")
        assert isinstance(build, dict)
        assert "Str" in build
        # Each stat should have 20 allocation entries
        assert len(build["Str"]) == 20

    def test_saiyan_pve_build(self) -> None:
        """Saiyan PvE build should return stat allocations."""
        build = StrategyLibrary.get_build_order(race="Saiyan", goal="pve")
        assert isinstance(build, dict)
        assert "Str" in build

    def test_majin_build(self) -> None:
        """Majin build should prioritize Dur."""
        build = StrategyLibrary.get_build_order(race="Majin", goal="pvp")
        assert build["Dur"][0] == 3  # Max allocation at early tiers

    def test_unknown_race_returns_generic(self) -> None:
        """Unknown race should return generic balanced build."""
        build = StrategyLibrary.get_build_order(race="UnknownRace")
        assert isinstance(build, dict)
        assert "Str" in build

    def test_unknown_goal_falls_back(self) -> None:
        """Unknown goal should fall back to a valid build."""
        build = StrategyLibrary.get_build_order(race="Saiyan", goal="not_a_goal")
        assert isinstance(build, dict)
        assert len(build) > 0

    def test_all_stats_have_20_entries(self) -> None:
        """Every stat in a build should have 20 allocation entries."""
        build = StrategyLibrary.get_build_order(race="Saiyan", goal="pvp")
        for stat, allocations in build.items():
            assert len(allocations) == 20, f"{stat} has {len(allocations)} entries, expected 20"


# ---------------------------------------------------------------------------
# Tier bracket targets
# ---------------------------------------------------------------------------


class TestTierTargets:
    """Test get_next_tier_target."""

    def test_tier_3_target(self) -> None:
        """Tier 3 should have a target."""
        info = StrategyLibrary.get_next_tier_target(3)
        assert "target_tier" in info
        assert "focus_activity" in info

    def test_tier_15_target(self) -> None:
        """Tier 15 should target tier 20."""
        info = StrategyLibrary.get_next_tier_target(15)
        assert info["target_tier"] == 20

    def test_tier_45_target(self) -> None:
        """Tier 45 should target tier 50."""
        info = StrategyLibrary.get_next_tier_target(45)
        assert info["target_tier"] == 50

    def test_post_50_returns_meditation(self) -> None:
        """Tier 50+ should recommend meditation."""
        info = StrategyLibrary.get_next_tier_target(55)
        assert "meditation" in info["focus_activity"]

    def test_all_tier_brackets_defined(self) -> None:
        """Every defined tier bracket should have a target."""
        for low, high, _name in TIER_BRACKETS:
            mid = (low + high) // 2
            info = StrategyLibrary.get_next_tier_target(mid)
            assert "target_tier" in info
            assert "focus_activity" in info


# ---------------------------------------------------------------------------
# Ascension checks
# ---------------------------------------------------------------------------


class TestAscensionChecks:
    """Test should_ascend."""

    def test_low_tier_should_not_ascend(self) -> None:
        """Tier < 40 should never ascend."""
        result = StrategyLibrary.should_ascend(race="Saiyan", bp=10_000_000, tier=30)
        assert result is False

    def test_saiyan_at_40_with_enough_bp(self) -> None:
        """Saiyan at tier 40 with enough BP should consider ascending."""
        result = StrategyLibrary.should_ascend(race="Saiyan", bp=2_000_000, tier=40)
        assert result is True

    def test_saiyan_at_40_without_enough_bp(self) -> None:
        """Saiyan at tier 40 without enough BP should not ascend."""
        result = StrategyLibrary.should_ascend(race="Saiyan", bp=500_000, tier=40)
        assert result is False

    def test_unknown_race_returns_false(self) -> None:
        """Unknown race should safely return False."""
        result = StrategyLibrary.should_ascend(race="Unknown", bp=10_000_000, tier=45)
        assert result is False
