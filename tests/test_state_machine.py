"""
Tests for brain.state_machine — FSM transitions, state entry/exit callbacks,
and action generation.

All tests use pure GameState objects with no external dependencies.
"""

from __future__ import annotations

import pytest

from brain.game_state import Action, Entity, GameState
from brain.state_machine import STATES, GameStateMachine, TRANSITIONS


# ---------------------------------------------------------------------------
# Construction & basic properties
# ---------------------------------------------------------------------------


class TestFSMConstruction:
    """Test GameStateMachine construction."""

    def test_initial_state_is_idle(self) -> None:
        """FSM should start in IDLE state."""
        fsm = GameStateMachine()
        assert fsm.current_state == "IDLE"

    def test_all_states_registered(self) -> None:
        """All STATES should be known to the machine."""
        fsm = GameStateMachine()
        for state in STATES:
            assert state in fsm._machine.states

    def test_repr(self) -> None:
        fsm = GameStateMachine()
        assert "GameStateMachine" in repr(fsm)
        assert "IDLE" in repr(fsm)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _force_state(fsm: GameStateMachine, state: str) -> None:
    """Force the FSM into a specific state for isolated transition tests."""
    fsm._machine.set_state(state)  # type: ignore[attr-defined]
    fsm._previous_state = "IDLE"
    fsm._state_entry_time = __import__("time").time() - 1.0  # ensure > 0 elapsed


# ---------------------------------------------------------------------------
# State transitions
# ---------------------------------------------------------------------------


