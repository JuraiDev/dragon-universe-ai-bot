"""
Behavior Tree implementation for complex decision making in Dragon Universe.

Provides a full behaviour tree framework with composite nodes (Selector,
Sequence, Parallel), decorators (Inverter, Repeater, Timeout), and leaf
nodes (Action, Condition). Includes pre-built behaviour trees for common
DU scenarios: combat, training, survival, and social interaction.

Node Types:
    - Selector: Try children until one succeeds (OR logic).
    - Sequence: Execute children until one fails (AND logic).
    - Parallel: Execute all children simultaneously.
    - Inverter: Invert the child's result.
    - Repeater: Repeat child N times or indefinitely.
    - Timeout: Fail child if it exceeds a time limit.
    - Action: Leaf node that performs an action.
    - Condition: Leaf node that checks a condition.

Example::

    from ai_agent.behavior_tree import BehaviorTree, DUBehaviorTrees, Status

    tree = DUBehaviorTrees.combat_tree()
    status = tree.tick(context={"health_pct": 0.8, "enemy_nearby": True})
    assert status == Status.SUCCESS
"""

from __future__ import annotations

import logging
import threading
import time
from abc import ABC, abstractmethod
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.logger import get_logger

logger = get_logger("ai_agent.behavior_tree")


# ---------------------------------------------------------------------------
# Status enum
# ---------------------------------------------------------------------------


class Status(Enum):
    """Behaviour tree node execution status."""

    SUCCESS = "success"
    FAILURE = "failure"
    RUNNING = "running"


# ---------------------------------------------------------------------------
# BTNode (abstract base)
# ---------------------------------------------------------------------------


class BTNode(ABC):
    """Abstract base class for all behaviour tree nodes.

    All nodes implement the tick() method, which is called every
    frame/update to evaluate the node and return a Status.

    Attributes:
        name: Human-readable node name for debugging.
    """

    def __init__(self, name: str = "") -> None:
        self.name = name or self.__class__.__name__

    @abstractmethod
    def tick(self, context: dict[str, Any]) -> Status:
        """Evaluate this node and return its status.

        Args:
            context: Shared context dictionary containing game state,
                memory, and other data needed by nodes.

        Returns:
            Status.SUCCESS, Status.FAILURE, or Status.RUNNING.
        """

    def reset(self) -> None:
        """Reset any internal state. Override in subclasses if needed."""
        pass

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(name='{self.name}')"


# ---------------------------------------------------------------------------
# Composite Nodes
# ---------------------------------------------------------------------------


class Selector(BTNode):
    """Selector node — tries children until one succeeds (OR logic).

    Executes children in order. Returns SUCCESS on the first child
    that succeeds. If all children fail, returns FAILURE.

    Example::

        Selector("AttackOrFlee", [
            Condition("CanWin", lambda ctx: ctx["health_pct"] > 0.5),
            Action("Flee", lambda ctx: print("Fleeing!")),
        ])
    """

    def __init__(self, name: str, children: list[BTNode]) -> None:
        super().__init__(name)
        self.children = children
        self._current_index: int = 0

    def tick(self, context: dict[str, Any]) -> Status:
        while self._current_index < len(self.children):
            child = self.children[self._current_index]
            status = child.tick(context)

            if status == Status.SUCCESS:
                self._current_index = 0
                return Status.SUCCESS
            elif status == Status.RUNNING:
                return Status.RUNNING
            else:
                self._current_index += 1

        self._current_index = 0
        return Status.FAILURE

    def reset(self) -> None:
        self._current_index = 0
        for child in self.children:
            child.reset()


class Sequence(BTNode):
    """Sequence node — executes children until one fails (AND logic).

    Executes children in order. Returns FAILURE on the first child
    that fails. If all children succeed, returns SUCCESS.

    Example::

        Sequence("HealSequence", [
            Condition("IsInjured", lambda ctx: ctx["health_pct"] < 0.5),
            Action("UseHeal", lambda ctx: print("Healing")),
            Action("Rest", lambda ctx: time.sleep(2)),
        ])
    """

    def __init__(self, name: str, children: list[BTNode]) -> None:
        super().__init__(name)
        self.children = children
        self._current_index: int = 0

    def tick(self, context: dict[str, Any]) -> Status:
        while self._current_index < len(self.children):
            child = self.children[self._current_index]
            status = child.tick(context)

            if status == Status.FAILURE:
                self._current_index = 0
                return Status.FAILURE
            elif status == Status.RUNNING:
                return Status.RUNNING
            else:
                self._current_index += 1

        self._current_index = 0
        return Status.SUCCESS

    def reset(self) -> None:
        self._current_index = 0
        for child in self.children:
            child.reset()


