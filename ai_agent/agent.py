"""
Autonomous AI Agent for Dragon Universe AI Automation System.

Fully autonomous AI agent that plays Dragon Universe using a
perceive-think-decide-act-learn loop. Integrates behaviour trees,
goal hierarchies, agent memory, and optional LLM strategy input.

Designed to work with or without an LLM API — rule-based fallbacks
ensure continuous operation even when the LLM is unavailable.

Architecture::

    perceive() -> gather sensory input
    think()    -> update goals, assess threats, plan
    decide()   -> choose best action (behaviour tree + LLM)
    act()      -> execute chosen action
    learn()    -> update Q-values, memory, strategy

Example::

    agent = AutonomousAgent(
        state_extractor=extractor,
        knowledge_db=knowledge_db,
        input_controller=controller,
        llm_strategist=llm_agent,
    )
    agent.run()  # Blocking main loop
"""

from __future__ import annotations

import json
import logging
import random
import threading
import time
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.logger import get_logger

logger = get_logger("ai_agent.agent")


# ---------------------------------------------------------------------------
# Action dataclass
# ---------------------------------------------------------------------------


@dataclass
class Action:
    """A concrete action chosen by the autonomous agent.

    Attributes:
        type_: Action category — "move", "combat", "train", "interact",
            "transform", "flee", "menu", "idle", "chat", "social".
        params: Action-specific parameters.
        priority: Urgency 1-100 (higher = act now).
        reasoning: Human-readable explanation for the action.
        source: Which system chose this — "bt", "llm", "rule", "memory".
    """

    type_: str
    params: dict[str, Any] = field(default_factory=dict)
    priority: int = 50
    reasoning: str = ""
    source: str = "rule"

    def __post_init__(self) -> None:
        valid_types = {
            "move", "combat", "train", "interact", "transform",
            "flee", "menu", "idle", "chat", "social", "explore", "rest",
        }
        if self.type_ not in valid_types:
            raise ValueError(f"Invalid action type: {self.type_}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type_,
            "params": self.params,
            "priority": self.priority,
            "reasoning": self.reasoning,
            "source": self.source,
        }


# ---------------------------------------------------------------------------
# GoalHierarchy
# ---------------------------------------------------------------------------