class TestTransitions:
    """Test FSM state transitions based on GameState conditions."""

    def test_idle_to_exploring_no_targets(self) -> None:
        """IDLE -> EXPLORING when no targets nearby and not at training spot."""
        fsm = GameStateMachine()
        gs = GameState(location="Void", nearby_entities=[])
        fsm.update(gs)
        assert fsm.current_state == "EXPLORING"

    def test_idle_to_training_at_spot(self) -> None:
        """IDLE -> TRAINING when at a training location."""
        fsm = GameStateMachine()
        gs = GameState(location="Time Chamber", nearby_entities=[])
        fsm.update(gs)
        assert fsm.current_state == "TRAINING"

    def test_idle_to_training_earth(self) -> None:
        """IDLE -> TRAINING when at Earth (also a training spot)."""
        fsm = GameStateMachine()
        gs = GameState(location="Earth", nearby_entities=[])
        fsm.update(gs)
        assert fsm.current_state == "TRAINING"

    def test_exploring_to_training(self) -> None:
        """EXPLORING -> TRAINING when arriving at training spot."""
        fsm = GameStateMachine()
        fsm.update(GameState(location="Void"))  # First transition to EXPLORING
        fsm.update(GameState(location="Time Chamber"))
        assert fsm.current_state == "TRAINING"

    def test_training_to_combat(self) -> None:
        """TRAINING -> COMBAT when enemy detected."""
        fsm = GameStateMachine()
        _force_state(fsm, "TRAINING")
        enemy = Entity(name="Enemy", type_="enemy", distance=5.0)
        fsm.update(GameState(location="Time Chamber", nearby_entities=[enemy]))
        assert fsm.current_state == "COMBAT"

    def test_exploring_to_combat(self) -> None:
        """EXPLORING -> COMBAT when ambushed while exploring."""
        fsm = GameStateMachine()
        _force_state(fsm, "EXPLORING")
        enemy = Entity(name="Enemy", type_="enemy", distance=5.0)
        fsm.update(GameState(location="Void", nearby_entities=[enemy]))
        assert fsm.current_state == "COMBAT"

    def test_combat_to_fleeing_low_health(self) -> None:
        """COMBAT -> FLEEING when health < 30% and enemy present."""
        fsm = GameStateMachine()
        _force_state(fsm, "COMBAT")
        enemy = Entity(name="Enemy", type_="enemy", distance=3.0)
        gs = GameState(health=(20, 100), nearby_entities=[enemy], combat_active=True)
        fsm.update(gs)
        assert fsm.current_state == "FLEEING"

    def test_combat_to_idle_enemy_defeated(self) -> None:
        """COMBAT -> IDLE when enemy defeated and not at training spot."""
        fsm = GameStateMachine()
        _force_state(fsm, "COMBAT")
        # Enemy defeated
        fsm.update(GameState(health=(100, 100), nearby_entities=[], combat_active=False, location="Void"))
        assert fsm.current_state == "IDLE"

    def test_combat_to_training_enemy_defeated_at_spot(self) -> None:
        """COMBAT -> TRAINING when enemy defeated and at training spot."""
        fsm = GameStateMachine()
        _force_state(fsm, "COMBAT")
        fsm.update(GameState(health=(100, 100), nearby_entities=[], combat_active=False, location="Time Chamber"))
        assert fsm.current_state == "TRAINING"

    def test_any_to_menu(self) -> None:
        """Any state -> MENU when menu is open."""
        fsm = GameStateMachine()
        _force_state(fsm, "EXPLORING")
        fsm.update(GameState(in_menu=True))
        assert fsm.current_state == "MENU"

    def test_menu_to_idle(self) -> None:
        """MENU -> IDLE when menu closed."""
        fsm = GameStateMachine()
        _force_state(fsm, "MENU")
        fsm.update(GameState(in_menu=False))
        assert fsm.current_state == "IDLE"

    def test_any_to_dead(self) -> None:
        """Any state -> DEAD when health = 0."""
        fsm = GameStateMachine()
        _force_state(fsm, "EXPLORING")
        fsm.update(GameState(health=(0, 100)))
        assert fsm.current_state == "DEAD"

    def test_dead_to_idle(self) -> None:
        """DEAD -> IDLE when respawned (health > 0)."""
        fsm = GameStateMachine()
        _force_state(fsm, "DEAD")
        fsm.update(GameState(health=(50, 100)))
        assert fsm.current_state == "IDLE"

    def test_fleeing_to_recovering_safe(self) -> None:
        """FLEEING -> RECOVERING when safe distance reached."""
        fsm = GameStateMachine()
        _force_state(fsm, "FLEEING")
        far_enemy = Entity(name="Enemy", type_="enemy", distance=20.0)
        fsm.update(GameState(health=(20, 100), nearby_entities=[far_enemy]))
        assert fsm.current_state == "RECOVERING"

    def test_fleeing_to_combat_turn_tables(self) -> None:
        """FLEEING -> COMBAT when health regenerated enough."""
        fsm = GameStateMachine()
        _force_state(fsm, "FLEEING")
        enemy = Entity(name="Enemy", type_="enemy", distance=3.0)
        fsm.update(GameState(health=(70, 100), energy=(80, 100), nearby_entities=[enemy], combat_active=True))
        assert fsm.current_state == "COMBAT"

    def test_recovering_to_idle(self) -> None:
        """RECOVERING -> IDLE when health restored and not at training spot."""
        fsm = GameStateMachine()
        _force_state(fsm, "RECOVERING")
        fsm.update(GameState(health=(90, 100), energy=(60, 100), nearby_entities=[], location="Void"))
        assert fsm.current_state == "IDLE"

    def test_recovering_to_training(self) -> None:
        """RECOVERING -> IDLE -> TRAINING when restored and at training spot."""
        fsm = GameStateMachine()
        _force_state(fsm, "RECOVERING")
        # When health is restored, RECOVERING->IDLE takes priority over RECOVERING->TRAINING
        fsm.update(GameState(health=(90, 100), energy=(60, 100), nearby_entities=[], location="Time Chamber"))
        assert fsm.current_state == "IDLE"
        # Next tick: IDLE -> TRAINING (at training spot)
        fsm.update(GameState(health=(90, 100), energy=(60, 100), nearby_entities=[], location="Time Chamber"))
        assert fsm.current_state == "TRAINING"


# ---------------------------------------------------------------------------
# State entry/exit tracking
# ---------------------------------------------------------------------------


class TestStateTracking:
    """Test state entry time and previous state tracking."""

    def test_time_in_state_increases(self) -> None:
        """Time in state should be non-negative."""
        fsm = GameStateMachine()
        t = fsm.get_time_in_state()
        assert t >= 0.0

    def test_previous_state_tracked(self) -> None:
        """Previous state should be tracked after transition."""
        fsm = GameStateMachine()
        fsm.update(GameState(location="Time Chamber"))
        assert fsm.current_state == "TRAINING"
        assert fsm._previous_state == "IDLE"


# ---------------------------------------------------------------------------
# Action generation
# ---------------------------------------------------------------------------