class Parallel(BTNode):
    """Parallel node — executes all children simultaneously.

    All children are ticked every frame. Succeeds when the required
    number of children succeed (default: all). Fails when enough
    children fail that success is impossible.

    Args:
        name: Node name.
        children: Child nodes to execute in parallel.
        success_threshold: How many children must succeed (default: all).
        failure_threshold: How many children can fail before failing (default: 1).
    """

    def __init__(
        self,
        name: str,
        children: list[BTNode],
        success_threshold: int | None = None,
        failure_threshold: int = 1,
    ) -> None:
        super().__init__(name)
        self.children = children
        self.success_threshold = success_threshold or len(children)
        self.failure_threshold = failure_threshold

    def tick(self, context: dict[str, Any]) -> Status:
        success_count = 0
        failure_count = 0
        running = False

        for child in self.children:
            status = child.tick(context)
            if status == Status.SUCCESS:
                success_count += 1
            elif status == Status.FAILURE:
                failure_count += 1
            elif status == Status.RUNNING:
                running = True

        if success_count >= self.success_threshold:
            return Status.SUCCESS
        if failure_count >= self.failure_threshold:
            return Status.FAILURE
        if running:
            return Status.RUNNING
        return Status.FAILURE

    def reset(self) -> None:
        for child in self.children:
            child.reset()


# ---------------------------------------------------------------------------
# Decorator Nodes
# ---------------------------------------------------------------------------


class Inverter(BTNode):
    """Inverter decorator — inverts the child's result.

    SUCCESS becomes FAILURE, FAILURE becomes SUCCESS.
    RUNNING passes through unchanged.
    """

    def __init__(self, name: str, child: BTNode) -> None:
        super().__init__(name)
        self.child = child

    def tick(self, context: dict[str, Any]) -> Status:
        status = self.child.tick(context)
        if status == Status.SUCCESS:
            return Status.FAILURE
        elif status == Status.FAILURE:
            return Status.SUCCESS
        return status

    def reset(self) -> None:
        self.child.reset()


class Repeater(BTNode):
    """Repeater decorator — repeats the child N times or indefinitely.

    Args:
        name: Node name.
        child: The child node to repeat.
        count: Number of times to repeat (None = infinite).
        stop_on_failure: If True, stop repeating on first failure.
    """

    def __init__(
        self,
        name: str,
        child: BTNode,
        count: int | None = None,
        stop_on_failure: bool = False,
    ) -> None:
        super().__init__(name)
        self.child = child
        self.count = count
        self.stop_on_failure = stop_on_failure
        self._current_count: int = 0

    def tick(self, context: dict[str, Any]) -> Status:
        if self.count is not None and self._current_count >= self.count:
            self._current_count = 0
            return Status.SUCCESS

        status = self.child.tick(context)

        if status == Status.SUCCESS:
            self._current_count += 1
            if self.count is not None and self._current_count >= self.count:
                self._current_count = 0
                return Status.SUCCESS
            return Status.RUNNING
        elif status == Status.FAILURE:
            if self.stop_on_failure:
                self._current_count = 0
                return Status.FAILURE
            self._current_count += 1
            if self.count is not None and self._current_count >= self.count:
                self._current_count = 0
                return Status.SUCCESS
            return Status.RUNNING
        else:
            return Status.RUNNING

    def reset(self) -> None:
        self._current_count = 0
        self.child.reset()


class Timeout(BTNode):
    """Timeout decorator — fails the child if it exceeds a time limit.

    Args:
        name: Node name.
        child: The child node to time-limit.
        timeout_seconds: Maximum time allowed for the child to complete.
    """

    def __init__(self, name: str, child: BTNode, timeout_seconds: float) -> None:
        super().__init__(name)
        self.child = child
        self.timeout_seconds = timeout_seconds
        self._start_time: float = 0.0
        self._started: bool = False

    def tick(self, context: dict[str, Any]) -> Status:
        if not self._started:
            self._start_time = time.time()
            self._started = True

        elapsed = time.time() - self._start_time
        if elapsed >= self.timeout_seconds:
            self._started = False
            logger.debug("Timeout '%s' exceeded (%.1fs)", self.name, self.timeout_seconds)
            return Status.FAILURE

        status = self.child.tick(context)
        if status in (Status.SUCCESS, Status.FAILURE):
            self._started = False
        return status

    def reset(self) -> None:
        self._started = False
        self.child.reset()


