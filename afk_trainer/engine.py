"""
AFK Training Engine for Dragon Universe AI Automation System.

Complete AFK training system with detection evasion, intelligent route
planning, death/disconnect recovery, and session statistics. Supports
multiple training methods: auto, leech, time_chamber, shadow_spar,
meditation, and train.

Example::

    engine = AFKEngine(controller, extractor, knowledge_db, anti_ban)
    engine.start_afk_training(method="auto", duration_hours=8.0)
    time.sleep(3600 * 8)
    stats = engine.get_session_stats()
    engine.stop_afk_training()
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import threading
import time
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.logger import get_logger

logger = get_logger("afk_trainer.engine")


# ---------------------------------------------------------------------------
# TrainingMethod enum
# ---------------------------------------------------------------------------


class TrainingMethod(Enum):
    """Available AFK training methods."""

    AUTO = "auto"
    LEECH = "leech"
    TIME_CHAMBER = "time_chamber"
    SHADOW_SPAR = "shadow_spar"
    MEDITATION = "meditation"
    TRAIN = "train"


# ---------------------------------------------------------------------------
# TrainingStep dataclass
# ---------------------------------------------------------------------------


@dataclass
class TrainingStep:
    """A single step in a training route.

    Attributes:
        action: The action type — one of "move", "train", "rest",
            "transform", "use_skill".
        params: Action-specific parameters (target, duration, etc.).
        duration: How long this step should run (seconds).
        condition: Optional condition string — skip step if condition not met.
        retry_count: Number of retries on failure.
        on_fail: What to do on failure — "skip", "retry", "abort".
    """

    action: str
    params: dict[str, Any] = field(default_factory=dict)
    duration: float = 60.0
    condition: str | None = None
    retry_count: int = 3
    on_fail: str = "retry"

    def __post_init__(self) -> None:
        valid_actions = {"move", "train", "rest", "transform", "use_skill"}
        if self.action not in valid_actions:
            raise ValueError(f"Invalid action '{self.action}' — must be one of {valid_actions}")
        if self.duration <= 0:
            raise ValueError("duration must be positive")


# ---------------------------------------------------------------------------
# TrainingRoute
# ---------------------------------------------------------------------------


class TrainingRoute:
    """A defined training route composed of sequential steps.

    A route represents a complete AFK training session plan. Each step
    is executed in order with failure handling and condition checking.

    Attributes:
        name: Human-readable route name.
        method: The TrainingMethod this route implements.
        steps: Ordered list of TrainingStep objects.
        description: Optional description of the route.
    """

    def __init__(
        self,
        name: str,
        method: str,
        steps: list[TrainingStep],
        description: str = "",
    ) -> None:
        self.name = name
        self.method = TrainingMethod(method) if method != "auto" else method
        self.steps = steps
        self.description = description or f"{name} route ({len(steps)} steps)"
        self._created_at = time.time()

    # -- public API -----------------------------------------------------------

    def get_total_duration(self) -> float:
        """Return the sum of all step durations in seconds."""
        return sum(s.duration for s in self.steps)

    def get_expected_bp_gain(self, player_state: dict[str, Any]) -> int:
        """Estimate BP gain for a player running this route.

        Uses the player's current BP, tier, and stats to estimate
        how much BP they would gain from completing this route once.

        Args:
            player_state: Dict with keys: bp, tier, training_multiplier.

        Returns:
            Estimated BP gain (int).
        """
        bp = player_state.get("bp", 1000)
        tier = player_state.get("tier", 1)
        mult = player_state.get("training_multiplier", 1.0) or 1.0

        # Base gain scales with BP and tier
        base_gain = int(bp * 0.05 * (1 + tier * 0.1))

        # Method-specific multipliers
        method_multipliers = {
            TrainingMethod.LEECH: 2.5,
            TrainingMethod.TIME_CHAMBER: 3.0,
            TrainingMethod.SHADOW_SPAR: 1.8,
            TrainingMethod.MEDITATION: 1.2,
            TrainingMethod.TRAIN: 1.5,
        }
        method_mult = method_multipliers.get(
            self.method if isinstance(self.method, TrainingMethod) else TrainingMethod.TRAIN, 1.5
        )

        # Duration scaling (longer routes = more gain)
        duration_hours = self.get_total_duration() / 3600.0
        duration_mult = max(0.5, duration_hours)

        return int(base_gain * method_mult * mult * duration_mult)

    def get_step_at(self, index: int) -> TrainingStep | None:
        """Get the step at the given index, or None if out of range."""
        if 0 <= index < len(self.steps):
            return self.steps[index]
        return None

    def validate(self) -> list[str]:
        """Validate the route and return a list of any issues."""
        issues: list[str] = []
        if not self.steps:
            issues.append("Route has no steps")
        for i, step in enumerate(self.steps):
            if step.duration <= 0:
                issues.append(f"Step {i}: invalid duration {step.duration}")
        return issues

    def to_dict(self) -> dict[str, Any]:
        """Serialize route to a dictionary."""
        return {
            "name": self.name,
            "method": self.method.value if isinstance(self.method, TrainingMethod) else self.method,
            "description": self.description,
            "step_count": len(self.steps),
            "total_duration": self.get_total_duration(),
            "total_duration_formatted": self._format_duration(self.get_total_duration()),
            "steps": [
                {
                    "action": s.action,
                    "params": s.params,
                    "duration": s.duration,
                    "condition": s.condition,
                    "retry_count": s.retry_count,
                    "on_fail": s.on_fail,
                }
                for s in self.steps
            ],
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "TrainingRoute":
        """Deserialize a route from a dictionary."""
        steps = [
            TrainingStep(
                action=s["action"],
                params=s.get("params", {}),
                duration=s["duration"],
                condition=s.get("condition"),
                retry_count=s.get("retry_count", 3),
                on_fail=s.get("on_fail", "retry"),
            )
            for s in data.get("steps", [])
        ]
        return TrainingRoute(
            name=data["name"],
            method=data["method"],
            steps=steps,
            description=data.get("description", ""),
        )

    @staticmethod
    def _format_duration(seconds: float) -> str:
        """Format seconds into a human-readable string."""
        if seconds < 60:
            return f"{int(seconds)}s"
        elif seconds < 3600:
            return f"{int(seconds / 60)}m"
        else:
            return f"{seconds / 3600:.1f}h"

    def __repr__(self) -> str:
        return (
            f"TrainingRoute(name='{self.name}', method={self.method}, "
            f"steps={len(self.steps)}, duration={self._format_duration(self.get_total_duration())})"
        )


# ---------------------------------------------------------------------------
# Pre-defined optimal routes
# ---------------------------------------------------------------------------


TRAINING_ROUTES: dict[str, TrainingRoute] = {
    "leech_optimal": TrainingRoute(
        name="leech_optimal",
        method="leech",
        description="Optimal leeching route — stay near a strong player and absorb BP",
        steps=[
            TrainingStep("move", {"target": "strong_player", "follow": True}, duration=30.0),
            TrainingStep("train", {"type": "leech", "intensity": "passive"}, duration=600.0),
            TrainingStep("rest", {"heal": True}, duration=10.0, condition="health_pct < 0.5"),
            TrainingStep("train", {"type": "leech", "intensity": "active"}, duration=300.0),
            TrainingStep("transform", {"form": "highest_available"}, duration=5.0),
            TrainingStep("train", {"type": "leech", "intensity": "passive"}, duration=600.0),
        ],
    ),
    "time_chamber": TrainingRoute(
        name="time_chamber",
        method="time_chamber",
        description="Hyperbolic Time Chamber — maximum BP gain but requires access",
        steps=[
            TrainingStep("move", {"target": "time_chamber_entrance"}, duration=15.0),
            TrainingStep("use_skill", {"skill": "enter_chamber"}, duration=5.0),
            TrainingStep("train", {"type": "intense", "intensity": "maximum"}, duration=1800.0),
            TrainingStep("rest", {"heal": True, "meditate": True}, duration=30.0),
            TrainingStep("transform", {"form": "highest_available"}, duration=5.0),
            TrainingStep("train", {"type": "intense", "intensity": "maximum"}, duration=1800.0),
            TrainingStep("use_skill", {"skill": "exit_chamber"}, duration=5.0),
        ],
    ),
    "shadow_spar": TrainingRoute(
        name="shadow_spar",
        method="shadow_spar",
        description="Shadow sparring — fight your own shadow for steady gains",
        steps=[
            TrainingStep("move", {"target": "shadow_spar_ring"}, duration=10.0),
            TrainingStep("use_skill", {"skill": "summon_shadow"}, duration=5.0),
            TrainingStep("train", {"type": "combat", "intensity": "high"}, duration=300.0),
            TrainingStep("rest", {"heal": True}, duration=15.0, condition="health_pct < 0.3"),
            TrainingStep("transform", {"form": "highest_available"}, duration=3.0),
            TrainingStep("train", {"type": "combat", "intensity": "high"}, duration=300.0),
            TrainingStep("use_skill", {"skill": "dismiss_shadow"}, duration=3.0),
        ],
    ),
    "meditation": TrainingRoute(
        name="meditation",
        method="meditation",
        description="Meditation training — safe, low gains but no risk",
        steps=[
            TrainingStep("move", {"target": "safe_zone"}, duration=10.0),
            TrainingStep("use_skill", {"skill": "meditate"}, duration=5.0),
            TrainingStep("train", {"type": "meditate", "intensity": "steady"}, duration=1200.0),
            TrainingStep("rest", {"stand_up": True}, duration=3.0),
            TrainingStep("transform", {"form": "highest_available"}, duration=3.0),
            TrainingStep("train", {"type": "meditate", "intensity": "steady"}, duration=1200.0),
        ],
    ),
    "beginner": TrainingRoute(
        name="beginner",
        method="train",
        description="Beginner-friendly route with basic training steps",
        steps=[
            TrainingStep("move", {"target": "training_area"}, duration=10.0),
            TrainingStep("train", {"type": "basic", "intensity": "low"}, duration=300.0),
            TrainingStep("rest", {"heal": True}, duration=10.0),
            TrainingStep("train", {"type": "basic", "intensity": "medium"}, duration=300.0),
            TrainingStep("transform", {"form": "ssj"}, duration=3.0, condition="tier >= 10"),
            TrainingStep("train", {"type": "basic", "intensity": "medium"}, duration=300.0),
        ],
    ),
}


# ---------------------------------------------------------------------------
# AFKEngine
# ---------------------------------------------------------------------------


class AFKEngine:
    """Complete AFK training system with detection evasion.

    Manages unattended training sessions including route execution,
    interruption handling, death/disconnect recovery, and statistics
    tracking. Integrates with the anti-ban system for detection evasion.

    Args:
        input_controller: Input controller for sending game commands.
        state_extractor: Game state extractor for reading memory.
        knowledge_db: Knowledge database for game info.
        anti_ban: Anti-ban / evasion system instance.

    Example::

        engine = AFKEngine(controller, extractor, knowledge_db, anti_ban)
        engine.start_afk_training(method="auto", duration_hours=8.0)
        # ... time passes ...
        stats = engine.get_session_stats()
        engine.export_stats("session_001.json")
        engine.stop_afk_training()
    """

    # Method selection thresholds
    _METHOD_TIERS: dict[str, int] = {
        "leech": 15,
        "time_chamber": 20,
        "shadow_spar": 8,
        "meditation": 1,
        "train": 1,
    }

    def __init__(
        self,
        input_controller: Any,
        state_extractor: Any,
        knowledge_db: Any,
        anti_ban: Any,
    ) -> None:
        self.input_controller = input_controller
        self.state_extractor = state_extractor
        self.knowledge_db = knowledge_db
        self.anti_ban = anti_ban

        # Session state
        self.running = False
        self.current_route: TrainingRoute | None = None
        self.current_step_index: int = 0
        self.session_stats: dict[str, Any] = {
            "sessions_completed": 0,
            "total_afk_hours": 0.0,
            "total_bp_gained": 0,
            "deaths": 0,
            "disconnects": 0,
            "interruptions_handled": 0,
            "evasion_count": 0,
            "chat_messages_sent": 0,
            "routes_completed": [],
        }

        # Current session tracking
        self._session_start_time: float = 0.0
        self._session_end_time: float | None = None
        self._session_bp_start: int = 0
        self._session_bp_peak: int = 0
        self._session_current_route_name: str = ""
        self._session_interruptions: list[dict[str, Any]] = []
        self._session_method: str = ""
        self._session_duration_target: float = 0.0
        self._session_loops: int = 0

        # Threading
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()  # Not paused by default

        # Recovery state
        self._death_recovery_active: bool = False
        self._disconnect_recovery_active: bool = False
        self._last_known_location: str = ""
        self._last_known_transform: str = ""

        # Callbacks
        self._on_interruption: Callable[[str, dict], None] | None = None
        self._on_death: Callable[[], None] | None = None
        self._on_disconnect: Callable[[], None] | None = None

        logger.info("AFKEngine initialized")

    # -- public API -----------------------------------------------------------

    def start_afk_training(
        self,
        method: str = "auto",
        duration_hours: float | None = None,
    ) -> None:
        """Start AFK training with the specified method.

        Args:
            method: Training method — "auto", "leech", "time_chamber",
                "shadow_spar", "meditation", or "train".
            duration_hours: How long to train (None = indefinite).

        Raises:
            RuntimeError: If training is already running.
        """
        if self.running:
            raise RuntimeError("AFK training is already running — stop first")

        # Resolve method
        if method == "auto":
            player_state = self._get_player_state_safe()
            method = self.get_optimal_training_method(player_state)
            logger.info("Auto-selected training method: %s", method)

        self._session_method = method
        self._session_duration_target = (duration_hours or 0.0) * 3600.0

        # Get the route
        route_name = self._resolve_route_name(method)
        if route_name not in TRAINING_ROUTES:
            raise ValueError(f"Unknown training method '{method}' — no route defined")

        self.current_route = TRAINING_ROUTES[route_name]
        self._session_current_route_name = route_name

        # Record starting stats
        self._session_start_time = time.time()
        self._session_bp_start = self._get_bp_safe()
        self._session_bp_peak = self._session_bp_start
        self._session_interruptions = []
        self._session_loops = 0

        # Start the training thread
        self.running = True
        self._stop_event.clear()
        self._pause_event.set()
        self._thread = threading.Thread(
            target=self._training_loop,
            name="AFKTraining",
            daemon=True,
        )
        self._thread.start()

        logger.info(
            "AFK training started: method=%s, route=%s, duration=%s",
            method,
            self.current_route.name,
            f"{duration_hours}h" if duration_hours else "indefinite",
        )

    def stop_afk_training(self) -> None:
        """Stop the current AFK training session gracefully."""
        if not self.running:
            logger.debug("AFK training is not running")
            return

        logger.info("Stopping AFK training...")
        self._stop_event.set()
        self.running = False

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=30.0)

        self._session_end_time = time.time()
        self._update_session_stats()
        self.session_stats["sessions_completed"] += 1

        logger.info("AFK training stopped — session saved")

    def pause_afk_training(self) -> None:
        """Pause the training loop (can be resumed)."""
        self._pause_event.clear()
        logger.info("AFK training paused")

    def resume_afk_training(self) -> None:
        """Resume a paused training session."""
        self._pause_event.set()
        logger.info("AFK training resumed")

    def execute_training_route(self, route: TrainingRoute) -> None:
        """Execute a complete training route step by step.

        This is a blocking call that runs the route synchronously.
        For non-blocking execution, use start_afk_training().

        Args:
            route: The TrainingRoute to execute.
        """
        logger.info("Executing route: %s (%d steps)", route.name, len(route.steps))

        for i, step in enumerate(route.steps):
            if self._stop_event.is_set():
                logger.info("Route execution stopped early at step %d", i)
                break

            # Wait if paused
            self._pause_event.wait()

            # Check condition
            if step.condition and not self._evaluate_condition(step.condition):
                logger.debug("Skipping step %d — condition not met: %s", i, step.condition)
                continue

            # Execute step
            success = self._execute_step(step)
            if not success:
                logger.warning("Step %d failed: %s", i, step.action)
                if step.on_fail == "abort":
                    logger.error("Route aborted at step %d", i)
                    break
                elif step.on_fail == "retry":
                    for attempt in range(step.retry_count):
                        logger.debug("Retrying step %d (attempt %d/%d)", i, attempt + 1, step.retry_count)
                        if self._execute_step(step):
                            break
                        time.sleep(1.0)

            self.current_step_index = i

        logger.info("Route execution complete: %s", route.name)

    def get_optimal_training_method(self, game_state: dict[str, Any]) -> str:
        """Determine the best training method from the current game state.

        Evaluates player tier, BP, location, available methods, and
        risk tolerance to select the optimal training method.

        Args:
            game_state: Dict with keys: tier, bp, location, race,
                health_pct, etc.

        Returns:
            Name of the recommended training method.
        """
        tier = game_state.get("tier", 1)
        bp = game_state.get("bp", 0)
        health_pct = game_state.get("health_pct", 1.0)
        location = game_state.get("area_name", "Unknown")

        # Critical health = safe methods only
        if health_pct < 0.3:
            logger.debug("Low health — selecting meditation (safest)")
            return "meditation"

        # High tier + in time chamber = time chamber training
        if tier >= self._METHOD_TIERS["time_chamber"] and "chamber" in location.lower():
            logger.debug("In Time Chamber — selecting time_chamber")
            return "time_chamber"

        # High tier = leech or time chamber
        if tier >= self._METHOD_TIERS["leech"] and bp > 500000:
            # Prefer leech if there are strong players nearby
            nearby = game_state.get("nearby_entities", [])
            strong_nearby = any(
                e.get("bp", 0) > bp * 2 for e in nearby if isinstance(e, dict)
            )
            if strong_nearby:
                logger.debug("Strong players nearby — selecting leech")
                return "leech"

        if tier >= self._METHOD_TIERS["time_chamber"]:
            logger.debug("High tier — selecting time_chamber")
            return "time_chamber"

        # Mid tier = shadow spar
        if tier >= self._METHOD_TIERS["shadow_spar"]:
            logger.debug("Mid tier — selecting shadow_spar")
            return "shadow_spar"

        # Low tier = basic training
        if tier >= 5:
            logger.debug("Low-mid tier — selecting train")
            return "train"

        # Very low tier = meditation (safest)
        logger.debug("Low tier — selecting meditation")
        return "meditation"

    def handle_interruption(self, event: str, data: dict[str, Any]) -> None:
        """Handle an interruption during AFK training.

        Responds appropriately to avoid detection while maintaining
        the appearance of a real player.

        Args:
            event: Type of interruption — "enemy_attack", "pvp_challenge",
                "admin_message", "question", "chat_dm".
            data: Event-specific data (attacker name, message text, etc.).
        """
        logger.info("Handling interruption: %s", event)
        self._session_interruptions.append({
            "event": event,
            "data": data,
            "timestamp": time.time(),
        })
        self.session_stats["interruptions_handled"] += 1

        if event == "enemy_attack":
            self._handle_enemy_attack(data)
        elif event == "pvp_challenge":
            self._handle_pvp_challenge(data)
        elif event == "admin_message":
            self._handle_admin_message(data)
        elif event == "question":
            self._handle_question(data)
        elif event == "chat_dm":
            self._handle_chat_dm(data)
        else:
            logger.warning("Unknown interruption type: %s", event)

        # Fire callback if registered
        if self._on_interruption:
            try:
                self._on_interruption(event, data)
            except Exception as exc:
                logger.debug("Interruption callback error: %s", exc)

    def respond_to_chat(self, message: str, sender: str) -> str | None:
        """Generate a believable response to a chat message.

        Args:
            message: The chat message text.
            sender: Name of the player who sent the message.

        Returns:
            Response text, or None if no response should be sent.
        """
        msg_lower = message.lower()

        # Name ping detection
        my_name = self._get_my_name_safe()
        if my_name and my_name.lower() in msg_lower:
            responses = [
                f"yeah {sender}?",
                f"whats up {sender}",
                f"yo {sender}",
                f"sup {sender}",
            ]
            return random.choice(responses)

        # AFK accusation
        if any(w in msg_lower for w in ("bot", "afk", "macro", "script")):
            excuses = [
                "nah just watching netflix while training lol",
                "i have a macro for training, not a bot",
                "my little brother is playing",
                "just grinding while working",
                "wtf no i'm just focused",
                "brb getting snacks",
            ]
            return random.choice(excuses)

        # Greeting
        if any(w in msg_lower for w in ("hi ", "hey ", "hello ", "sup ", "yo ")):
            greetings = ["hey", "hi", "yo", "sup", "hello"]
            return f"{random.choice(greetings)} {sender}"

        # Question about training
        if any(w in msg_lower for w in ("train", "grind", "bp", "level")):
            help_responses = [
                "just grinding bp",
                "training right now",
                "trying to level up",
                "shadow spar is pretty good",
                "time chamber if you have access",
            ]
            return random.choice(help_responses)

        # Generic — don't respond to everything
        if random.random() < 0.3:
            vague = ["lol", "nice", "yeah", "ok", "haha", "true"]
            return random.choice(vague)

        return None

    def on_death(self) -> None:
        """Handle player death: respawn, return to training spot, resume."""
        logger.warning("Player died — initiating death recovery")
        self._death_recovery_active = True
        self.session_stats["deaths"] += 1

        try:
            # Step 1: Wait for respawn
            logger.debug("Waiting for respawn...")
            self._wait_for_respawn(timeout=30.0)

            # Step 2: Heal up
            logger.debug("Healing after respawn...")
            self._heal_to_full(timeout=60.0)

            # Step 3: Return to training spot
            if self._last_known_location:
                logger.debug("Returning to %s...", self._last_known_location)
                self._return_to_location(self._last_known_location, timeout=120.0)

            # Step 4: Restore transformation
            if self._last_known_transform:
                logger.debug("Restoring transformation: %s", self._last_known_transform)
                self._send_command(f"transform {self._last_known_transform}")
                time.sleep(2.0)

            # Step 5: Resume training
            logger.info("Death recovery complete — resuming training")
            if self.current_route:
                self.execute_training_route(self.current_route)

        except Exception as exc:
            logger.error("Death recovery failed: %s", exc)
        finally:
            self._death_recovery_active = False

        if self._on_death:
            try:
                self._on_death()
            except Exception as exc:
                logger.debug("Death callback error: %s", exc)

    def on_disconnect(self) -> None:
        """Handle disconnect: wait, reconnect, resume training."""
        logger.warning("Disconnected — initiating reconnect recovery")
        self._disconnect_recovery_active = True
        self.session_stats["disconnects"] += 1

        try:
            # Step 1: Wait before reconnect (don't be too eager)
            wait_time = random.uniform(15.0, 45.0)
            logger.debug("Waiting %.0fs before reconnect...", wait_time)
            time.sleep(wait_time)

            # Step 2: Attempt to reconnect
            logger.debug("Attempting to reconnect...")
            reconnected = self._attempt_reconnect(max_attempts=5, timeout=300.0)

            if not reconnected:
                logger.error("Failed to reconnect after maximum attempts")
                self.stop_afk_training()
                return

            # Step 3: Wait for game to load
            logger.debug("Waiting for game state to stabilise...")
            time.sleep(random.uniform(5.0, 10.0))

            # Step 4: Return to training
            logger.info("Reconnect successful — resuming training")
            if self.current_route:
                self.execute_training_route(self.current_route)

        except Exception as exc:
            logger.error("Disconnect recovery failed: %s", exc)
        finally:
            self._disconnect_recovery_active = False

        if self._on_disconnect:
            try:
                self._on_disconnect()
            except Exception as exc:
                logger.debug("Disconnect callback error: %s", exc)

    def get_session_stats(self) -> dict[str, Any]:
        """Get the current AFK session statistics.

        Returns:
            Dict with comprehensive session statistics.
        """
        if self.running:
            self._update_session_stats()

        stats = deepcopy(self.session_stats)
        stats["current_session"] = self._get_current_session_info()
        stats["is_running"] = self.running
        stats["current_route"] = self.current_route.name if self.current_route else None
        stats["current_step"] = self.current_step_index
        return stats

    def export_stats(self, path: str) -> None:
        """Export session statistics to a JSON file.

        Args:
            path: Destination file path.
        """
        stats = self.get_session_stats()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(stats, fh, indent=2, default=str)
        logger.info("Session stats exported to %s", path)

    def register_callbacks(
        self,
        on_interruption: Callable[[str, dict], None] | None = None,
        on_death: Callable[[], None] | None = None,
        on_disconnect: Callable[[], None] | None = None,
    ) -> None:
        """Register event callbacks.

        Args:
            on_interruption: Called when an interruption is handled.
            on_death: Called when death recovery completes.
            on_disconnect: Called when disconnect recovery completes.
        """
        self._on_interruption = on_interruption
        self._on_death = on_death
        self._on_disconnect = on_disconnect

    # -- internal: training loop ----------------------------------------------

    def _training_loop(self) -> None:
        """Main AFK training loop — runs in a background thread."""
        logger.debug("Training loop started")

        while self.running and not self._stop_event.is_set():
            # Check if we've exceeded duration
            if self._session_duration_target > 0:
                elapsed = time.time() - self._session_start_time
                if elapsed >= self._session_duration_target:
                    logger.info(
                        "Training duration reached: %.1fh — stopping",
                        self._session_duration_target / 3600.0,
                    )
                    self.running = False
                    break

            # Wait if paused
            self._pause_event.wait()

            # Update tracking
            self._update_bp_tracking()
            self._save_state_snapshot()

            # Execute the current route
            if self.current_route:
                try:
                    self.execute_training_route(self.current_route)
                    self._session_loops += 1
                    self.session_stats["routes_completed"].append({
                        "route": self.current_route.name,
                        "timestamp": time.time(),
                        "loop": self._session_loops,
                    })
                except Exception as exc:
                    logger.error("Route execution error: %s", exc)
                    time.sleep(5.0)

            # Run anti-ban heartbeat
            if self.anti_ban and hasattr(self.anti_ban, "heartbeat"):
                try:
                    self.anti_ban.heartbeat()
                    self.session_stats["evasion_count"] += 1
                except Exception as exc:
                    logger.debug("Anti-ban heartbeat error: %s", exc)

            # Small sleep between loops to prevent CPU spinning
            jitter = random.uniform(0.5, 2.0)
            time.sleep(jitter)

        self._session_end_time = time.time()
        logger.debug("Training loop ended")

    # -- internal: step execution ---------------------------------------------

    def _execute_step(self, step: TrainingStep) -> bool:
        """Execute a single training step.

        Args:
            step: The TrainingStep to execute.

        Returns:
            True if the step executed successfully.
        """
        logger.debug("Executing step: %s (%s)", step.action, step.params)

        try:
            if step.action == "move":
                return self._step_move(step)
            elif step.action == "train":
                return self._step_train(step)
            elif step.action == "rest":
                return self._step_rest(step)
            elif step.action == "transform":
                return self._step_transform(step)
            elif step.action == "use_skill":
                return self._step_use_skill(step)
            else:
                logger.warning("Unknown step action: %s", step.action)
                return False
        except Exception as exc:
            logger.error("Step execution error (%s): %s", step.action, exc)
            return False

    def _step_move(self, step: TrainingStep) -> bool:
        """Execute a move step."""
        target = step.params.get("target", "")
        follow = step.params.get("follow", False)

        if follow:
            self._send_command(f"follow {target}")
        else:
            self._send_command(f"move {target}")

        # Wait for movement to complete
        time.sleep(step.duration)
        return True

    def _step_train(self, step: TrainingStep) -> bool:
        """Execute a training step."""
        train_type = step.params.get("type", "basic")
        intensity = step.params.get("intensity", "medium")

        # Start training
        self._send_command(f"train {train_type} {intensity}")

        # Add human variation to training pattern
        variation = random.uniform(0.85, 1.15)
        actual_duration = step.duration * variation

        # Sleep in short chunks so we can check for interrupts
        elapsed = 0.0
        chunk = 5.0
        while elapsed < actual_duration:
            if self._stop_event.is_set():
                break
            self._pause_event.wait()
            time.sleep(min(chunk, actual_duration - elapsed))
            elapsed += chunk

            # Check health during training
            health_pct = self._get_health_pct_safe()
            if health_pct and health_pct < 0.2:
                logger.warning("Health critical during training — stopping")
                return False

        return True

    def _step_rest(self, step: TrainingStep) -> bool:
        """Execute a rest/heal step."""
        heal = step.params.get("heal", False)
        meditate = step.params.get("meditate", False)

        if meditate:
            self._send_command("meditate")
        elif heal:
            self._send_command("heal")

        time.sleep(step.duration)
        return True

    def _step_transform(self, step: TrainingStep) -> bool:
        """Execute a transformation step."""
        form = step.params.get("form", "")

        if form == "highest_available":
            self._send_command("transform highest")
        else:
            self._send_command(f"transform {form}")

        time.sleep(step.duration)
        return True

    def _step_use_skill(self, step: TrainingStep) -> bool:
        """Execute a skill usage step."""
        skill = step.params.get("skill", "")
        self._send_command(skill)
        time.sleep(step.duration)
        return True

    # -- internal: condition evaluation ---------------------------------------

    def _evaluate_condition(self, condition: str) -> bool:
        """Evaluate a step condition string against current state.

        Supports conditions like:
        - "health_pct < 0.5"
        - "tier >= 10"
        - "bp > 100000"
        - "has_skill:shadow_spar"

        Args:
            condition: The condition string to evaluate.

        Returns:
            True if the condition is met.
        """
        state = self._get_player_state_safe()

        # Simple comparison conditions
        if "<" in condition:
            key, _, val = condition.partition("<")
            key = key.strip()
            val = val.strip()
            try:
                actual = state.get(key, 0)
                return actual < (float(val) if "." in val else int(val))
            except (ValueError, TypeError):
                return False

        if ">" in condition:
            key, _, val = condition.partition(">")
            key = key.strip()
            val = val.strip()
            try:
                actual = state.get(key, 0)
                return actual > (float(val) if "." in val else int(val))
            except (ValueError, TypeError):
                return False

        if "=" in condition:
            key, _, val = condition.partition("=")
            key = key.strip()
            val = val.strip()
            try:
                actual = state.get(key, 0)
                return actual == (float(val) if "." in val else int(val))
            except (ValueError, TypeError):
                return False

        # Special conditions
        if condition.startswith("has_skill:"):
            skill_name = condition.split(":", 1)[1]
            skills = state.get("skills", [])
            return skill_name in skills

        # Default: assume true if we can't evaluate
        logger.debug("Unrecognised condition: %s — treating as True", condition)
        return True

    # -- internal: interruption handlers --------------------------------------

    def _handle_enemy_attack(self, data: dict[str, Any]) -> None:
        """Handle enemy attack interruption."""
        attacker = data.get("attacker", "unknown")
        logger.info("Handling enemy attack from %s", attacker)

        # Check if we should fight or flee
        player_state = self._get_player_state_safe()
        my_bp = player_state.get("bp", 0)
        enemy_bp = data.get("enemy_bp", 0)

        if enemy_bp > my_bp * 1.5:
            # Flee
            logger.debug("Enemy too strong — fleeing")
            self._send_command("flee")
            time.sleep(3.0)
        else:
            # Fight back briefly then resume
            logger.debug("Fighting back against %s", attacker)
            self._send_command(f"attack {attacker}")
            time.sleep(10.0)
            self._send_command("stop_combat")

    def _handle_pvp_challenge(self, data: dict[str, Any]) -> None:
        """Handle PvP challenge."""
        challenger = data.get("challenger", "unknown")
        logger.info("Declining PvP challenge from %s", challenger)

        # Decline politely
        declines = [
            f"nah not right now {challenger}",
            f"busy training {challenger}, maybe later",
            f"not in the mood for pvp rn",
        ]
        self._send_chat(random.choice(declines))
        self._send_command("decline_pvp")

    def _handle_admin_message(self, data: dict[str, Any]) -> None:
        """Handle admin message — respond carefully."""
        message = data.get("message", "")
        sender = data.get("sender", "Admin")
        logger.warning("Admin message from %s: %s", sender, message)

        # Always respond to admins promptly and politely
        responses = [
            "hey, whats up?",
            "yeah im here",
            "just training",
            "sup",
        ]
        self._send_chat(random.choice(responses))

        # Brief pause to look attentive
        time.sleep(random.uniform(2.0, 5.0))

    def _handle_question(self, data: dict[str, Any]) -> None:
        """Handle a question from another player."""
        question = data.get("message", "")
        sender = data.get("sender", "unknown")

        response = self.respond_to_chat(question, sender)
        if response:
            self._send_chat(response)
            self.session_stats["chat_messages_sent"] += 1

    def _handle_chat_dm(self, data: dict[str, Any]) -> None:
        """Handle a direct message."""
        message = data.get("message", "")
        sender = data.get("sender", "unknown")

        # Respond to DMs with a delay to seem human
        time.sleep(random.uniform(3.0, 8.0))
        response = self.respond_to_chat(message, sender)
        if response:
            self._send_chat(response)
            self.session_stats["chat_messages_sent"] += 1

    # -- internal: recovery helpers -------------------------------------------

    def _wait_for_respawn(self, timeout: float = 30.0) -> bool:
        """Wait until the player has respawned."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            state = self._get_player_state_safe()
            if state.get("health", 0) > 0 and not state.get("is_ko", False):
                return True
            time.sleep(1.0)
        return False

    def _heal_to_full(self, timeout: float = 60.0) -> bool:
        """Heal until health is full or timeout."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            health_pct = self._get_health_pct_safe()
            if health_pct and health_pct >= 0.95:
                return True
            self._send_command("heal")
            time.sleep(2.0)
        return False

    def _return_to_location(self, location: str, timeout: float = 120.0) -> bool:
        """Navigate back to a named location."""
        self._send_command(f"go {location}")
        deadline = time.time() + timeout
        while time.time() < deadline:
            state = self._get_player_state_safe()
            current_loc = state.get("area_name", "")
            if location.lower() in current_loc.lower():
                return True
            time.sleep(2.0)
        return False

    def _attempt_reconnect(self, max_attempts: int = 5, timeout: float = 300.0) -> bool:
        """Attempt to reconnect to the game server."""
        for attempt in range(1, max_attempts + 1):
            logger.debug("Reconnect attempt %d/%d", attempt, max_attempts)
            try:
                if hasattr(self.input_controller, "reconnect"):
                    self.input_controller.reconnect()
                else:
                    self._send_command("reconnect")

                # Wait and check if we're connected
                time.sleep(10.0)
                state = self._get_player_state_safe()
                if state.get("health") is not None:
                    return True

            except Exception as exc:
                logger.debug("Reconnect attempt %d failed: %s", attempt, exc)

            # Exponential backoff
            backoff = min(2 ** attempt, 60)
            time.sleep(backoff)

        return False

    # -- internal: state helpers ----------------------------------------------

    def _get_player_state_safe(self) -> dict[str, Any]:
        """Safely get player state, returning empty dict on failure."""
        try:
            if hasattr(self.state_extractor, "get_player_state"):
                return self.state_extractor.get_player_state() or {}
        except Exception as exc:
            logger.debug("State extraction error: %s", exc)
        return {}

    def _get_bp_safe(self) -> int:
        """Safely get current BP."""
        try:
            state = self._get_player_state_safe()
            bp = state.get("bp")
            return bp if isinstance(bp, int) else 0
        except Exception:
            return 0

    def _get_health_pct_safe(self) -> float | None:
        """Safely get health percentage."""
        try:
            state = self._get_player_state_safe()
            health = state.get("health")
            health_max = state.get("health_max")
            if health and health_max and health_max > 0:
                return health / health_max
        except Exception:
            pass
        return None

    def _get_my_name_safe(self) -> str:
        """Safely get player name."""
        try:
            state = self._get_player_state_safe()
            return state.get("name", "")
        except Exception:
            return ""

    def _resolve_route_name(self, method: str) -> str:
        """Map a method name to a route name in TRAINING_ROUTES."""
        mapping = {
            "leech": "leech_optimal",
            "time_chamber": "time_chamber",
            "shadow_spar": "shadow_spar",
            "meditation": "meditation",
            "train": "beginner",
        }
        return mapping.get(method, "beginner")

    # -- internal: command helpers --------------------------------------------

    def _send_command(self, command: str) -> None:
        """Send a command via the input controller."""
        try:
            if hasattr(self.input_controller, "send"):
                self.input_controller.send(command)
            elif hasattr(self.input_controller, "send_command"):
                self.input_controller.send_command(command)
            else:
                logger.debug("No send method on input_controller")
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

    # -- internal: stats and tracking -----------------------------------------

    def _update_session_stats(self) -> None:
        """Update aggregate session statistics."""
        if self._session_start_time <= 0:
            return

        elapsed = (self._session_end_time or time.time()) - self._session_start_time
        self.session_stats["total_afk_hours"] += elapsed / 3600.0

        bp_now = self._get_bp_safe()
        bp_gained = max(0, bp_now - self._session_bp_start)
        self.session_stats["total_bp_gained"] += bp_gained

    def _update_bp_tracking(self) -> None:
        """Update BP peak tracking during a session."""
        bp = self._get_bp_safe()
        if bp > self._session_bp_peak:
            self._session_bp_peak = bp

    def _save_state_snapshot(self) -> None:
        """Save current location/transform for recovery."""
        state = self._get_player_state_safe()
        area = state.get("area_name", "")
        if area:
            self._last_known_location = area
        transform = state.get("transformation", "")
        if transform:
            self._last_known_transform = transform

    def _get_current_session_info(self) -> dict[str, Any]:
        """Get info about the current (or last) session."""
        if self._session_start_time <= 0:
            return {}

        elapsed = (self._session_end_time or time.time()) - self._session_start_time
        bp_now = self._get_bp_safe()

        return {
            "method": self._session_method,
            "route": self._session_current_route_name,
            "start_time": self._session_start_time,
            "elapsed_seconds": round(elapsed, 1),
            "elapsed_formatted": self._format_elapsed(elapsed),
            "duration_target_hours": round(self._session_duration_target / 3600.0, 2) if self._session_duration_target else None,
            "bp_start": self._session_bp_start,
            "bp_current": bp_now,
            "bp_gained": max(0, bp_now - self._session_bp_start),
            "bp_peak": self._session_bp_peak,
            "loops_completed": self._session_loops,
            "interruptions": len(self._session_interruptions),
        }

    @staticmethod
    def _format_elapsed(seconds: float) -> str:
        """Format elapsed seconds into a human-readable string."""
        if seconds < 60:
            return f"{int(seconds)}s"
        elif seconds < 3600:
            return f"{int(seconds / 60)}m {int(seconds % 60)}s"
        else:
            h = int(seconds / 3600)
            m = int((seconds % 3600) / 60)
            return f"{h}h {m}m"

    def __repr__(self) -> str:
        return (
            f"AFKEngine(running={self.running}, method={self._session_method}, "
            f"route={self.current_route.name if self.current_route else None}, "
            f"sessions={self.session_stats['sessions_completed']})"
        )