class TestActionGeneration:
    """Test get_priority_action for each state."""

    def test_idle_action(self) -> None:
        """IDLE should return an idle action."""
        fsm = GameStateMachine()
        gs = GameState(location="Space")
        fsm.update(gs)
        action = fsm.get_priority_action()
        assert isinstance(action, Action)

    def test_exploring_action(self) -> None:
        """EXPLORING should return a move action."""
        fsm = GameStateMachine()
        fsm.update(GameState(location="Space"))
        action = fsm.get_priority_action()
        assert isinstance(action, Action)
        assert action.type_ == "move"

    def test_training_action(self) -> None:
        """TRAINING should return a train action."""
        fsm = GameStateMachine()
        fsm.update(GameState(location="Time Chamber"))
        action = fsm.get_priority_action()
        assert isinstance(action, Action)
        assert action.type_ == "train"

    def test_combat_action(self) -> None:
        """COMBAT should return a combat action."""
        fsm = GameStateMachine()
        _force_state(fsm, "COMBAT")
        enemy = Entity(name="Enemy", type_="enemy", distance=5.0)
        fsm.update(GameState(health=(100, 100), nearby_entities=[enemy], combat_active=True))
        action = fsm.get_priority_action()
        assert isinstance(action, Action)
        assert action.type_ == "combat"

    def test_fleeing_action(self) -> None:
        """FLEEING should return a flee action."""
        fsm = GameStateMachine()
        _force_state(fsm, "FLEEING")
        enemy = Entity(name="Enemy", type_="enemy", distance=3.0, x=500, y=400)
        fsm.update(GameState(health=(20, 100), nearby_entities=[enemy]))
        action = fsm.get_priority_action()
        assert isinstance(action, Action)
        assert action.type_ == "flee"

    def test_menu_action(self) -> None:
        """MENU should return a menu action."""
        fsm = GameStateMachine()
        _force_state(fsm, "MENU")
        fsm.update(GameState(in_menu=True))
        action = fsm.get_priority_action()
        assert isinstance(action, Action)
        assert action.type_ == "menu"

    def test_dead_action(self) -> None:
        """DEAD should return an idle action (waiting for respawn)."""
        fsm = GameStateMachine()
        _force_state(fsm, "DEAD")
        fsm.update(GameState(health=(0, 100)))
        action = fsm.get_priority_action()
        assert isinstance(action, Action)
        assert action.type_ == "idle"

    def test_no_game_state_returns_idle(self) -> None:
        """Without a game state, should return a safe idle action."""
        fsm = GameStateMachine()
        action = fsm.get_priority_action()
        assert isinstance(action, Action)
        assert action.type_ == "idle"


# ---------------------------------------------------------------------------
# Combat decisions
# ---------------------------------------------------------------------------


class TestCombatDecisions:
    """Test get_combat_decision."""

    def test_no_enemy_returns_idle(self) -> None:
        """No enemy should return idle combat decision."""
        fsm = GameStateMachine()
        fsm.update(GameState())
        decision = fsm.get_combat_decision()
        assert decision.action == "idle"

    def test_low_health_flee(self) -> None:
        """Health < 30% should recommend flee."""
        fsm = GameStateMachine()
        enemy = Entity(name="Enemy", type_="enemy", distance=3.0)
        fsm.update(GameState(health=(20, 100), nearby_entities=[enemy], combat_active=True))
        decision = fsm.get_combat_decision()
        assert decision.action == "flee"
        assert "dodge" in decision.abilities
        assert decision.priority == 10

    def test_medium_health_defend(self) -> None:
        """Health 30-50% should recommend defend."""
        fsm = GameStateMachine()
        enemy = Entity(name="Enemy", type_="enemy", distance=3.0)
        fsm.update(GameState(health=(40, 100), nearby_entities=[enemy], combat_active=True))
        decision = fsm.get_combat_decision()
        assert decision.action == "defend"
        assert decision.priority == 7

    def test_full_health_attack(self) -> None:
        """Health > 50% should recommend attack."""
        fsm = GameStateMachine()
        enemy = Entity(name="Enemy", type_="enemy", distance=3.0)
        fsm.update(GameState(health=(90, 100), nearby_entities=[enemy], combat_active=True))
        decision = fsm.get_combat_decision()
        assert decision.action == "attack"
        assert "target_lock" in decision.abilities


# ---------------------------------------------------------------------------
# Transitions table validation
# ---------------------------------------------------------------------------


class TestTransitionTable:
    """Validate the TRANSITIONS table structure."""

    def test_all_transitions_have_required_keys(self) -> None:
        """Every transition must have trigger, source, dest keys."""
        for t in TRANSITIONS:
            assert "trigger" in t
            assert "source" in t
            assert "dest" in t

    def test_all_states_are_defined(self) -> None:
        """Every state referenced in transitions must be in STATES."""
        referenced = set()
        for t in TRANSITIONS:
            src = t["source"]
            if isinstance(src, list):
                referenced.update(src)
            else:
                referenced.add(src)
            referenced.add(t["dest"])
        for state in referenced:
            assert state in STATES, f"State '{state}' in transitions but not in STATES"

    def test_tick_is_trigger(self) -> None:
        """All transitions should use 'tick' trigger."""
        for t in TRANSITIONS:
            assert t["trigger"] == "tick"
