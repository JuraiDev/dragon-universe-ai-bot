"""
Tests for brain.game_state — GameState dataclass, Entity, CombatDecision,
Action, and update helpers.

All tests use pure Python objects (no CV, no LLM, no game window).
"""

from __future__ import annotations

import time

import numpy as np
import pytest

from brain.game_state import Action, CombatDecision, Entity, GameState


# ---------------------------------------------------------------------------
# Entity
# ---------------------------------------------------------------------------


class TestEntity:
    """Test the Entity dataclass."""

    def test_entity_creation(self) -> None:
        """Entity should be constructible with all fields."""
        e = Entity(name="Goku", type_="player", distance=10.5, health_pct=0.85, x=100, y=200)
        assert e.name == "Goku"
        assert e.type_ == "player"
        assert e.distance == 10.5
        assert e.health_pct == 0.85
        assert e.x == 100
        assert e.y == 200

    def test_entity_defaults(self) -> None:
        """Entity should have sensible defaults."""
        e = Entity(name="NPC", type_="npc", distance=5.0)
        assert e.health_pct is None
        assert e.x == 0
        assert e.y == 0

    def test_invalid_entity_type_raises(self) -> None:
        """Invalid entity type should raise ValueError."""
        with pytest.raises(ValueError, match="Invalid entity type"):
            Entity(name="Bad", type_="invalid", distance=1.0)

    def test_entity_types(self) -> None:
        """Valid entity types should be accepted."""
        for t in ("player", "npc", "enemy"):
            e = Entity(name="Test", type_=t, distance=1.0)
            assert e.type_ == t


# ---------------------------------------------------------------------------
# CombatDecision
# ---------------------------------------------------------------------------


class TestCombatDecision:
    """Test the CombatDecision dataclass."""

    def test_default_values(self) -> None:
        """CombatDecision should have correct defaults."""
        d = CombatDecision()
        assert d.action == "idle"
        assert d.target == ""
        assert d.abilities == []
        assert d.priority == 1

    def test_custom_values(self) -> None:
        """CombatDecision should accept custom values."""
        d = CombatDecision(
            action="attack",
            target="Enemy1",
            abilities=["melee", "ki_blast"],
            priority=8,
        )
        assert d.action == "attack"
        assert d.target == "Enemy1"
        assert d.abilities == ["melee", "ki_blast"]
        assert d.priority == 8


# ---------------------------------------------------------------------------
# Action
# ---------------------------------------------------------------------------


class TestAction:
    """Test the Action dataclass."""

    def test_valid_action_types(self) -> None:
        """All valid action types should be accepted."""
        valid_types = {
            "move", "combat", "train", "interact",
            "transform", "flee", "menu", "idle", "chat", "command",
        }
        for atype in valid_types:
            a = Action(type_=atype, params={"key": "value"})
            assert a.type_ == atype

    def test_invalid_action_type_raises(self) -> None:
        """Invalid action type should raise ValueError."""
        with pytest.raises(ValueError, match="Invalid action type"):
            Action(type_="invalid_type")

    def test_default_params(self) -> None:
        """Action should default to empty params and current timestamp."""
        before = time.time()
        a = Action(type_="idle")
        after = time.time()
        assert a.params == {}
        assert before <= a.timestamp <= after


# ---------------------------------------------------------------------------
# GameState construction & properties
# ---------------------------------------------------------------------------


