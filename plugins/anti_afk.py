"""
Plugin: Anti-AFK — Random movements to avoid AFK detection.

Prevents the game from kicking the player for inactivity by performing
subtle, human-like movements at random intervals. Movements are designed
to be non-disruptive — they won't interfere with combat, training, or
other active states.

Hooks:
    - on_tick: Check and perform anti-AFK movements.
    - on_combat_start: Pause anti-AFK during combat.
    - on_combat_end: Resume anti-AFK after combat.
    - on_shutdown: Clean up any pending timers.

Configuration:
    - min_interval_s: Minimum seconds between movements (default: 45)
    - max_interval_s: Maximum seconds between movements (default: 120)
    - movement_keys: List of keys to randomly press (default: ["w", "a", "s", "d"])
    - combat_pause_s: Seconds to pause after combat before resuming (default: 10)
"""

from __future__ import annotations

import logging
import random
import time
from typing import Any, Dict, List, Optional

from core.plugin_system import Plugin

logger = logging.getLogger(__name__)


class AntiAfkPlugin(Plugin):
    """Prevent AFK kicks with human-like random movements.

    Performs subtle, randomized movements at irregular intervals to simulate
    an active player. Movements are suppressed during combat and briefly
    after combat ends to avoid interference.

    Args:
        min_interval_s: Minimum seconds between anti-AFK movements.
        max_interval_s: Maximum seconds between anti-AFK movements.
        movement_keys: Pool of keys to randomly select from.
        combat_pause_s: Seconds to wait after combat before resuming.
        enabled: Whether the plugin starts enabled.
    """

    # Movement patterns that look natural
    MOVEMENT_PATTERNS: List[List[str]] = [
        ["w"], ["s"], ["a"], ["d"],  # Single directions
        ["w", "a"], ["w", "d"],        # Diagonal-ish
        ["s", "a"], ["s", "d"],
        ["space"],                       # Jump/fly
        ["a", "d"],                      # Quick left-right
    ]

    def __init__(
        self,
        min_interval_s: float = 45.0,
        max_interval_s: float = 120.0,
        movement_keys: List[str] | None = None,
        combat_pause_s: float = 10.0,
    ) -> None:
        self._enabled = True
        self._min_interval_s = max(10.0, min_interval_s)
        self._max_interval_s = max(self._min_interval_s + 5.0, max_interval_s)
        self._movement_keys = movement_keys or ["w", "a", "s", "d"]
        self._combat_pause_s = combat_pause_s

        # State tracking
        self._last_movement_time: float = 0.0
        self._next_movement_interval: float = self._random_interval()
        self._in_combat: bool = False
        self._last_combat_end: float = 0.0
        self._movement_count: int = 0
        self._suppressed_count: int = 0

        # Input controller reference (set by the orchestrator)
        self.input_controller: Any = None

    @property
    def name(self) -> str:
        return "anti_afk"

    @property
    def description(self) -> str:
        return "Random movements to avoid AFK detection"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def author(self) -> str:
        return "DU Bot Team"

    @property
    def hooks(self) -> list[str]:
        return ["on_tick", "on_combat_start", "on_combat_end", "on_shutdown"]

    # -- hook implementations -------------------------------------------------

    def on_tick(self, game_state: Any) -> None:
        """Check if it's time for an anti-AFK movement."""
        if not self._should_move():
            return

        # Only move in safe states
        safe_states = {"IDLE", "TRAINING", "RECOVERING"}
        current_state = getattr(game_state, "current_state", "IDLE")

        if current_state not in safe_states:
            self._suppressed_count += 1
            return

        # Check if we're in a menu
        if getattr(game_state, "in_menu", False):
            return

        self._perform_movement()

    def on_combat_start(self, game_state: Any) -> None:
        """Pause anti-AFK during combat."""
        self._in_combat = True
        self.log("debug", "Anti-AFK paused (combat start)")

    def on_combat_end(self, game_state: Any) -> None:
        """Resume anti-AFK after combat with a delay."""
        self._in_combat = False
        self._last_combat_end = time.time()
        self.log("debug", "Anti-AFK will resume in %.0fs", self._combat_pause_s)

    def on_shutdown(self) -> None:
        """Release any held keys on shutdown."""
        self._release_all_keys()
        self.log(
            "info",
            "Anti-AFK shutdown: %d movements performed, %d suppressed",
            self._movement_count,
            self._suppressed_count,
        )

    # -- internal methods -----------------------------------------------------

    def _should_move(self) -> bool:
        """Check if conditions are right for an anti-AFK movement."""
        now = time.time()

        # Wait for combat cooldown
        if not self._in_combat:
            time_since_combat = now - self._last_combat_end
            if time_since_combat < self._combat_pause_s:
                return False
        else:
            return False  # Currently in combat

        # Check interval
        if now - self._last_movement_time < self._next_movement_interval:
            return False

        return True

    def _perform_movement(self) -> None:
        """Execute a random anti-AFK movement."""
        now = time.time()
        self._last_movement_time = now
        self._next_movement_interval = self._random_interval()

        # Select a random movement pattern
        pattern = random.choice(self.MOVEMENT_PATTERNS)

        # Filter to configured keys
        pattern = [k for k in pattern if k in self._movement_keys]
        if not pattern:
            pattern = [random.choice(self._movement_keys)]

        # Short, human-like duration (100-400ms)
        duration_ms = random.uniform(80, 350)

        self._movement_count += 1
        self.log(
            "debug",
            "Anti-AFK movement #%d: keys=%s, duration=%.0fms",
            self._movement_count,
            "+".join(pattern),
            duration_ms,
        )

        # Send input if controller is available
        if self.input_controller is not None:
            try:
                for key in pattern:
                    self.input_controller.press_key(key, duration_ms=duration_ms)
            except Exception as exc:
                self.log("debug", "Anti-AFK input error: %s", exc)

    def _random_interval(self) -> float:
        """Generate a random interval between movements.

        Uses a beta distribution to favour middle values (looks more human
        than uniform random).
        """
        # Beta distribution: more likely to pick middle values
        from math import sqrt
        u = random.random()
        # Bias toward middle of range
        bias = sqrt(u)
        return (
            self._min_interval_s
            + bias * (self._max_interval_s - self._min_interval_s)
        )

    def _release_all_keys(self) -> None:
        """Release any held movement keys."""
        if self.input_controller is not None:
            try:
                for key in self._movement_keys:
                    self.input_controller.release_key(key)
            except Exception:
                pass

    @property
    def stats(self) -> Dict[str, Any]:
        """Return anti-AFK statistics."""
        return {
            "movements_performed": self._movement_count,
            "movements_suppressed": self._suppressed_count,
            "current_interval_s": round(self._next_movement_interval, 1),
            "in_combat": self._in_combat,
        }