class GoalHierarchy:
    """Hierarchical goal system for the autonomous agent.

    Goals are organised by priority, with higher-priority goals
    overriding lower-priority ones. Each goal has a condition
    function that determines when it is active.

    Built-in goals:
        - survive (100): Critical health
        - recover (90): Low health
        - level_up (70): Below target tier
        - get_stronger (60): Below target BP
        - learn_skills (50): Few skills known
        - pvp (40): High enough tier for PvP
        - explore (20): Always active

    Example::

        goals = GoalHierarchy()
        current = goals.get_current_goal(player_state)
        goals.set_custom_goal("farm_zenni", 55, lambda s: s['zenni'] < 1000)
    """

    GOALS: dict[str, dict[str, Any]] = {
        "survive": {
            "priority": 100,
            "check": lambda s: s.get("health_pct", 1.0) < 0.3 or s.get("is_ko", False),
            "description": "Critical survival — heal or flee immediately",
        },
        "recover": {
            "priority": 90,
            "check": lambda s: s.get("health_pct", 1.0) < 0.5,
            "description": "Recover health and energy",
        },
        "escape": {
            "priority": 85,
            "check": lambda s: s.get("combat_active", False) and s.get("health_pct", 1.0) < 0.4,
            "description": "Escape from losing combat",
        },
        "level_up": {
            "priority": 70,
            "check": lambda s: s.get("tier", 1) < s.get("target_tier", 50),
            "description": "Gain tiers through training",
        },
        "get_stronger": {
            "priority": 60,
            "check": lambda s: s.get("bp", 0) < s.get("target_bp", 1_000_000),
            "description": "Increase battle power",
        },
        "farm_zenni": {
            "priority": 55,
            "check": lambda s: s.get("zenni", 0) < s.get("zenni_target", 5000),
            "description": "Earn zenni for equipment",
        },
        "learn_skills": {
            "priority": 50,
            "check": lambda s: len(s.get("skills", [])) < s.get("target_skills", 10),
            "description": "Acquire new abilities",
        },
        "pvp": {
            "priority": 40,
            "check": lambda s: s.get("tier", 1) >= 20 and s.get("health_pct", 1.0) > 0.8,
            "description": "Engage in player versus player combat",
        },
        "social": {
            "priority": 25,
            "check": lambda s: len(s.get("nearby_entities", [])) > 0,
            "description": "Interact with other players",
        },
        "explore": {
            "priority": 20,
            "check": lambda s: True,
            "description": "Explore the game world",
        },
    }

    def __init__(self) -> None:
        self._custom_goals: dict[str, dict[str, Any]] = {}
        self._disabled_goals: set[str] = set()
        self._goal_history: list[dict[str, Any]] = []
        self._current_goal: str = "explore"

    # -- public API -----------------------------------------------------------

    def get_current_goal(self, state: dict[str, Any]) -> str:
        """Return the highest-priority active goal for the given state.

        Evaluates all goals (built-in + custom) in priority order and
        returns the name of the first active one.

        Args:
            state: Current game state dictionary.

        Returns:
            Goal name string.
        """
        all_goals = {**self.GOALS, **self._custom_goals}

        # Sort by priority descending
        sorted_goals = sorted(
            all_goals.items(),
            key=lambda x: x[1]["priority"],
            reverse=True,
        )

        for name, goal in sorted_goals:
            if name in self._disabled_goals:
                continue
            try:
                if goal["check"](state):
                    if self._current_goal != name:
                        self._log_goal_change(self._current_goal, name, state)
                        self._current_goal = name
                    return name
            except Exception as exc:
                logger.debug("Goal check error for '%s': %s", name, exc)

        return "explore"  # Default fallback

    def set_custom_goal(
        self,
        name: str,
        priority: int,
        condition: Callable[[dict[str, Any]], bool],
        description: str = "",
    ) -> None:
        """Add a custom goal to the hierarchy.

        Args:
            name: Unique goal identifier.
            priority: Priority value (higher = more important).
            condition: Function(state) -> bool that checks if goal is active.
            description: Human-readable description.
        """
        self._custom_goals[name] = {
            "priority": priority,
            "check": condition,
            "description": description or f"Custom goal: {name}",
        }
        logger.debug("Custom goal added: %s (priority=%d)", name, priority)

    def remove_custom_goal(self, name: str) -> None:
        """Remove a custom goal."""
        if name in self._custom_goals:
            del self._custom_goals[name]
            logger.debug("Custom goal removed: %s", name)

    def disable_goal(self, name: str) -> None:
        """Temporarily disable a goal (built-in or custom)."""
        self._disabled_goals.add(name)
        logger.debug("Goal disabled: %s", name)

    def enable_goal(self, name: str) -> None:
        """Re-enable a disabled goal."""
        self._disabled_goals.discard(name)
        logger.debug("Goal enabled: %s", name)

    def get_goal_info(self, name: str) -> dict[str, Any] | None:
        """Get information about a specific goal."""
        all_goals = {**self.GOALS, **self._custom_goals}
        goal = all_goals.get(name)
        if goal:
            return {
                "name": name,
                "priority": goal["priority"],
                "description": goal.get("description", ""),
                "disabled": name in self._disabled_goals,
            }
        return None

    def get_all_active_goals(self, state: dict[str, Any]) -> list[str]:
        """Return all currently active goals, sorted by priority."""
        all_goals = {**self.GOALS, **self._custom_goals}
        active: list[tuple[str, int]] = []

        for name, goal in all_goals.items():
            if name in self._disabled_goals:
                continue
            try:
                if goal["check"](state):
                    active.append((name, goal["priority"]))
            except Exception:
                pass

        active.sort(key=lambda x: x[1], reverse=True)
        return [name for name, _ in active]

    def get_goal_history(self, count: int = 20) -> list[dict[str, Any]]:
        """Get recent goal changes."""
        return deepcopy(self._goal_history[-count:])

    def _log_goal_change(self, old: str, new: str, state: dict[str, Any]) -> None:
        self._goal_history.append({
            "from": old,
            "to": new,
            "timestamp": time.time(),
            "state_summary": {
                "health_pct": state.get("health_pct"),
                "tier": state.get("tier"),
                "bp": state.get("bp"),
            },
        })

    def __repr__(self) -> str:
        total = len(self.GOALS) + len(self._custom_goals)
        disabled = len(self._disabled_goals)
        return f"GoalHierarchy(goals={total}, custom={len(self._custom_goals)}, disabled={disabled})"