class TestGameState:
    """Test the GameState dataclass."""

    def test_default_construction(self) -> None:
        """GameState should construct with sensible defaults."""
        gs = GameState()
        assert gs.health == (100, 100)
        assert gs.energy == (100, 100)
        assert gs.location == "Unknown"
        assert gs.tier == 1
        assert gs.bp == 0
        assert gs.race == "Unknown"
        assert gs.current_state == "IDLE"
        assert gs.combat_active is False
        assert gs.in_menu is False
        assert gs.is_flying is False
        assert len(gs.nearby_entities) == 0
        assert len(gs.chat_messages) == 0

    def test_screen_default(self) -> None:
        """GameState screen should default to a minimal array."""
        gs = GameState()
        assert isinstance(gs.screen, np.ndarray)
        assert gs.screen.shape == (1, 1, 3)

    def test_health_pct_full(self) -> None:
        """health_pct should be 1.0 at full health."""
        gs = GameState(health=(100, 100))
        assert gs.health_pct == 1.0

    def test_health_pct_half(self) -> None:
        """health_pct should be 0.5 at half health."""
        gs = GameState(health=(50, 100))
        assert gs.health_pct == 0.5

    def test_health_pct_zero(self) -> None:
        """health_pct should be 0.0 at zero health."""
        gs = GameState(health=(0, 100))
        assert gs.health_pct == 0.0

    def test_health_pct_zero_max(self) -> None:
        """health_pct should be 0.0 when max is zero (edge case)."""
        gs = GameState(health=(0, 0))
        assert gs.health_pct == 0.0

    def test_energy_pct(self) -> None:
        """energy_pct should mirror health_pct logic."""
        gs = GameState(energy=(75, 100))
        assert gs.energy_pct == 0.75

    def test_is_alive(self) -> None:
        """is_alive should be True when health > 0."""
        gs = GameState(health=(1, 100))
        assert gs.is_alive is True

    def test_is_dead(self) -> None:
        """is_alive should be False when health == 0."""
        gs = GameState(health=(0, 100))
        assert gs.is_alive is False

    def test_strongest_nearby_enemy_none(self) -> None:
        """strongest_nearby_enemy should be None when no enemies."""
        gs = GameState()
        assert gs.strongest_nearby_enemy is None

    def test_strongest_nearby_enemy_found(self) -> None:
        """strongest_nearby_enemy should return the closest enemy."""
        e1 = Entity(name="FarEnemy", type_="enemy", distance=20.0)
        e2 = Entity(name="CloseEnemy", type_="enemy", distance=3.0)
        gs = GameState(nearby_entities=[e1, e2])
        enemy = gs.strongest_nearby_enemy
        assert enemy is not None
        assert enemy.name == "CloseEnemy"

    def test_strongest_nearby_ignores_non_enemies(self) -> None:
        """strongest_nearby_enemy should ignore players and NPCs."""
        player = Entity(name="Player", type_="player", distance=1.0)
        npc = Entity(name="NPC", type_="npc", distance=2.0)
        gs = GameState(nearby_entities=[player, npc])
        assert gs.strongest_nearby_enemy is None


# ---------------------------------------------------------------------------
# GameState.update_from_vision
# ---------------------------------------------------------------------------


class TestGameStateUpdate:
    """Test GameState.update_from_vision helper."""

    def test_update_health(self) -> None:
        gs = GameState()
        gs.update_from_vision(health=(80, 100))
        assert gs.health == (80, 100)

    def test_update_location(self) -> None:
        gs = GameState()
        gs.update_from_vision(location="Time Chamber")
        assert gs.location == "Time Chamber"

    def test_update_entities(self) -> None:
        e = Entity(name="Test", type_="enemy", distance=5.0)
        gs = GameState()
        gs.update_from_vision(entities=[e])
        assert len(gs.nearby_entities) == 1
        assert gs.nearby_entities[0].name == "Test"

    def test_update_combat_flag(self) -> None:
        gs = GameState()
        gs.update_from_vision(combat=True)
        assert gs.combat_active is True

    def test_update_frame(self) -> None:
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        gs = GameState()
        gs.update_from_vision(frame=frame)
        assert gs.screen is frame

    def test_update_does_not_override_unspecified_fields(self) -> None:
        gs = GameState(health=(90, 100), location="Earth")
        gs.update_from_vision(energy=(80, 100))
        # Health and location should be unchanged
        assert gs.health == (90, 100)
        assert gs.location == "Earth"
        assert gs.energy == (80, 100)

    def test_to_dict_excludes_screen(self) -> None:
        """to_dict should not include the large screen array."""
        gs = GameState(health=(85, 100), location="Earth", tier=5)
        d = gs.to_dict()
        assert "screen" not in d
        assert d["health"] == (85, 100)
        assert d["location"] == "Earth"
        assert d["tier"] == 5
        assert d["health_pct"] == 0.85

    def test_to_dict_entity_serialization(self) -> None:
        e = Entity(name="TestEnemy", type_="enemy", distance=5.0, health_pct=0.8, x=100, y=200)
        gs = GameState(nearby_entities=[e])
        d = gs.to_dict()
        assert len(d["nearby_entities"]) == 1
        assert d["nearby_entities"][0]["name"] == "TestEnemy"
        assert d["nearby_entities"][0]["type"] == "enemy"

    def test_to_dict_chat_truncated(self) -> None:
        """to_dict should include only the last 5 chat messages."""
        messages = [f"msg{i}" for i in range(10)]
        gs = GameState(chat_messages=messages)
        d = gs.to_dict()
        assert len(d["chat_messages"]) == 5
        assert d["chat_messages"][-1] == "msg9"