class Cooldown(BTNode):
    """Cooldown decorator — prevents child from running too frequently.

    Fails if the cooldown period has not elapsed since the last
    successful execution.

    Args:
        name: Node name.
        child: The child node to cool down.
        cooldown_seconds: Minimum time between successful executions.
    """

    def __init__(self, name: str, child: BTNode, cooldown_seconds: float) -> None:
        super().__init__(name)
        self.child = child
        self.cooldown_seconds = cooldown_seconds
        self._last_success_time: float = 0.0

    def tick(self, context: dict[str, Any]) -> Status:
        elapsed = time.time() - self._last_success_time
        if elapsed < self.cooldown_seconds:
            return Status.FAILURE

        status = self.child.tick(context)
        if status == Status.SUCCESS:
            self._last_success_time = time.time()
        return status

    def reset(self) -> None:
        self._last_success_time = 0.0
        self.child.reset()


# ---------------------------------------------------------------------------
# Leaf Nodes
# ---------------------------------------------------------------------------


class Action(BTNode):
    """Action leaf node — performs an action.

    Args:
        name: Node name.
        action: Callable that receives the context dict and returns
            a Status, or None (assumed SUCCESS).
    """

    def __init__(self, name: str, action: Callable[[dict[str, Any]], Status | None]) -> None:
        super().__init__(name)
        self.action = action
        self._is_running: bool = False

    def tick(self, context: dict[str, Any]) -> Status:
        try:
            result = self.action(context)
            if isinstance(result, Status):
                return result
            return Status.SUCCESS
        except Exception as exc:
            logger.debug("Action '%s' error: %s", self.name, exc)
            return Status.FAILURE

    def reset(self) -> None:
        self._is_running = False


class Condition(BTNode):
    """Condition leaf node — checks a condition.

    Args:
        name: Node name.
        condition: Callable that receives the context dict and returns
            True (SUCCESS) or False (FAILURE).
    """

    def __init__(self, name: str, condition: Callable[[dict[str, Any]], bool]) -> None:
        super().__init__(name)
        self.condition = condition

    def tick(self, context: dict[str, Any]) -> Status:
        try:
            result = self.condition(context)
            return Status.SUCCESS if result else Status.FAILURE
        except Exception as exc:
            logger.debug("Condition '%s' error: %s", self.name, exc)
            return Status.FAILURE


class Delay(BTNode):
    """Delay leaf node — waits for a specified duration.

    Returns RUNNING until the delay elapses, then SUCCESS.

    Args:
        name: Node name.
        seconds: Duration to wait.
    """

    def __init__(self, name: str, seconds: float) -> None:
        super().__init__(name)
        self.seconds = seconds
        self._start_time: float = 0.0
        self._started: bool = False

    def tick(self, context: dict[str, Any]) -> Status:
        if not self._started:
            self._start_time = time.time()
            self._started = True

        elapsed = time.time() - self._start_time
        if elapsed >= self.seconds:
            self._started = False
            return Status.SUCCESS
        return Status.RUNNING

    def reset(self) -> None:
        self._started = False


# ---------------------------------------------------------------------------
# BehaviorTree
# ---------------------------------------------------------------------------


class BehaviorTree:
    """Behaviour tree container with a root node.

    Provides the main tick() entry point and tree-level utilities
    like reset and status inspection.

    Args:
        root: The root BTNode of the tree.
        name: Optional tree name for identification.

    Example::

        tree = BehaviorTree(root_node, name="CombatTree")
        status = tree.tick(game_context)
    """

    def __init__(self, root: BTNode, name: str = "BehaviorTree") -> None:
        self.root = root
        self.name = name
        self._tick_count: int = 0
        self._success_count: int = 0
        self._failure_count: int = 0
        self._running_count: int = 0

    def tick(self, context: dict[str, Any]) -> Status:
        """Tick the behaviour tree and return the root status.

        Args:
            context: Shared context dictionary.

        Returns:
            Status from the root node.
        """
        status = self.root.tick(context)
        self._tick_count += 1

        if status == Status.SUCCESS:
            self._success_count += 1
        elif status == Status.FAILURE:
            self._failure_count += 1
        else:
            self._running_count += 1

        return status

    def reset(self) -> None:
        """Reset the entire tree."""
        self.root.reset()

    def get_stats(self) -> dict[str, Any]:
        """Get tree execution statistics."""
        total = self._tick_count
        return {
            "name": self.name,
            "total_ticks": self._tick_count,
            "successes": self._success_count,
            "failures": self._failure_count,
            "running": self._running_count,
            "success_rate": round(self._success_count / total, 3) if total > 0 else 0,
        }

    def __repr__(self) -> str:
        return f"BehaviorTree(name='{self.name}', root={self.root.name})"