# ---------------------------------------------------------------------------
# AgentMemory
# ---------------------------------------------------------------------------


class AgentMemory:
    """Memory system for the AI agent.

    Stores experiences, player information, combat history, and
    successful strategies. Uses simple recency-weighted retrieval
    for similar experience lookup.

    Args:
        max_size: Maximum number of experiences to store.

    Example::

        memory = AgentMemory(max_size=2000)
        memory.add_experience({"state": state, "action": action, "outcome": outcome})
        similar = memory.get_similar_experiences(current_state, k=5)
    """

    def __init__(self, max_size: int = 1000) -> None:
        self.max_size = max_size
        self._experiences: list[dict[str, Any]] = []
        self._player_memory: dict[str, dict[str, Any]] = {}
        self._combat_history: list[dict[str, Any]] = []
        self._successful_strategies: dict[str, list[dict[str, Any]]] = {}
        self._location_memory: dict[str, dict[str, Any]] = {}
        self._total_experiences: int = 0

    # -- public API: experiences ----------------------------------------------

    def add_experience(self, experience: dict[str, Any]) -> None:
        """Store an experience (state, action, outcome).

        Args:
            experience: Dict with keys like state, action, outcome,
                reward, timestamp.
        """
        experience["timestamp"] = time.time()
        self._experiences.append(experience)
        self._total_experiences += 1

        if len(self._experiences) > self.max_size:
            # Remove oldest 25%
            cutoff = self.max_size // 4
            self._experiences = self._experiences[cutoff:]

    def get_similar_experiences(self, state: dict[str, Any], k: int = 5) -> list[dict[str, Any]]:
        """Find similar past experiences based on state features.

        Uses a simple feature-matching heuristic: experiences with
        similar health, tier, BP, and location are considered similar.

        Args:
            state: Current game state.
            k: Number of similar experiences to return.

        Returns:
            List of the k most similar experiences.
        """
        if not self._experiences:
            return []

        def _score(exp: dict[str, Any]) -> float:
            s = exp.get("state", {})
            score = 0.0

            # Health similarity
            h1 = s.get("health_pct", 0.5)
            h2 = state.get("health_pct", 0.5)
            score += 1.0 - abs(h1 - h2)

            # Tier similarity
            t1 = s.get("tier", 1)
            t2 = state.get("tier", 1)
            score += max(0, 1.0 - abs(t1 - t2) / 10.0)

            # BP similarity (log scale)
            bp1 = s.get("bp", 1000)
            bp2 = state.get("bp", 1000)
            if bp1 > 0 and bp2 > 0:
                score += max(0, 1.0 - abs(bp1 - bp2) / max(bp1, bp2))

            # Location match
            if s.get("location") == state.get("location"):
                score += 1.0

            # Recency bonus
            age = time.time() - exp.get("timestamp", time.time())
            score += max(0, 1.0 - age / 3600)  # 1 hour decay

            return score

        # Sort by score descending
        scored = sorted(self._experiences, key=_score, reverse=True)
        return deepcopy(scored[:k])

    # -- public API: player memory --------------------------------------------

    def remember_player(self, name: str, data: dict[str, Any]) -> None:
        """Remember information about a player.

        Args:
            name: Player name.
            data: Dict with info like: bp, tier, race, friendly, hostile,
                last_seen, notes.
        """
        existing = self._player_memory.get(name, {})
        existing.update(data)
        existing["last_seen"] = time.time()
        existing["encounter_count"] = existing.get("encounter_count", 0) + 1
        self._player_memory[name] = existing

    def get_player_memory(self, name: str) -> dict[str, Any] | None:
        """Get remembered info about a player."""
        mem = self._player_memory.get(name)
        return deepcopy(mem) if mem else None

    def get_hostile_players(self) -> list[str]:
        """Get list of players marked as hostile."""
        return [
            name for name, data in self._player_memory.items()
            if data.get("hostile", False)
        ]

    def get_friendly_players(self) -> list[str]:
        """Get list of players marked as friendly."""
        return [
            name for name, data in self._player_memory.items()
            if data.get("friendly", False)
        ]

    # -- public API: combat history -------------------------------------------

    def get_recent_combats(self, count: int = 10) -> list[dict[str, Any]]:
        """Get recent combat records."""
        return deepcopy(self._combat_history[-count:])

    def record_combat(self, record: dict[str, Any]) -> None:
        """Record a combat outcome."""
        record["timestamp"] = time.time()
        self._combat_history.append(record)
        if len(self._combat_history) > 500:
            self._combat_history = self._combat_history[-250:]

    # -- public API: successful strategies ------------------------------------

    def get_successful_strategies(self, situation: str) -> list[dict[str, Any]]:
        """Get successful strategies for a given situation type.

        Args:
            situation: Situation descriptor (e.g., "low_health_pvp",
                "high_tier_training").

        Returns:
            List of successful strategy records.
        """
        return deepcopy(self._successful_strategies.get(situation, []))

    def record_successful_strategy(self, situation: str, strategy: dict[str, Any]) -> None:
        """Record a successful strategy for a situation."""
        if situation not in self._successful_strategies:
            self._successful_strategies[situation] = []
        strategy["timestamp"] = time.time()
        self._successful_strategies[situation].append(strategy)

    # -- public API: location memory ------------------------------------------

    def remember_location(self, name: str, data: dict[str, Any]) -> None:
        """Remember information about a location."""
        self._location_memory[name] = {
            **data,
            "last_visited": time.time(),
        }

    def get_location_memory(self, name: str) -> dict[str, Any] | None:
        """Get remembered info about a location."""
        mem = self._location_memory.get(name)
        return deepcopy(mem) if mem else None

    # -- public API: general --------------------------------------------------

    def get_stats(self) -> dict[str, Any]:
        """Get memory statistics."""
        return {
            "experiences_stored": len(self._experiences),
            "total_experiences_ever": self._total_experiences,
            "players_remembered": len(self._player_memory),
            "combats_recorded": len(self._combat_history),
            "strategies_recorded": sum(len(v) for v in self._successful_strategies.values()),
            "locations_remembered": len(self._location_memory),
        }

    def clear(self) -> None:
        """Clear all memory (use with caution)."""
        self._experiences.clear()
        self._player_memory.clear()
        self._combat_history.clear()
        self._successful_strategies.clear()
        self._location_memory.clear()
        logger.info("Agent memory cleared")

    def __repr__(self) -> str:
        return (
            f"AgentMemory(experiences={len(self._experiences)}, "
            f"players={len(self._player_memory)}, "
            f"combats={len(self._combat_history)})"
        )


