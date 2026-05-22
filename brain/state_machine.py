"""
Finite state machine for fast reflex decisions in Dragon Universe.

Uses the ``transitions`` library to model player behaviour.  The state machine
evaluates the current GameState every frame and either transitions to a new
state or returns the highest-priority Action for the current state.

All transition conditions and action-selection logic are rule-based so the
hot-path stays under the 10 ms decision target.
"""

from __future__ import annotations

import logging
import math
import time
from typing import Any

from transitions import Machine

from brain.game_state import Action, CombatDecision, Entity, GameState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# States
# ---------------------------------------------------------------------------

STATES = [
    "IDLE",
    "EXPLORING",
    "TRAINING",
    "COMBAT",
    "FLEEING",
    "MENU",
    "DEAD",
    "RECOVERING",
]

# ---------------------------------------------------------------------------
# Transition table — dictionaries consumed by Machine.add_transition
# ---------------------------------------------------------------------------

TRANSITIONS: list[dict[str, Any]] = [
    # IDLE -> EXPLORING: nothing nearby, not at training spot
    {
        "trigger": "tick",
        "source": "IDLE",
        "dest": "EXPLORING",
        "conditions": ["_no_targets_nearby", "_not_at_training_spot"],
    },
    # IDLE -> TRAINING: arrived at training location
    {
        "trigger": "tick",
        "source": "IDLE",
        "dest": "TRAINING",
        "conditions": ["_at_training_spot"],
    },
    # EXPLORING -> TRAINING: arrived at optimal training location
    {
        "trigger": "tick",
        "source": "EXPLORING",
        "dest": "TRAINING",
        "conditions": ["_at_training_spot"],
    },
    # TRAINING -> COMBAT: enemy aggroed or PvP initiated
    {
        "trigger": "tick",
        "source": "TRAINING",
        "dest": "COMBAT",
        "conditions": ["_enemy_detected"],
    },
    # EXPLORING -> COMBAT: ambushed while exploring
    {
        "trigger": "tick",
        "source": "EXPLORING",
        "dest": "COMBAT",
        "conditions": ["_enemy_detected"],
    },
    # COMBAT -> FLEEING: health < 30% and opponent is strong
    {
        "trigger": "tick",
        "source": "COMBAT",
        "dest": "FLEEING",
        "conditions": ["_should_flee"],
    },
    # COMBAT -> TRAINING: enemy defeated
    {
        "trigger": "tick",
        "source": "COMBAT",
        "dest": "TRAINING",
        "conditions": ["_enemy_defeated", "_at_training_spot"],
    },
    # COMBAT -> IDLE: enemy defeated, nowhere to train
    {
        "trigger": "tick",
        "source": "COMBAT",
        "dest": "IDLE",
        "conditions": ["_enemy_defeated"],
    },
    # FLEEING -> RECOVERING: reached safe distance
    {
        "trigger": "tick",
        "source": "FLEEING",
        "dest": "RECOVERING",
        "conditions": ["_safe_distance_reached"],
    },
    # RECOVERING -> IDLE: health/energy restored
    {
        "trigger": "tick",
        "source": "RECOVERING",
        "dest": "IDLE",
        "conditions": ["_health_restored"],
    },
    # RECOVERING -> TRAINING: restored and at training spot
    {
        "trigger": "tick",
        "source": "RECOVERING",
        "dest": "TRAINING",
        "conditions": ["_health_restored", "_at_training_spot"],
    },
    # Any -> MENU: menu detected
    {
        "trigger": "tick",
        "source": ["IDLE", "EXPLORING", "TRAINING", "COMBAT", "FLEEING", "RECOVERING"],
        "dest": "MENU",
        "conditions": ["_menu_open"],
    },
    # MENU -> IDLE: menu closed
    {
        "trigger": "tick",
        "source": "MENU",
        "dest": "IDLE",
        "conditions": ["_menu_closed"],
    },
    # Any -> DEAD: health = 0
    {
        "trigger": "tick",
        "source": ["IDLE", "EXPLORING", "TRAINING", "COMBAT", "FLEEING", "RECOVERING", "MENU"],
        "dest": "DEAD",
        "conditions": ["_is_dead"],
    },
    # DEAD -> IDLE: respawned
    {
        "trigger": "tick",
        "source": "DEAD",
        "dest": "IDLE",
        "conditions": ["_is_alive"],
    },
    # FLEEING -> COMBAT: turned the tables (rare but possible)
    {
        "trigger": "tick",
        "source": "FLEEING",
        "dest": "COMBAT",
        "conditions": ["_can_turn_tables"],
    },
    # EXPLORING -> IDLE: decided to wait
    {
        "trigger": "tick",
        "source": "EXPLORING",
        "dest": "IDLE",
        "conditions": ["_no_targets_nearby"],
    },
]


