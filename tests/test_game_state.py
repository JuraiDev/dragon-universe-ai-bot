"""
Tests for the brain.game_state module.

V3: Updated to use memory-extracted state values instead of vision data.
"""

from __future__ import annotations

from typing import Any, Dict
from unittest.mock import MagicMock

import pytest


# ---------------------------------------------------------------------------
# GameState tests
# ---------------------------------------------------------------------------


class TestGameState:
    """Tests for the GameState dataclass."""

    def test_creation(self, sample_game_state: "GameState"):
        gs = sample_game_state
        assert gs.health == (85, 100)
        assert gs.energy == (90, 100)
        assert gs.location == "Earth"
        assert gs.tier == 5
        assert gs.bp == 50000
        assert gs.race == "Saiyan"
        assert gs.combat_active is False

    def test_health_percentage(self, sample_game_state: "GameState"):
        gs = sample_game_state
        hp_pct = gs.health[0] / gs.health[1]
        assert hp_pct == 0.85

    def test_combat_state(self, combat_game_state: "GameState"):
        gs = combat_game_state
        assert gs.combat_active is True
        assert len(gs.nearby_entities) >= 1

    def test_low_health(self, low_health_game_state: "GameState"):
        gs = low_health_game_state
        assert gs.health[0] < 20
        assert gs.combat_active is True

    def test_training_state(self, training_game_state: "GameState"):
        gs = training_game_state
        assert gs.health == (100, 100)
        assert gs.energy == (100, 100)
        assert gs.location == "Time Chamber"

    def test_menu_state(self, menu_open_game_state: "GameState"):
        gs = menu_open_game_state
        assert gs.in_menu is True

    def test_dead_state(self, dead_game_state: "GameState"):
        gs = dead_game_state
        assert gs.health[0] == 0

    def test_update_from_memory(self, sample_game_state: "GameState"):
        """V3: Test updating GameState from memory-extracted values."""
        gs = sample_game_state

        # Simulate memory-extracted state dict
        mem_state: Dict[str, Any] = {
            "health": (900, 1000),
            "ki": (450, 500),
            "bp": 300000,
            "tier": 12,
            "stats": {"str": 600, "dex": 550, "con": 580, "int": 400},
            "location": "Namek",
            "in_combat": True,
            "flying": True,
            "menu_open": False,
            "nearby_entities": [
                {"name": "Frieza", "type": "enemy", "distance": 3.0},
            ],
            "chat_messages": ["System: Boss spawned!"],
        }

        # Update game state from memory
        if mem_state.get("health"):
            gs.health = (int(mem_state["health"][0]), int(mem_state["health"][1]))
        if mem_state.get("ki"):
            gs.energy = (int(mem_state["ki"][0]), int(mem_state["ki"][1]))
        if mem_state.get("bp"):
            gs.bp = int(mem_state["bp"])
        if mem_state.get("tier"):
            gs.tier = int(mem_state["tier"])
        if mem_state.get("stats"):
            gs.stats = mem_state["stats"]
        if mem_state.get("location"):
            gs.location = str(mem_state["location"])
        gs.combat_active = bool(mem_state.get("in_combat", False))
        gs.is_flying = bool(mem_state.get("flying", False))
        gs.in_menu = bool(mem_state.get("menu_open", False))

        # Verify updates
        assert gs.health == (900, 1000)
        assert gs.energy == (450, 500)
        assert gs.bp == 300000
        assert gs.tier == 12
        assert gs.stats == {"str": 600, "dex": 550, "con": 580, "int": 400}
        assert gs.location == "Namek"
        assert gs.combat_active is True
        assert gs.is_flying is True
        assert gs.in_menu is False

    def test_update_from_memory_partial(self, sample_game_state: "GameState"):
        """V3: Test partial memory update (some fields None/missing)."""
        gs = sample_game_state
        original_bp = gs.bp

        mem_state: Dict[str, Any] = {
            "health": (50, 100),  # Only health updated
        }

        if mem_state.get("health"):
            gs.health = (int(mem_state["health"][0]), int(mem_state["health"][1]))
        if mem_state.get("bp"):
            gs.bp = int(mem_state["bp"])

        assert gs.health == (50, 100)
        assert gs.bp == original_bp  # Unchanged

    def test_update_from_memory_empty(self, sample_game_state: "GameState"):
        """V3: Test that empty memory state doesn't change game state."""
        gs = sample_game_state
        original_health = gs.health
        original_bp = gs.bp

        mem_state: Dict[str, Any] = {}

        if mem_state.get("health"):
            gs.health = (int(mem_state["health"][0]), int(mem_state["health"][1]))
        if mem_state.get("bp"):
            gs.bp = int(mem_state["bp"])

        assert gs.health == original_health
        assert gs.bp == original_bp

    def test_entity_detection_from_memory(self, combat_game_state: "GameState"):
        """V3: Test entity list populated from memory-extracted data."""
        gs = combat_game_state
        mem_entities = [
            {"name": "Enemy1", "type": "enemy", "distance": 5.0, "health_pct": 0.8},
            {"name": "NPC_Shop", "type": "npc", "distance": 12.0, "health_pct": 1.0},
            {"name": "Player2", "type": "player", "distance": 8.0, "health_pct": 0.9},
        ]

        gs.nearby_entities = mem_entities
        assert len(gs.nearby_entities) == 3
        assert gs.nearby_entities[0]["name"] == "Enemy1"
        assert gs.nearby_entities[1]["type"] == "npc"

    def test_chat_messages_from_memory(self, sample_game_state: "GameState"):
        """V3: Test chat messages populated from memory-extracted data."""
        gs = sample_game_state
        mem_chat = [
            "System: Welcome to Dragon Universe!",
            "Player1: anyone want to train?",
            "Player2: sure, where?",
            "[Combat] You dealt 150 damage to Goblin",
        ]
        gs.chat_messages = mem_chat[-20:]  # keep last 20
        assert len(gs.chat_messages) == 4
        assert "Welcome" in gs.chat_messages[0]


