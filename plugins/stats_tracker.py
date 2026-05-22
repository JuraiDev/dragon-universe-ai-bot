"""
Plugin: Stats Tracker — Track BP/hour, deaths, kills, and other metrics.

Maintains detailed session statistics for the DU bot including:
- Battle power gain per hour
- Kill/death ratio
- Time spent in each state
- Average combat duration
- Training efficiency

Hooks:
    - on_combat_start: Record combat start.
    - on_combat_end: Record combat outcome.
    - on_state_change: Track state durations.
    - on_level_up: Record tier progression.
    - on_tick: Update rolling statistics.
    - on_shutdown: Print session summary.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.plugin_system import Plugin

logger = logging.getLogger(__name__)


@dataclass
class CombatRecord:
    """Record of a single combat encounter."""

    start_time: float
    end_time: float = 0.0
    enemy_name: str = ""
    outcome: str = ""  # "victory", "defeat", "fled"
    hp_start: float = 1.0
    hp_end: float = 1.0

    @property
    def duration_s(self) -> float:
        if self.end_time == 0.0:
            return time.time() - self.start_time
        return self.end_time - self.start_time


@dataclass
class SessionStats:
    """Aggregated statistics for the current bot session."""

    session_start: float = field(default_factory=time.time)
    bp_start: int = 0
    bp_peak: int = 0
    deaths: int = 0
    kills: int = 0
    combats: List[CombatRecord] = field(default_factory=list)
    state_durations: Dict[str, float] = field(default_factory=dict)
    tier_history: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def uptime_s(self) -> float:
        return time.time() - self.session_start

    @property
    def bp_hour(self) -> float:
        """Calculate BP gained per hour."""
        elapsed_h = self.uptime_s / 3600.0
        if elapsed_h <= 0 or self.bp_start <= 0:
            return 0.0
        # This is a simplified calculation — real BP tracking would need
        # periodic BP snapshots from game_state
        return (self.bp_peak - self.bp_start) / elapsed_h

    @property
    def kd_ratio(self) -> float:
        if self.deaths == 0:
            return float(self.kills)
        return self.kills / self.deaths

    @property
    def avg_combat_duration_s(self) -> float:
        if not self.combats:
            return 0.0
        return sum(c.duration_s for c in self.combats) / len(self.combats)

    @property
    def win_rate(self) -> float:
        if not self.combats:
            return 0.0
        wins = sum(1 for c in self.combats if c.outcome == "victory")
        return wins / len(self.combats)


class StatsTrackerPlugin(Plugin):
    """Track detailed session statistics for performance analysis.

    Records BP progression, combat outcomes, state durations, and more.
    Provides both real-time stats access and end-of-session summaries.

    Example::

        # Access stats from the plugin:
        stats = plugin.get_stats()
        print(f"BP/hour: {stats['bp_hour']:.0f}")
        print(f"K/D: {stats['kd_ratio']:.2f}")
    """

    def __init__(self) -> None:
        self._enabled = True
        self._session = SessionStats()
        self._current_combat: Optional[CombatRecord] = None
        self._state_entry_time: float = time.time()
        self._current_state: str = "IDLE"
        self._bp_samples: List[Dict[str, Any]] = []
        self._sample_interval_s: float = 60.0  # Sample BP every minute
        self._last_bp_sample: float = 0.0

    @property
    def name(self) -> str:
        return "stats_tracker"

    @property
    def description(self) -> str:
        return "Track BP/hour, deaths, kills, and session statistics"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def author(self) -> str:
        return "DU Bot Team"

    @property
    def hooks(self) -> list[str]:
        return [
            "on_combat_start",
            "on_combat_end",
            "on_state_change",
            "on_level_up",
            "on_tick",
            "on_shutdown",
        ]

    # -- hook implementations -------------------------------------------------

    def on_combat_start(self, game_state: Any) -> None:
        """Record combat start."""
        hp_pct = getattr(game_state, "health_pct", 1.0)
        enemy = self._get_current_enemy(game_state)

        self._current_combat = CombatRecord(
            start_time=time.time(),
            enemy_name=enemy,
            hp_start=hp_pct,
        )
        self.log("debug", "Combat started vs %s", enemy)

    def on_combat_end(self, game_state: Any) -> None:
        """Record combat outcome."""
        if self._current_combat is None:
            return

        self._current_combat.end_time = time.time()
        self._current_combat.hp_end = getattr(game_state, "health_pct", 1.0)

        # Determine outcome
        if not getattr(game_state, "is_alive", True):
            self._current_combat.outcome = "defeat"
            self._session.deaths += 1
        elif game_state.health_pct < 0.3:
            self._current_combat.outcome = "fled"
        else:
            self._current_combat.outcome = "victory"
            self._session.kills += 1

        self._session.combats.append(self._current_combat)
        self.log(
            "info",
            "Combat ended: %s vs %s (%.1fs, outcome=%s)",
            self._current_combat.outcome,
            self._current_combat.enemy_name,
            self._current_combat.duration_s,
            self._current_combat.outcome,
        )
        self._current_combat = None

    def on_state_change(
        self, old_state: str, new_state: str, game_state: Any
    ) -> None:
        """Track time spent in each state."""
        now = time.time()
        elapsed = now - self._state_entry_time

        # Record duration for previous state
        self._session.state_durations[old_state] = (
            self._session.state_durations.get(old_state, 0.0) + elapsed
        )

        self._current_state = new_state
        self._state_entry_time = now

        self.log(
            "debug",
            "State change: %s -> %s (spent %.1fs in %s)",
            old_state, new_state, elapsed, old_state,
        )

    def on_level_up(self, tier: int, game_state: Any) -> None:
        """Record tier progression."""
        bp = getattr(game_state, "bp", 0)
        self._session.tier_history.append({
            "tier": tier,
            "bp": bp,
            "timestamp": time.time(),
        })

        # Update peak BP
        if bp > self._session.bp_peak:
            self._session.bp_peak = bp

        self.log("info", "Tier up recorded: Tier %d (BP: %d)", tier, bp)

    def on_tick(self, game_state: Any) -> None:
        """Sample BP periodically for rate calculation."""
        now = time.time()
        if now - self._last_bp_sample < self._sample_interval_s:
            return

        self._last_bp_sample = now
        bp = getattr(game_state, "bp", 0)

        # Set initial BP on first sample
        if self._session.bp_start == 0 and bp > 0:
            self._session.bp_start = bp

        if bp > self._session.bp_peak:
            self._session.bp_peak = bp

        self._bp_samples.append({
            "timestamp": now,
            "bp": bp,
            "tier": getattr(game_state, "tier", 0),
        })

    def on_shutdown(self) -> None:
        """Print session summary and save stats."""
        # Record final state duration
        elapsed = time.time() - self._state_entry_time
        self._session.state_durations[self._current_state] = (
            self._session.state_durations.get(self._current_state, 0.0) + elapsed
        )

        stats = self.get_stats()
        self.log("info", "Session Summary:")
        self.log("info", "  Uptime: %.1f minutes", stats["uptime_minutes"])
        self.log("info", "  BP/hour: %.0f", stats["bp_hour"])
        self.log("info", "  Kills: %d", stats["kills"])
        self.log("info", "  Deaths: %d", stats["deaths"])
        self.log("info", "  K/D Ratio: %.2f", stats["kd_ratio"])
        self.log("info", "  Win Rate: %.1f%%", stats["win_rate"] * 100)
        self.log("info", "  Avg Combat: %.1fs", stats["avg_combat_duration_s"])

        # Save to file
        try:
            with open("session_stats.json", "w") as f:
                json.dump(stats, f, indent=2, default=str)
            self.log("info", "Session stats saved to session_stats.json")
        except OSError as exc:
            self.log("warning", "Failed to save stats: %s", exc)

    # -- public API -----------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        """Return current session statistics.

        Returns:
            Dictionary with all aggregated statistics.
        """
        s = self._session
        return {
            "uptime_seconds": round(s.uptime_s, 1),
            "uptime_minutes": round(s.uptime_s / 60.0, 1),
            "bp_start": s.bp_start,
            "bp_peak": s.bp_peak,
            "bp_hour": round(s.bp_hour, 0),
            "kills": s.kills,
            "deaths": s.deaths,
            "kd_ratio": round(s.kd_ratio, 2),
            "combats_total": len(s.combats),
            "win_rate": round(s.win_rate, 3),
            "avg_combat_duration_s": round(s.avg_combat_duration_s, 1),
            "state_durations": {
                k: round(v, 1) for k, v in s.state_durations.items()
            },
            "tier_history": s.tier_history,
            "bp_samples": self._bp_samples[-50:],  # Last 50 samples
        }

    # -- helpers --------------------------------------------------------------

    @staticmethod
    def _get_current_enemy(game_state: Any) -> str:
        """Extract the current enemy name from game state."""
        enemy = getattr(game_state, "strongest_nearby_enemy", None)
        if enemy is not None:
            return getattr(enemy, "name", "unknown")
        return "unknown"