# ---------------------------------------------------------------------------
# GameStateMachine
# ---------------------------------------------------------------------------


class GameStateMachine:
    """Finite state machine for fast reflex decisions.

    Wraps ``transitions.Machine`` and exposes a single **tick()** method
    that the orchestrator calls every frame.

    Example::

        gsm = GameStateMachine()
        current_state = gsm.update(game_state)
        action = gsm.get_priority_action()
    """

    def __init__(self) -> None:
        self._game_state: GameState | None = None
        self._last_action: Action | None = None
        self._state_entry_time: float = time.time()
        self._previous_state: str = "IDLE"

        # Build the underlying transitions Machine
        self._machine = Machine(
            model=self,
            states=STATES,
            initial="IDLE",
            transitions=TRANSITIONS,
            send_event=False,
            auto_transitions=False,
        )

        # Register state callbacks via the state object's add_callback method
        for state_name in STATES:
            state_obj = self._machine.states[state_name]
            state_obj.add_callback("enter", self._make_enter_callback(state_name))
            state_obj.add_callback("exit", self._make_exit_callback(state_name))

        logger.info("GameStateMachine initialised — states: %s", STATES)

    # -- public API ------------------------------------------------------------

    @property
    def current_state(self) -> str:
        """Return the name of the current state."""
        return self.state  # type: ignore[no-any-return]

    def update(self, game_state: GameState) -> str:
        """Evaluate the current state and attempt any valid transitions.

        Args:
            game_state: Fresh snapshot from the vision pipeline.

        Returns:
            The state name after transitions have been evaluated.
        """
        self._game_state = game_state
        previous = self.current_state

        try:
            self.tick()  # type: ignore[attr-defined]
        except Exception:
            # Machine rejected the transition — stay in current state
            pass

        if self.current_state != previous:
            self._previous_state = previous
            self._state_entry_time = time.time()
            logger.info(
                "State transition: %s -> %s", previous, self.current_state
            )

        return self.current_state

    def get_priority_action(self) -> Action:
        """Return the highest-priority Action for the *current* state.

        The decision logic is entirely rule-based so this method is fast
        enough to call every frame.

        Returns:
            An Action dataclass ready for the input controller.
        """
        if self._game_state is None:
            return Action(type_="idle", params={"reason": "no_game_state"})

        gs = self._game_state
        state = self.current_state

        if state == "IDLE":
            return self._action_idle(gs)
        if state == "EXPLORING":
            return self._action_exploring(gs)
        if state == "TRAINING":
            return self._action_training(gs)
        if state == "COMBAT":
            return self._action_combat(gs)
        if state == "FLEEING":
            return self._action_fleeing(gs)
        if state == "RECOVERING":
            return self._action_recovering(gs)
        if state == "MENU":
            return self._action_menu(gs)
        if state == "DEAD":
            return self._action_dead(gs)

        return Action(type_="idle", params={"reason": f"unknown_state_{state}"})

    def get_combat_decision(self) -> CombatDecision:
        """Evaluate combat and return a structured combat decision.

        Used by both the state machine (COMBAT state) and the LLM agent.

        Returns:
            CombatDecision with action, target, abilities, and priority.
        """
        if self._game_state is None:
            return CombatDecision(action="idle", priority=1)

        gs = self._game_state
        enemy = gs.strongest_nearby_enemy

        if enemy is None:
            return CombatDecision(action="idle", priority=1)

        # Flee check: health < 30% and opponent appears strong
        if gs.health_pct < 0.30:
            # Opponent "strong" heuristic: if we can't estimate their BP,
            # assume they're dangerous at low health.
            return CombatDecision(
                action="flee",
                target=enemy.name,
                abilities=["dodge", "fly"],
                priority=10,
            )

        # Health < 50% but not critical — play defensively
        if gs.health_pct < 0.50:
            return CombatDecision(
                action="defend",
                target=enemy.name,
                abilities=["dodge", "regenerate", "toggle_combo"],
                priority=7,
            )

        # Full combat engagement
        abilities = ["target_lock", "toggle_combo", "melee", "ki_blast"]
        if gs.current_transform:
            abilities.append("power_up")

        return CombatDecision(
            action="attack",
            target=enemy.name,
            abilities=abilities,
            priority=5,
        )

    def get_time_in_state(self) -> float:
        """Return seconds elapsed since entering the current state."""
        return time.time() - self._state_entry_time

    # -- transition conditions -------------------------------------------------
    # All methods prefixed with ``_`` so they don't pollute the public API.
    # They are referenced by string name in the TRANSITIONS table and called
    # reflexively by transitions.Machine.

    def _no_targets_nearby(self) -> bool:
        gs = self._game_state
        if gs is None:
            return True
        return len(gs.nearby_entities) == 0

    def _not_at_training_spot(self) -> bool:
        gs = self._game_state
        if gs is None:
            return True
        return gs.location not in ("Time Chamber", "Sacred World", "Earth")

    def _at_training_spot(self) -> bool:
        gs = self._game_state
        if gs is None:
            return False
        return gs.location in ("Time Chamber", "Sacred World", "Earth", "Space", "God Realm")

    def _enemy_detected(self) -> bool:
        gs = self._game_state
        if gs is None:
            return False
        enemies = [e for e in gs.nearby_entities if e.type_ == "enemy"]
        return len(enemies) > 0

    def _should_flee(self) -> bool:
        gs = self._game_state
        if gs is None:
            return False
        if gs.health_pct >= 0.30:
            return False
        # Flee if enemy is present and health is critically low
        enemy = gs.strongest_nearby_enemy
        if enemy is None:
            return False
        return True

    def _enemy_defeated(self) -> bool:
        gs = self._game_state
        if gs is None:
            return False
        enemies = [e for e in gs.nearby_entities if e.type_ == "enemy"]
        return len(enemies) == 0 and not gs.combat_active

    def _safe_distance_reached(self) -> bool:
        gs = self._game_state
        if gs is None:
            return True
        enemy = gs.strongest_nearby_enemy
        if enemy is None:
            return True
        # Safe if enemy is > 15 tiles away or no longer visible
        return enemy.distance > 15.0

    def _health_restored(self) -> bool:
        gs = self._game_state
        if gs is None:
            return False
        return gs.health_pct >= 0.80 and gs.energy_pct >= 0.50

    def _menu_open(self) -> bool:
        gs = self._game_state
        if gs is None:
            return False
        return gs.in_menu

    def _menu_closed(self) -> bool:
        gs = self._game_state
        if gs is None:
            return True
        return not gs.in_menu

    def _is_dead(self) -> bool:
        gs = self._game_state
        if gs is None:
            return False
        return not gs.is_alive

    def _is_alive(self) -> bool:
        gs = self._game_state
        if gs is None:
            return False
        return gs.is_alive

    def _can_turn_tables(self) -> bool:
        """Rare condition — player is fleeing but health regenerated enough."""
        gs = self._game_state
        if gs is None:
            return False
        return gs.health_pct >= 0.60 and gs.energy_pct >= 0.50

    # -- state action generators -----------------------------------------------

    def _action_idle(self, gs: GameState) -> Action:
        return Action(
            type_="idle",
            params={"reason": "waiting_for_target", "location": gs.location},
        )

    def _action_exploring(self, gs: GameState) -> Action:
        return Action(
            type_="move",
            params={
                "direction": "random",
                "reason": "exploring_for_training_spot",
                "location": gs.location,
            },
        )

    def _action_training(self, gs: GameState) -> Action:
        """Choose the correct training verb based on GameDB recommendations."""
        # Import here to avoid circular imports at module level
        from knowledge.game_db import GameDatabase

        available = ["train"]
        if gs.location == "Time Chamber":
            available.insert(0, "time_chamber")
        if gs.tier >= 3:
            available.insert(0, "shadow_spar")
        if gs.tier >= 5 and gs.location in ("Time Chamber", "Sacred World"):
            available.insert(0, "time_chamber")
        if gs.tier >= 8:
            available.insert(0, "meditation")

        # Check if there are stronger players nearby for leech
        stronger_players = [
            e for e in gs.nearby_entities
            if e.type_ == "player" and e.distance < 10
        ]
        if stronger_players and gs.tier >= 3:
            available.insert(0, "leech")

        best_method = GameDatabase.get_optimal_training_method(
            bp=gs.bp,
            tier=gs.tier,
            available_methods=available,
        )

        return Action(
            type_="train",
            params={
                "method": best_method,
                "location": gs.location,
                "duration": 300,
            },
        )

    def _action_combat(self, gs: GameState) -> Action:
        """COMBAT state: use combo toggle, target lock, appropriate skills."""
        combat = self.get_combat_decision()

        if combat.action == "flee":
            return Action(
                type_="combat",
                params={
                    "sub_action": "flee",
                    "target": combat.target,
                    "abilities": combat.abilities,
                    "priority": combat.priority,
                },
            )

        if combat.action == "defend":
            return Action(
                type_="combat",
                params={
                    "sub_action": "defend",
                    "target": combat.target,
                    "abilities": combat.abilities,
                    "priority": combat.priority,
                },
            )

        # Full attack
        abilities = list(combat.abilities)
        if gs.current_transform == "":
            abilities.append("transform")

        return Action(
            type_="combat",
            params={
                "sub_action": "attack",
                "target": combat.target,
                "abilities": abilities,
                "combo_toggle": True,
                "target_lock": True,
                "priority": combat.priority,
            },
        )

    def _action_fleeing(self, gs: GameState) -> Action:
        """FLEEING state: move opposite direction from enemy."""
        enemy = gs.strongest_nearby_enemy
        direction = "away"

        if enemy is not None:
            # Calculate flee vector (opposite from enemy)
            dx = -(enemy.x - 400)  # assuming 800px wide screen center
            dy = -(enemy.y - 300)  # assuming 600px high screen center

            # Normalize to cardinal direction
            if abs(dx) > abs(dy):
                direction = "left" if dx < 0 else "right"
            else:
                direction = "up" if dy < 0 else "down"

        return Action(
            type_="flee",
            params={
                "direction": direction,
                "fly": True,
                "target": enemy.name if enemy else "",
                "reason": "low_health_flee",
                "health_pct": gs.health_pct,
            },
        )

    def _action_recovering(self, gs: GameState) -> Action:
        """RECOVERING state: wait for health/energy regeneration."""
        # If we have regeneration ability, use it
        abilities = []
        if gs.race in ("Bio-Android", "Majin", "Namekian"):
            abilities.append("regenerate")

        return Action(
            type_="idle",
            params={
                "reason": "recovering_health_energy",
                "health_pct": gs.health_pct,
                "energy_pct": gs.energy_pct,
                "abilities": abilities,
                "duration": 30,  # check again in 30 seconds
            },
        )

    def _action_menu(self, gs: GameState) -> Action:
        return Action(
            type_="menu",
            params={
                "reason": "menu_is_open",
                "action": "press_esc_to_close",
            },
        )

    def _action_dead(self, gs: GameState) -> Action:
        return Action(
            type_="idle",
            params={
                "reason": "waiting_for_respawn",
                "health": gs.health,
            },
        )

    # -- state entry / exit callbacks ------------------------------------------

    def _make_enter_callback(self, state_name: str):
        """Factory: returns an on_enter callback for *state_name*."""

        def callback(*args, **kwargs):
            logger.info(
                "[FSM] Entering state: %s (previous: %s)",
                state_name,
                getattr(self, "_previous_state", "?"),
            )
            self._state_entry_time = time.time()

        return callback

    def _make_exit_callback(self, state_name: str):
        """Factory: returns an on_exit callback for *state_name*."""

        def callback(*args, **kwargs):
            elapsed = time.time() - self._state_entry_time
            logger.info(
                "[FSM] Exiting state: %s (duration: %.1fs)", state_name, elapsed
            )

        return callback

    def __repr__(self) -> str:
        return f"GameStateMachine(state={self.current_state})"