# ---------------------------------------------------------------------------
# DUBehaviorTrees — pre-built trees for Dragon Universe
# ---------------------------------------------------------------------------


class DUBehaviorTrees:
    """Pre-built behaviour trees for common Dragon Universe scenarios.

    Provides factory methods for creating behaviour trees tailored to
    DU gameplay: combat, training, survival, and social interaction.

    Example::

        combat_bt = DUBehaviorTrees.combat_tree()
        status = combat_bt.tick(game_context)
    """

    @staticmethod
    def combat_tree() -> BehaviorTree:
        """Combat behaviour tree: assess -> target -> attack -> evaluate.

        Logic:
        1. Check if in combat and health is OK
        2. Find best target
        3. Attack with optimal abilities
        4. Evaluate outcome and adapt
        """
        root = Selector("CombatRoot", [
            # Branch 1: Emergency — low health, flee
            Sequence("EmergencyFlee", [
                Condition("HealthCritical", lambda ctx: ctx.get("health_pct", 1.0) < 0.25),
                Action("Flee", lambda ctx: logger.debug("Fleeing — critical health") or Status.SUCCESS),
            ]),
            # Branch 2: In combat — fight
            Sequence("FightSequence", [
                Condition("InCombat", lambda ctx: ctx.get("combat_active", False)),
                Condition("HealthOK", lambda ctx: ctx.get("health_pct", 1.0) > 0.3),
                Selector("TargetSelect", [
                    # Try to target the weakest enemy first
                    Sequence("TargetWeakest", [
                        Condition("HasWeakestTarget", lambda ctx: any(
                            e.get("health_pct", 1.0) < 0.5
                            for e in ctx.get("nearby_entities", [])
                            if isinstance(e, dict) and e.get("type") == "enemy"
                        )),
                        Action("TargetWeakest", lambda ctx: logger.debug("Targeting weakest enemy") or Status.SUCCESS),
                    ]),
                    # Fallback: target closest
                    Action("TargetClosest", lambda ctx: logger.debug("Targeting closest enemy") or Status.SUCCESS),
                ]),
                Selector("AttackPattern", [
                    # Use ultimate if available and health is good
                    Sequence("UltimateAttack", [
                        Condition("UltimateReady", lambda ctx: ctx.get("ultimate_ready", False)),
                        Condition("HealthHigh", lambda ctx: ctx.get("health_pct", 1.0) > 0.7),
                        Action("UseUltimate", lambda ctx: logger.debug("Using ultimate ability") or Status.SUCCESS),
                    ]),
                    # Regular combo attack
                    Sequence("ComboAttack", [
                        Condition("ComboReady", lambda ctx: ctx.get("combo_ready", False)),
                        Action("UseCombo", lambda ctx: logger.debug("Using combo attack") or Status.SUCCESS),
                    ]),
                    # Basic attack
                    Action("BasicAttack", lambda ctx: logger.debug("Basic attack") or Status.SUCCESS),
                ]),
                # Evaluate and adapt
                Action("EvaluateCombat", lambda ctx: logger.debug("Evaluating combat outcome") or Status.SUCCESS),
            ]),
            # Branch 3: Not in combat — engage if appropriate
            Sequence("EngageSequence", [
                Condition("EnemyNearby", lambda ctx: any(
                    e.get("type") == "enemy"
                    for e in ctx.get("nearby_entities", [])
                    if isinstance(e, dict)
                )),
                Condition("HealthOK", lambda ctx: ctx.get("health_pct", 1.0) > 0.5),
                Action("EngageEnemy", lambda ctx: logger.debug("Engaging nearby enemy") or Status.SUCCESS),
            ]),
            # Default: no combat action needed
            Action("NoCombatAction", lambda ctx: Status.SUCCESS),
        ])

        return BehaviorTree(root, name="CombatTree")

    @staticmethod
    def training_tree() -> BehaviorTree:
        """Training behaviour tree: find spot -> train -> check progress -> adapt.

        Logic:
        1. Find optimal training location
        2. Begin training with appropriate intensity
        3. Monitor progress and health
        4. Adapt training method based on results
        """
        root = Sequence("TrainingRoot", [
            Selector("FindTrainingSpot", [
                # Already at good spot
                Condition("AtTrainingSpot", lambda ctx: ctx.get("at_training_spot", False)),
                # Move to optimal spot
                Sequence("MoveToSpot", [
                    Action("FindOptimalSpot", lambda ctx: logger.debug("Finding optimal training spot") or Status.SUCCESS),
                    Action("MoveToSpot", lambda ctx: logger.debug("Moving to training spot") or Status.SUCCESS),
                ]),
            ]),
            # Training loop with health monitoring
            Repeater("TrainingLoop",
                Sequence("TrainAndMonitor", [
                    Selector("SelectTraining", [
                        # High tier + zenkai available
                        Sequence("ZenkaiTraining", [
                            Condition("ZenkaiAvailable", lambda ctx: ctx.get("zenkai_ready", False)),
                            Condition("HighTier", lambda ctx: ctx.get("tier", 1) >= 20),
                            Action("ZenkaiTrain", lambda ctx: logger.debug("Zenka training") or Status.SUCCESS),
                        ]),
                        # Time chamber
                        Sequence("TimeChamber", [
                            Condition("InTimeChamber", lambda ctx: "chamber" in ctx.get("area_name", "").lower()),
                            Action("ChamberTrain", lambda ctx: logger.debug("Time chamber training") or Status.SUCCESS),
                        ]),
                        # Shadow spar
                        Sequence("ShadowSpar", [
                            Condition("CanShadowSpar", lambda ctx: ctx.get("tier", 1) >= 8),
                            Action("ShadowSparTrain", lambda ctx: logger.debug("Shadow sparring") or Status.SUCCESS),
                        ]),
                        # Default basic training
                        Action("BasicTrain", lambda ctx: logger.debug("Basic training") or Status.SUCCESS),
                    ]),
                    # Health check during training
                    Selector("HealthCheck", [
                        # Health OK — continue
                        Condition("HealthOK", lambda ctx: ctx.get("health_pct", 1.0) > 0.3),
                        # Low health — rest
                        Sequence("RestSequence", [
                            Action("StopTraining", lambda ctx: logger.debug("Stopping training to heal") or Status.SUCCESS),
                            Action("Rest", lambda ctx: logger.debug("Resting to recover") or Status.SUCCESS),
                            Delay("RestDelay", 5.0),
                        ]),
                    ]),
                    # Check progress
                    Action("CheckProgress", lambda ctx: logger.debug("Checking training progress") or Status.SUCCESS),
                ]),
                count=None,  # Repeat indefinitely
            ),
        ])

        return BehaviorTree(root, name="TrainingTree")

    @staticmethod
    def survival_tree() -> BehaviorTree:
        """Survival behaviour tree: check health -> flee if low -> find safe spot -> heal.

        Logic:
        1. Monitor health continuously
        2. Flee if health drops below threshold
        3. Find a safe location
        4. Heal to full before resuming
        """
        root = Selector("SurvivalRoot", [
            # Branch 1: Critical — must flee NOW
            Sequence("CriticalSurvival", [
                Condition("HealthCritical", lambda ctx: ctx.get("health_pct", 1.0) < 0.2),
                Action("EmergencyFlee", lambda ctx: logger.debug("EMERGENCY FLEE") or Status.SUCCESS),
                Action("FindSafeSpot", lambda ctx: logger.debug("Finding safe spot") or Status.SUCCESS),
                Action("Hide", lambda ctx: logger.debug("Hiding") or Status.SUCCESS),
                Repeater("HealLoop",
                    Sequence("HealSequence", [
                        Action("Heal", lambda ctx: logger.debug("Healing") or Status.SUCCESS),
                        Condition("HealthFull", lambda ctx: ctx.get("health_pct", 1.0) >= 0.95),
                    ]),
                    count=20,
                    stop_on_failure=False,
                ),
            ]),
            # Branch 2: Low health — preemptive action
            Sequence("LowHealthSurvival", [
                Condition("HealthLow", lambda ctx: 0.2 <= ctx.get("health_pct", 1.0) < 0.4),
                Selector("LowHealthResponse", [
                    # Try to heal in place if safe
                    Sequence("HealInPlace", [
                        Condition("IsSafe", lambda ctx: not ctx.get("combat_active", False)),
                        Action("Rest", lambda ctx: logger.debug("Resting to heal") or Status.SUCCESS),
                        Delay("HealDelay", 3.0),
                    ]),
                    # Otherwise retreat
                    Sequence("Retreat", [
                        Action("Retreat", lambda ctx: logger.debug("Retreating to safety") or Status.SUCCESS),
                        Action("Rest", lambda ctx: logger.debug("Resting after retreat") or Status.SUCCESS),
                    ]),
                ]),
            ]),
            # Branch 3: Moderate health — prepare for danger
            Sequence("ModerateHealth", [
                Condition("HealthModerate", lambda ctx: 0.4 <= ctx.get("health_pct", 1.0) < 0.7),
                Condition("ThreatNearby", lambda ctx: any(
                    e.get("type") == "enemy" and e.get("distance", 999) < 5
                    for e in ctx.get("nearby_entities", [])
                    if isinstance(e, dict)
                )),
                Action("PrepareForCombat", lambda ctx: logger.debug("Preparing for potential combat") or Status.SUCCESS),
            ]),
            # Default: all clear
            Action("AllClear", lambda ctx: Status.SUCCESS),
        ])

        return BehaviorTree(root, name="SurvivalTree")

    @staticmethod
    def social_tree() -> BehaviorTree:
        """Social behaviour tree: read chat -> respond if needed -> avoid attention.

        Logic:
        1. Monitor chat for messages directed at us
        2. Respond appropriately to avoid suspicion
        3. Send occasional believable messages
        4. Avoid drawing too much attention
        """
        root = Selector("SocialRoot", [
            # Branch 1: Respond to direct accusations
            Sequence("HandleAccusation", [
                Condition("AccusationDetected", lambda ctx: any(
                    word in msg.lower()
                    for msg in ctx.get("chat_messages", [])
                    for word in ("bot", "macro", "script", "cheater")
                )),
                Action("DeflectAccusation", lambda ctx: logger.debug("Deflecting bot accusation") or Status.SUCCESS),
            ]),
            # Branch 2: Respond to direct messages/questions
            Sequence("HandleDirectMessage", [
                Condition("DirectMessage", lambda ctx: any(
                    "?" in msg or ctx.get("player_name", "").lower() in msg.lower()
                    for msg in ctx.get("chat_messages", [])
                )),
                Cooldown("ResponseCooldown",
                    Action("RespondToChat", lambda ctx: logger.debug("Responding to chat") or Status.SUCCESS),
                    cooldown_seconds=10.0,
                ),
            ]),
            # Branch 3: Send occasional chat
            Sequence("OccasionalChat", [
                Condition("ChatCooldownReady", lambda ctx: ctx.get("chat_cooldown_ready", False)),
                Condition("RandomChatChance", lambda ctx: random.random() < 0.05),
                Action("SendBelievableChat", lambda ctx: logger.debug("Sending believable chat") or Status.SUCCESS),
            ]),
            # Branch 4: Acknowledge greetings
            Sequence("HandleGreeting", [
                Condition("GreetingDetected", lambda ctx: any(
                    any(greet in msg.lower() for greet in ("hi ", "hey ", "hello ", "sup ", "yo "))
                    for msg in ctx.get("chat_messages", [])
                )),
                Cooldown("GreetingCooldown",
                    Action("ReturnGreeting", lambda ctx: logger.debug("Returning greeting") or Status.SUCCESS),
                    cooldown_seconds=30.0,
                ),
            ]),
            # Default: no social action
            Action("NoSocialAction", lambda ctx: Status.SUCCESS),
        ])

        return BehaviorTree(root, name="SocialTree")

    @staticmethod
    def exploration_tree() -> BehaviorTree:
        """Exploration behaviour tree: scout -> loot -> map -> return.

        Logic:
        1. Scout nearby areas for points of interest
        2. Collect any loot or resources
        3. Map new locations
        4. Return to known safe area
        """
        root = Sequence("ExplorationRoot", [
            Selector("ExploreDirection", [
                # Go toward known point of interest
                Sequence("GoToPOI", [
                    Condition("KnownPOI", lambda ctx: bool(ctx.get("known_poi", []))),
                    Action("MoveToPOI", lambda ctx: logger.debug("Moving toward point of interest") or Status.SUCCESS),
                ]),
                # Random exploration
                Sequence("RandomExplore", [
                    Action("PickRandomDirection", lambda ctx: logger.debug("Picking random direction") or Status.SUCCESS),
                    Action("MoveRandom", lambda ctx: logger.debug("Moving in random direction") or Status.SUCCESS),
                ]),
            ]),
            # Check for loot
            Selector("LootCheck", [
                Condition("NoLootNearby", lambda ctx: not any(
                    e.get("type") == "loot"
                    for e in ctx.get("nearby_entities", [])
                    if isinstance(e, dict)
                )),
                Sequence("LootSequence", [
                    Action("MoveToLoot", lambda ctx: logger.debug("Moving to loot") or Status.SUCCESS),
                    Action("CollectLoot", lambda ctx: logger.debug("Collecting loot") or Status.SUCCESS),
                ]),
            ]),
            # Map location
            Action("MapLocation", lambda ctx: logger.debug("Mapping current location") or Status.SUCCESS),
            # Safety check — return if danger
            Selector("SafetyCheck", [
                Condition("IsSafe", lambda ctx: not any(
                    e.get("type") == "enemy" and e.get("distance", 999) < 10
                    for e in ctx.get("nearby_entities", [])
                    if isinstance(e, dict)
                )),
                Action("ReturnToSafeZone", lambda ctx: logger.debug("Returning to safe zone") or Status.SUCCESS),
            ]),
        ])

        return BehaviorTree(root, name="ExplorationTree")

    @staticmethod
    def master_tree() -> BehaviorTree:
        """Master behaviour tree combining all sub-trees with priority.

        Priority order:
        1. Survival (highest)
        2. Combat
        3. Training
        4. Social
        5. Exploration (lowest)
        """
        survival = DUBehaviorTrees.survival_tree()
        combat = DUBehaviorTrees.combat_tree()
        training = DUBehaviorTrees.training_tree()
        social = DUBehaviorTrees.social_tree()
        exploration = DUBehaviorTrees.exploration_tree()

        root = Selector("MasterRoot", [
            # Priority 1: Survival always comes first
            Action("SurvivalBT", lambda ctx: survival.tick(ctx)),
            # Priority 2: Combat if engaged
            Sequence("CombatPriority", [
                Condition("InCombatOrEnemyNear", lambda ctx:
                    ctx.get("combat_active", False) or any(
                        e.get("type") == "enemy" and e.get("distance", 999) < 8
                        for e in ctx.get("nearby_entities", [])
                        if isinstance(e, dict)
                    )
                ),
                Action("CombatBT", lambda ctx: combat.tick(ctx)),
            ]),
            # Priority 3: Training
            Sequence("TrainingPriority", [
                Condition("ShouldTrain", lambda ctx: ctx.get("health_pct", 1.0) > 0.5),
                Action("TrainingBT", lambda ctx: training.tick(ctx)),
            ]),
            # Priority 4: Social
            Action("SocialBT", lambda ctx: social.tick(ctx)),
            # Priority 5: Exploration
            Action("ExplorationBT", lambda ctx: exploration.tick(ctx)),
        ])

        return BehaviorTree(root, name="MasterTree")

    @staticmethod
    def get_all_tree_names() -> list[str]:
        """Return a list of all available pre-built tree names."""
        return ["combat", "training", "survival", "social", "exploration", "master"]

    @staticmethod
    def get_tree(name: str) -> BehaviorTree:
        """Get a pre-built tree by name.

        Args:
            name: One of "combat", "training", "survival", "social",
                "exploration", "master".

        Returns:
            A BehaviourTree instance.

        Raises:
            ValueError: If the tree name is not recognised.
        """
        trees: dict[str, Callable[[], BehaviorTree]] = {
            "combat": DUBehaviorTrees.combat_tree,
            "training": DUBehaviorTrees.training_tree,
            "survival": DUBehaviorTrees.survival_tree,
            "social": DUBehaviorTrees.social_tree,
            "exploration": DUBehaviorTrees.exploration_tree,
            "master": DUBehaviorTrees.master_tree,
        }
        factory = trees.get(name)
        if factory is None:
            raise ValueError(f"Unknown tree '{name}' — available: {list(trees.keys())}")
        return factory()