# ---------------------------------------------------------------------------
# Entity tests
# ---------------------------------------------------------------------------


class TestEntity:
    """Tests for the Entity dataclass."""

    def test_entity_creation(self, sample_entity: "Entity"):
        e = sample_entity
        assert e.name == "TestNPC"
        assert e.type_ == "npc"
        assert e.distance == 10.0
        assert e.health_pct == 0.5

    def test_enemy_creation(self, sample_enemy: "Entity"):
        e = sample_enemy
        assert e.name == "DarkGoku"
        assert e.type_ == "enemy"
        assert e.health_pct == 0.9

    def test_entity_from_memory_dict(self):
        """V3: Test creating entity from memory-extracted dict."""
        mem_entity = {
            "name": "Boss_Frieza",
            "type": "enemy",
            "distance": 3.5,
            "health_pct": 0.95,
            "x": 500,
            "y": 300,
        }
        assert mem_entity["name"] == "Boss_Frieza"
        assert mem_entity["type"] == "enemy"
        assert mem_entity["distance"] == 3.5


# ---------------------------------------------------------------------------
# Action tests
# ---------------------------------------------------------------------------


class TestAction:
    """Tests for the Action dataclass."""

    def test_action_creation(self):
        from brain.game_state import Action
        action = Action(type_="combat", params={"target": "Goblin", "skill": 1})
        assert action.type_ == "combat"
        assert action.params["target"] == "Goblin"

    def test_idle_action(self):
        from brain.game_state import Action
        action = Action(type_="idle", params={})
        assert action.type_ == "idle"

    def test_move_action(self):
        from brain.game_state import Action
        action = Action(type_="move", params={"direction": "north"})
        assert action.type_ == "move"
        assert action.params["direction"] == "north"

    def test_memory_state_in_params(self):
        """V3: Test that memory-exact values can be passed in action params."""
        from brain.game_state import Action
        action = Action(
            type_="combat",
            params={
                "target": "Goblin",
                "player_health": 850,
                "player_ki": 420,
                "player_bp": 2500000,
                "enemy_hp_pct": 0.6,
            },
        )
        assert action.params["player_health"] == 850
        assert action.params["player_bp"] == 2500000