# ---------------------------------------------------------------------------
# AutonomousAgent
# ---------------------------------------------------------------------------


class AutonomousAgent:
    """Fully autonomous AI agent that plays Dragon Universe.

    Implements a perceive-think-decide-act-learn loop with:
    - Goal hierarchy for high-level direction
    - Agent memory for learning from experience
    - Behaviour tree + LLM for decision making
    - Graceful degradation when LLM is unavailable

    Args:
        state_extractor: Game state extraction interface.
        knowledge_db: Knowledge database for game info.
        input_controller: Input controller for executing actions.
        llm_strategist: Optional LLM agent for strategic decisions.
        cheat_engine: Optional cheat engine for advanced features.

    Example::

        agent = AutonomousAgent(extractor, knowledge_db, controller, llm)
        agent.run()  # Blocking — runs until stop() is called
    """

    def __init__(
        self,
        state_extractor: Any,
        knowledge_db: Any,
        input_controller: Any,
        llm_strategist: Any | None = None,
        cheat_engine: Any | None = None,
    ) -> None:
        self.state_extractor = state_extractor
        self.knowledge_db = knowledge_db
        self.input_controller = input_controller
        self.llm_strategist = llm_strategist
        self.cheat_engine = cheat_engine

        # Core systems
        self.goals = GoalHierarchy()
        self.memory = AgentMemory()
        self._behaviour_controller: Any | None = None  # Set via setter

        # State
        self.running = False
        self._stop_event = threading.Event()
        self._loop_count: int = 0
        self._last_action: Action | None = None
        self._last_state: dict[str, Any] = {}
        self._current_goal: str = "explore"

        # Performance tracking
        self._loop_times: list[float] = []
        self._action_counts: dict[str, int] = {
            "move": 0, "combat": 0, "train": 0, "interact": 0,
            "transform": 0, "flee": 0, "menu": 0, "idle": 0,
            "chat": 0, "social": 0, "explore": 0, "rest": 0,
        }

        # Configuration
        self._loop_interval: float = 1.0
        self._llm_fallback_enabled: bool = True
        self._debug_mode: bool = False

        logger.info("AutonomousAgent initialized (llm=%s)", "available" if llm_strategist else "disabled")

    # -- public API: main loop ------------------------------------------------

    def run(self) -> None:
        """Main autonomous loop. Blocking — runs until stop() is called.

        The loop follows the perceive-think-decide-act-learn cycle:
        1. perceive() -> gather sensory input
        2. think()    -> update goals, assess threats
        3. decide()   -> choose best action
        4. act()      -> execute chosen action
        5. learn()    -> update memory and strategy
        """
        logger.info("Autonomous agent loop starting...")
        self.running = True
        self._stop_event.clear()

        while self.running and not self._stop_event.is_set():
            loop_start = time.perf_counter()

            try:
                # 1. PERCEIVE
                state = self.perceive()

                # 2. THINK
                self.think(state)

                # 3. DECIDE
                action = self.decide(state)

                # 4. ACT
                self.act(action)

                # 5. LEARN
                self.learn(state, action)

                self._last_action = action
                self._last_state = deepcopy(state)
                self._loop_count += 1

            except Exception as exc:
                logger.error("Agent loop error: %s", exc, exc_info=self._debug_mode)
                time.sleep(2.0)

            # Timing control
            loop_elapsed = time.perf_counter() - loop_start
            self._loop_times.append(loop_elapsed)
            if len(self._loop_times) > 100:
                self._loop_times.pop(0)

            sleep_time = max(0, self._loop_interval - loop_elapsed)
            if sleep_time > 0:
                self._stop_event.wait(timeout=sleep_time + random.uniform(0, 0.5))

        logger.info("Autonomous agent loop stopped (%d iterations)", self._loop_count)

    def stop(self) -> None:
        """Stop the autonomous agent loop."""
        logger.info("Stopping autonomous agent...")
        self.running = False
        self._stop_event.set()

    def run_single_iteration(self) -> Action:
        """Run a single perceive-think-decide-act-learn iteration.

        Returns:
            The Action that was chosen and executed.
        """
        state = self.perceive()
        self.think(state)
        action = self.decide(state)
        self.act(action)
        self.learn(state, action)
        return action

    # -- perceive-think-decide-act-learn --------------------------------------

    def perceive(self) -> dict[str, Any]:
        """Gather all sensory input: memory state, chat, nearby entities.

        Returns:
            A comprehensive state dictionary combining game state,
            memory, and environmental data.
        """
        # Base game state
        game_state: dict[str, Any] = {}
        try:
            if hasattr(self.state_extractor, "get_player_state"):
                game_state = self.state_extractor.get_player_state() or {}
        except Exception as exc:
            logger.debug("State extraction error: %s", exc)

        # Enrich with memory
        game_state["_agent_memory"] = {
            "known_players": list(self.memory._player_memory.keys()),
            "hostile_players": self.memory.get_hostile_players(),
            "recent_combats": len(self.memory._combat_history),
        }

        # Enrich with goal info
        game_state["_current_goal"] = self._current_goal
        game_state["_active_goals"] = self.goals.get_all_active_goals(game_state)

        # Add timestamp
        game_state["_perception_time"] = time.time()

        return game_state

    def think(self, state: dict[str, Any]) -> None:
        """Update goals, assess threats, plan actions.

        Args:
            state: Current perceived state.
        """
        # Update goal
        self._current_goal = self.goals.get_current_goal(state)

        # Assess nearby threats
        nearby = state.get("nearby_entities", [])
        my_bp = state.get("bp", 0)

        for entity in nearby:
            if isinstance(entity, dict) and entity.get("type") == "player":
                name = entity.get("name", "")
                their_bp = entity.get("bp", 0)

                # Remember this player
                self.memory.remember_player(name, {
                    "bp": their_bp,
                    "tier": entity.get("tier"),
                    "race": entity.get("race"),
                    "last_location": state.get("area_name"),
                })

                # Mark as hostile if much stronger and aggressive
                if their_bp > my_bp * 2 and entity.get("combat_active"):
                    self.memory.remember_player(name, {"hostile": True})

        # Plan: check if we have successful strategies for this situation
        situation = self._classify_situation(state)
        strategies = self.memory.get_successful_strategies(situation)
        state["_known_strategies"] = strategies

    def decide(self, state: dict[str, Any]) -> Action:
        """Choose best action using behaviour tree + LLM fallback.

        First attempts to use the behaviour tree if available, then
        falls back to rule-based decisions, and optionally consults
        the LLM for strategic choices.

        Args:
            state: Current perceived state.

        Returns:
            The chosen Action.
        """
        # Try behaviour tree first
        if self._behaviour_controller:
            try:
                bt_action = self._behaviour_controller.tick(state)
                if bt_action:
                    return bt_action
            except Exception as exc:
                logger.debug("Behaviour tree error: %s", exc)

        # Rule-based decision by goal
        goal = self._current_goal
        action = self._decide_by_goal(goal, state)

        # Optionally enhance with LLM
        if self.llm_strategist and self._llm_fallback_enabled:
            try:
                llm_action = self._consult_llm(state)
                if llm_action and llm_action.priority > action.priority:
                    action = llm_action
            except Exception as exc:
                logger.debug("LLM consultation error: %s", exc)

        return action

    def act(self, action: Action) -> None:
        """Execute the chosen action.

        Args:
            action: The Action to execute.
        """
        logger.debug("Acting: %s (priority=%d, source=%s)", action.type_, action.priority, action.source)

        try:
            if action.type_ == "move":
                self._act_move(action)
            elif action.type_ == "combat":
                self._act_combat(action)
            elif action.type_ == "train":
                self._act_train(action)
            elif action.type_ == "interact":
                self._act_interact(action)
            elif action.type_ == "transform":
                self._act_transform(action)
            elif action.type_ == "flee":
                self._act_flee(action)
            elif action.type_ == "menu":
                self._act_menu(action)
            elif action.type_ == "chat":
                self._act_chat(action)
            elif action.type_ == "social":
                self._act_social(action)
            elif action.type_ == "explore":
                self._act_explore(action)
            elif action.type_ == "rest":
                self._act_rest(action)
            elif action.type_ == "idle":
                pass  # Do nothing

            self._action_counts[action.type_] += 1

        except Exception as exc:
            logger.error("Action execution error (%s): %s", action.type_, exc)

    def learn(self, state: dict[str, Any], action: Action) -> None:
        """Update Q-values, memory, and strategy based on outcome.

        Args:
            state: The state after the action was taken.
            action: The action that was executed.
        """
        # Store experience
        experience = {
            "state": deepcopy(self._last_state),
            "action": action.to_dict(),
            "outcome_state": deepcopy(state),
            "goal": self._current_goal,
        }
        self.memory.add_experience(experience)

        # Record successful strategies
        if action.priority >= 70:
            situation = self._classify_situation(state)
            self.memory.record_successful_strategy(situation, {
                "action": action.to_dict(),
                "state_summary": {
                    "health_pct": state.get("health_pct"),
                    "tier": state.get("tier"),
                    "bp": state.get("bp"),
                },
            })

    # -- public API: status and configuration ---------------------------------

    def get_status(self) -> dict[str, Any]:
        """Get current agent status.

        Returns:
            Dict with goal, location, activity, stats, and performance.
        """
        return {
            "running": self.running,
            "loop_count": self._loop_count,
            "current_goal": self._current_goal,
            "last_action": self._last_action.to_dict() if self._last_action else None,
            "action_counts": deepcopy(self._action_counts),
            "avg_loop_time_ms": round(sum(self._loop_times) / len(self._loop_times) * 1000, 1) if self._loop_times else 0,
            "memory_stats": self.memory.get_stats(),
            "llm_available": self.llm_strategist is not None,
        }

    def set_behaviour_controller(self, controller: Any) -> None:
        """Set the behaviour tree controller."""
        self._behaviour_controller = controller

    def set_loop_interval(self, interval: float) -> None:
        """Set the main loop interval in seconds."""
        self._loop_interval = max(0.1, interval)

    def enable_llm_fallback(self, enabled: bool = True) -> None:
        """Enable or disable LLM fallback for decisions."""
        self._llm_fallback_enabled = enabled

    def set_debug_mode(self, enabled: bool = True) -> None:
        """Enable or disable debug logging."""
        self._debug_mode = enabled

    # -- internal: action execution -------------------------------------------

    def _act_move(self, action: Action) -> None:
        target = action.params.get("target", "")
        self._send_command(f"move {target}")

    def _act_combat(self, action: Action) -> None:
        target = action.params.get("target", "")
        abilities = action.params.get("abilities", [])
        self._send_command(f"attack {target}")
        for ability in abilities:
            time.sleep(0.2)
            self._send_command(f"use {ability}")

    def _act_train(self, action: Action) -> None:
        train_type = action.params.get("type", "basic")
        self._send_command(f"train {train_type}")

    def _act_interact(self, action: Action) -> None:
        target = action.params.get("target", "")
        interaction = action.params.get("interaction", "interact")
        self._send_command(f"{interaction} {target}")

    def _act_transform(self, action: Action) -> None:
        form = action.params.get("form", "highest")
        self._send_command(f"transform {form}")

    def _act_flee(self, action: Action) -> None:
        direction = action.params.get("direction", "")
        if direction:
            self._send_command(f"flee {direction}")
        else:
            self._send_command("flee")

    def _act_menu(self, action: Action) -> None:
        menu = action.params.get("menu", "")
        self._send_command(f"menu {menu}")

    def _act_chat(self, action: Action) -> None:
        message = action.params.get("message", "")
        self._send_chat(message)

    def _act_social(self, action: Action) -> None:
        interaction = action.params.get("interaction", "")
        target = action.params.get("target", "")
        self._send_command(f"{interaction} {target}")

    def _act_explore(self, action: Action) -> None:
        direction = action.params.get("direction", random.choice(["north", "south", "east", "west"]))
        self._send_command(f"move {direction}")

    def _act_rest(self, action: Action) -> None:
        self._send_command("rest")
        time.sleep(action.params.get("duration", 5.0))

    # -- internal: decision helpers -------------------------------------------

    def _decide_by_goal(self, goal: str, state: dict[str, Any]) -> Action:
        """Make a rule-based decision for the current goal."""
        goal_actions: dict[str, Callable[[dict[str, Any]], Action]] = {
            "survive": self._action_survive,
            "recover": self._action_recover,
            "escape": self._action_escape,
            "level_up": self._action_level_up,
            "get_stronger": self._action_get_stronger,
            "farm_zenni": self._action_farm_zenni,
            "learn_skills": self._action_learn_skills,
            "pvp": self._action_pvp,
            "social": self._action_social,
            "explore": self._action_explore,
        }

        action_fn = goal_actions.get(goal, self._action_explore)
        return action_fn(state)

    def _action_survive(self, state: dict[str, Any]) -> Action:
        health_pct = state.get("health_pct", 1.0)
        if health_pct < 0.2:
            return Action("flee", {"reason": "critical_health"}, priority=95, reasoning="Health critical — fleeing", source="rule")
        return Action("rest", {"duration": 10.0}, priority=90, reasoning="Recovering health", source="rule")

    def _action_recover(self, state: dict[str, Any]) -> Action:
        return Action("rest", {"duration": 5.0}, priority=85, reasoning="Healing", source="rule")

    def _action_escape(self, state: dict[str, Any]) -> Action:
        return Action("flee", {"reason": "losing_combat"}, priority=88, reasoning="Escaping combat", source="rule")

    def _action_level_up(self, state: dict[str, Any]) -> Action:
        tier = state.get("tier", 1)
        if tier >= 15:
            return Action("train", {"type": "intense"}, priority=70, reasoning="Intense training for tier up", source="rule")
        return Action("train", {"type": "basic"}, priority=70, reasoning="Training to level up", source="rule")

    def _action_get_stronger(self, state: dict[str, Any]) -> Action:
        bp = state.get("bp", 0)
        if bp > 100000:
            return Action("train", {"type": "zenkai"}, priority=65, reasoning="Zenkai training for BP", source="rule")
        return Action("train", {"type": "shadow_spar"}, priority=60, reasoning="Shadow spar for BP", source="rule")

    def _action_farm_zenni(self, state: dict[str, Any]) -> Action:
        return Action("combat", {"target": "weak_mob", "abilities": ["basic_attack"]}, priority=55, reasoning="Farming zenni from mobs", source="rule")

    def _action_learn_skills(self, state: dict[str, Any]) -> Action:
        return Action("interact", {"target": "skill_npc", "interaction": "talk"}, priority=50, reasoning="Learning new skills", source="rule")

    def _action_pvp(self, state: dict[str, Any]) -> Action:
        nearby = state.get("nearby_entities", [])
        target = None
        for e in nearby:
            if isinstance(e, dict) and e.get("type") == "player":
                their_bp = e.get("bp", 0)
                my_bp = state.get("bp", 0)
                if their_bp < my_bp * 1.2:  # Target weaker or similar players
                    target = e.get("name")
                    break
        if target:
            return Action("combat", {"target": target}, priority=45, reasoning=f"PvP against {target}", source="rule")
        return Action("explore", {}, priority=30, reasoning="Looking for PvP targets", source="rule")

    def _action_social(self, state: dict[str, Any]) -> Action:
        nearby = state.get("nearby_entities", [])
        for e in nearby:
            if isinstance(e, dict) and e.get("type") == "player":
                name = e.get("name", "")
                if not self.memory.get_player_memory(name):
                    return Action("social", {"interaction": "greet", "target": name}, priority=25, reasoning=f"Greeting {name}", source="rule")
        return Action("chat", {"message": "sup"}, priority=20, reasoning="Social chat", source="rule")

    def _action_explore(self, state: dict[str, Any]) -> Action:
        return Action("explore", {}, priority=15, reasoning="Exploring", source="rule")

    # -- internal: LLM consultation -------------------------------------------

    def _consult_llm(self, state: dict[str, Any]) -> Action | None:
        """Consult the LLM strategist for a decision."""
        if self.llm_strategist is None:
            return None

        try:
            result = self.llm_strategist.get_strategy(state, history=[])
            if result is None:
                return None

            action_type = getattr(result, "action", "idle")
            params = getattr(result, "params", {})
            priority = getattr(result, "priority", 50)
            reasoning = getattr(result, "reasoning", "LLM decision")

            return Action(
                type_=action_type if action_type in {
                    "move", "combat", "train", "interact", "transform",
                    "flee", "menu", "idle", "chat", "social", "explore", "rest",
                } else "idle",
                params=params if isinstance(params, dict) else {},
                priority=priority,
                reasoning=reasoning,
                source="llm",
            )
        except Exception as exc:
            logger.debug("LLM consultation error: %s", exc)
            return None

    # -- internal: utilities --------------------------------------------------

    def _classify_situation(self, state: dict[str, Any]) -> str:
        """Classify the current situation for strategy lookup."""
        health_pct = state.get("health_pct", 1.0)
        combat = state.get("combat_active", False)
        tier = state.get("tier", 1)

        if health_pct < 0.3:
            return "critical_health"
        if combat and health_pct < 0.5:
            return "combat_low_health"
        if combat:
            return "in_combat"
        if tier < 10:
            return "early_game"
        if tier < 25:
            return "mid_game"
        return "late_game"

    def _send_command(self, command: str) -> None:
        """Send a command via the input controller."""
        try:
            if hasattr(self.input_controller, "send"):
                self.input_controller.send(command)
            elif hasattr(self.input_controller, "send_command"):
                self.input_controller.send_command(command)
        except Exception as exc:
            logger.debug("Command send error: %s", exc)

    def _send_chat(self, message: str) -> None:
        """Send a chat message via the input controller."""
        try:
            if hasattr(self.input_controller, "chat"):
                self.input_controller.chat(message)
            elif hasattr(self.input_controller, "send_chat"):
                self.input_controller.send_chat(message)
            else:
                self._send_command(f"say {message}")
        except Exception as exc:
            logger.debug("Chat send error: %s", exc)

    def __repr__(self) -> str:
        return (
            f"AutonomousAgent(running={self.running}, "
            f"loops={self._loop_count}, goal={self._current_goal})"
        )
