"""
Anti-Ban Manager — Comprehensive ban evasion and detection avoidance.

Provides behavioral evasion (timing randomization, human-like mouse paths,
chat randomization), play pattern variation, and risk score calculation
to minimize detection probability.
"""

from __future__ import annotations

import logging
import math
import os
import random
import string
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

logger: logging.Logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Default configuration
# ---------------------------------------------------------------------------

DEFAULT_CONFIG: dict[str, Any] = {
    # Timing randomization
    "timing_jitter_factor": 0.3,  # +/- 30% variance
    "min_delay": 0.5,
    "max_delay": 5.0,
    "pause_probability": 0.1,
    "pause_duration_range": (2.0, 8.0),

    # Mouse path generation
    "mouse_jitter": 3.0,
    "mouse_steps": 20,
    "bezier_curvature": 0.2,

    # Key press randomization
    "key_press_variance_ms": 25,

    # Session variation
    "session_length_variance": 0.25,  # +/- 25%
    "min_session_minutes": 30,
    "max_session_minutes": 180,

    # Chat behavior
    "chat_probability": 0.05,
    "chat_interval_min": 120,
    "chat_interval_max": 600,

    # Training route variation
    "route_variance": 0.2,

    # Risk scoring
    "risk_threshold": 0.7,
    "action_repeat_penalty": 0.05,
    "timing_regularity_penalty": 0.1,

    # Break scheduling
    "break_probability": 0.15,
    "break_duration_range": (60, 300),  # seconds
}

# ---------------------------------------------------------------------------
# Pre-built message pools for chat randomization
# ---------------------------------------------------------------------------

_AFK_MESSAGES: list[str] = [
    "brb", "back in a min", "afk", "sec", "one sec",
    "be right back", "gotta grab food", "bio quick",
    "phone call, brb", "doorbell, one sec",
    "afk real quick", "getting water", "brb in 5",
    "cooking, back soon", "let the dog out, sec",
    "mom called, brb", "grabbing a drink",
    "restroom", "checking something irl",
]

_RANDOM_CHAT_MESSAGES: list[str] = [
    "nice", "gg", "lol", "haha", "wtf", "wow",
    "training time", "anyone up for pvp?",
    "grinding bp", "finally got that skill",
    "where's the best training spot?",
    "laggy today", "server seems slow",
    "nice fight", "good game everyone",
    "anyone selling senzu beans?",
    "need a training partner",
    "that boss was tough", "power level going up",
    "what race is everyone playing?",
    "saiyan strats anyone?", "nice form",
    "transformed yet?", "ssj grind is real",
    "where's the dragon radar?",
    "wish there were more quests",
    "this map is huge",
    "anyone else get stuck here?",
    "lol that death", "rip me",
    "back again", "grinding levels",
    "any tips for new players?",
    "nice outfit", "cool character",
    "is the event still on?",
    "when does the tournament start?",
    "hype for the update",
    " anyone want to team up?",
    "trying to get that transformation",
    "bp so low rn", "need to train more",
    "afk for a few", "brb",
]

_BREAK_EXCUSES: list[str] = [
    "going to eat", "dinner time", "be back later",
    "gotta run errands", "taking a break",
    "see yall later", "back in an hour",
    "bed time soon", "last game for me",
    "need to study, cya", "work tomorrow, peace",
]

# ---------------------------------------------------------------------------
# AntiBanManager
# ---------------------------------------------------------------------------


class AntiBanManager:
    """Comprehensive ban evasion and detection avoidance.

    Randomizes all aspects of bot behavior to appear human:
    timing, mouse movement, key presses, chat messages, training
    routes, and play schedules. Calculates risk scores and provides
    evasion recommendations.

    Attributes:
        config: Configuration dictionary with all randomization parameters.
        _behavior_log: Recent behavior history for risk scoring.
    """

    def __init__(self, config: Optional[dict[str, Any]] = None) -> None:
        """Initialize the anti-ban manager.

        Args:
            config: Optional configuration dict. Missing keys use defaults.
        """
        self.config: dict[str, Any] = {**DEFAULT_CONFIG}
        if config:
            self.config.update(config)

        self._behavior_log: list[dict[str, Any]] = []
        self._max_log_size: int = 1000
        self._last_action_time: float = 0.0
        self._action_timestamps: list[float] = []
        self._rng: random.Random = random.Random()

    # -- Timing Evasion -----------------------------------------------------

    def randomize_timing(self, base_delay: float) -> float:
        """Add human-like randomness to delays.

        Applies a Gaussian jitter to the base delay to avoid
        perfectly regular timing patterns.

        Args:
            base_delay: The nominal delay in seconds.

        Returns:
            A randomized delay value in seconds.
        """
        jitter = self.config["timing_jitter_factor"]
        variance = base_delay * jitter

        # Use Gaussian distribution for natural variation
        delay = self._rng.gauss(base_delay, variance / 2)

        # Clamp to configured bounds
        delay = max(self.config["min_delay"], min(self.config["max_delay"], delay))

        # Log for risk analysis
        self._log_behavior("timing", {"base": base_delay, "actual": delay})
        self._last_action_time = time.time()

        return delay

    def generate_human_mouse_path(
        self, start: tuple[int, int], end: tuple[int, int]
    ) -> list[tuple[int, int]]:
        """Generate a human-like mouse movement path.

        Uses a quadratic Bezier curve with Perlin-like jitter to
        create organic mouse movement that doesn't follow a straight line.

        Args:
            start: Starting (x, y) screen coordinates.
            end: Target (x, y) screen coordinates.

        Returns:
            List of (x, y) coordinate tuples forming the path.
        """
        steps = self.config["mouse_steps"]
        jitter = self.config["mouse_jitter"]
        curvature = self.config["bezier_curvature"]

        # Control point for Bezier curve (offset perpendicular to path)
        mid_x = (start[0] + end[0]) / 2
        mid_y = (start[1] + end[1]) / 2

        # Perpendicular offset for organic curve
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        length = math.sqrt(dx * dx + dy * dy)

        if length > 0:
            # Perpendicular direction
            perp_x = -dy / length * length * curvature
            perp_y = dx / length * length * curvature
            control = (
                int(mid_x + perp_x + self._rng.gauss(0, jitter)),
                int(mid_y + perp_y + self._rng.gauss(0, jitter)),
            )
        else:
            control = (int(mid_x), int(mid_y))

        # Generate Bezier curve points
        path: list[tuple[int, int]] = []
        for t in range(steps + 1):
            t_norm = t / steps
            # Quadratic Bezier: (1-t)^2 * P0 + 2(1-t)t * P1 + t^2 * P2
            inv = 1 - t_norm
            x = int(
                inv * inv * start[0]
                + 2 * inv * t_norm * control[0]
                + t_norm * t_norm * end[0]
            )
            y = int(
                inv * inv * start[1]
                + 2 * inv * t_norm * control[1]
                + t_norm * t_norm * end[1]
            )

            # Add jitter to each point for organic feel
            x += int(self._rng.gauss(0, jitter * 0.5))
            y += int(self._rng.gauss(0, jitter * 0.5))

            path.append((x, y))

        self._log_behavior("mouse_path", {"start": start, "end": end, "steps": steps})
        return path

    def randomize_key_press(self, base_duration_ms: int) -> int:
        """Randomize key press duration.

        Human key presses vary slightly in duration. This adds
        Gaussian variance around the base duration.

        Args:
            base_duration_ms: Nominal press duration in milliseconds.

        Returns:
            Randomized press duration in milliseconds.
        """
        variance = self.config["key_press_variance_ms"]
        duration = int(self._rng.gauss(base_duration_ms, variance))
        return max(20, duration)  # Minimum 20ms press

    def add_human_pauses(self, probability: Optional[float] = None) -> bool:
        """Decide whether to insert a hesitation pause.

        Humans occasionally pause mid-action. This determines
        whether a pause should be inserted.

        Args:
            probability: Override probability for this check.

        Returns:
            True if a pause should be inserted.
        """
        prob = probability if probability is not None else self.config["pause_probability"]
        should_pause = self._rng.random() < prob

        if should_pause:
            pause_range = self.config["pause_duration_range"]
            pause_duration = self._rng.uniform(*pause_range)
            logger.debug("Inserting human pause: %.2fs", pause_duration)
            self._log_behavior("pause", {"duration": pause_duration})

        return should_pause

    def vary_session_length(self, base_minutes: int) -> int:
        """Vary session length to avoid detectable patterns.

        Args:
            base_minutes: Nominal session length in minutes.

        Returns:
            Randomized session length in minutes.
        """
        variance = self.config["session_length_variance"]
        varied = int(
            self._rng.gauss(
                base_minutes, base_minutes * variance / 2
            )
        )
        return max(
            self.config["min_session_minutes"],
            min(self.config["max_session_minutes"], varied),
        )

    # -- Chat Evasion -------------------------------------------------------

    def generate_afk_chat_message(self) -> str:
        """Generate a believable AFK message.

        Returns:
            A random AFK excuse that looks natural.
        """
        return self._rng.choice(_AFK_MESSAGES)

    def generate_random_chat_message(self) -> str:
        """Generate a believable in-game chat message.

        Returns:
            A random chat message appropriate for the game context.
        """
        return self._rng.choice(_RANDOM_CHAT_MESSAGES)

    def generate_break_message(self) -> str:
        """Generate a message for when taking a break.

        Returns:
            A random break excuse.
        """
        return self._rng.choice(_BREAK_EXCUSES)

    def should_chat_randomly(self, session_duration: float) -> bool:
        """Decide if the bot should send a random chat message.

        Chat probability increases slightly with session duration
        but is kept low to avoid spam patterns.

        Args:
            session_duration: Current session length in seconds.

        Returns:
            True if a chat message should be sent.
        """
        base_prob = self.config["chat_probability"]
        # Slightly increase probability over time (boredom factor)
        time_factor = min(session_duration / 3600, 0.05)  # Cap at +5%
        probability = base_prob + time_factor

        return self._rng.random() < probability

    # -- Play Pattern Randomization -----------------------------------------

    def vary_training_route(self, base_route: list[tuple[int, int]]) -> list[tuple[int, int]]:
        """Add variation to a training route.

        Perturbs each waypoint by a small random offset to create
        slightly different paths each session.

        Args:
            base_route: List of (x, y) waypoints.

        Returns:
            Modified route with slight random variations.
        """
        variance = self.config["route_variance"]
        varied_route: list[tuple[int, int]] = []

        for x, y in base_route:
            offset_x = int(self._rng.gauss(0, variance * 100))
            offset_y = int(self._rng.gauss(0, variance * 100))
            varied_route.append((x + offset_x, y + offset_y))

        self._log_behavior("route_variation", {"points": len(varied_route)})
        return varied_route

    def vary_play_times(self, schedule: dict[str, Any]) -> dict[str, Any]:
        """Vary daily play times to avoid rigid schedules.

        Adds random offsets to scheduled play windows.

        Args:
            schedule: Dict with 'start_hour' and 'duration_hours'.

        Returns:
            Modified schedule with varied timing.
        """
        varied = dict(schedule)
        if "start_hour" in varied:
            # Shift by up to +/- 1 hour
            varied["start_hour"] = max(
                0, min(23, varied["start_hour"] + self._rng.gauss(0, 0.5))
            )
        if "duration_hours" in varied:
            # Vary duration by +/- 30%
            varied["duration_hours"] = max(
                0.5,
                varied["duration_hours"] * (1 + self._rng.gauss(0, 0.15)),
            )

        self._log_behavior("schedule_variation", varied)
        return varied

    def add_breaks(self, session_plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Add random break periods to a session plan.

        Inserts break entries into the session plan at random
        intervals based on the configured break probability.

        Args:
            session_plan: List of session activity dicts.

        Returns:
            Session plan with breaks inserted.
        """
        break_prob = self.config["break_probability"]
        break_range = self.config["break_duration_range"]
        enhanced_plan: list[dict[str, Any]] = []

        for activity in session_plan:
            enhanced_plan.append(activity)
            if self._rng.random() < break_prob:
                break_duration = int(self._rng.uniform(*break_range))
                enhanced_plan.append({
                    "type": "break",
                    "duration": break_duration,
                    "message": self.generate_break_message(),
                })
                self._log_behavior("break", {"duration": break_duration})

        return enhanced_plan

    def generate_daily_schedule(
        self,
        num_sessions: int = 3,
        earliest_hour: int = 8,
        latest_hour: int = 23,
    ) -> list[dict[str, Any]]:
        """Generate a full daily play schedule with human-like patterns.

        Creates multiple sessions with gaps between them, simulating
        a real player's daily routine.

        Args:
            num_sessions: Number of play sessions per day.
            earliest_hour: Earliest possible start hour.
            latest_hour: Latest possible end hour.

        Returns:
            List of session dicts with start, duration, and activities.
        """
        schedule: list[dict[str, Any]] = []
        current_hour = earliest_hour + self._rng.uniform(0, 2)

        for _ in range(num_sessions):
            if current_hour >= latest_hour:
                break

            session_duration = self._rng.uniform(0.5, 3.0)  # hours
            session = {
                "start_hour": round(current_hour, 2),
                "duration_hours": round(session_duration, 2),
                "activities": self._generate_session_activities(
                    session_duration
                ),
            }
            schedule.append(session)

            # Gap between sessions (1-5 hours)
            current_hour += session_duration + self._rng.uniform(1, 5)

        self._log_behavior("schedule_generated", {"sessions": len(schedule)})
        return schedule

    def _generate_session_activities(
        self, duration_hours: float
    ) -> list[str]:
        """Generate a plausible activity list for a session.

        Args:
            duration_hours: Session length in hours.

        Returns:
            List of activity type strings.
        """
        activities = ["login", "warmup"]

        # Add training blocks
        training_blocks = max(1, int(duration_hours * 2))
        for _ in range(training_blocks):
            activity = self._rng.choice([
                "basic_training", "meditation", "sparring",
                "quest", "exploration", "pvp", "farming",
                "skill_practice", "transformation_training",
            ])
            activities.append(activity)

            # Random chance for a break between activities
            if self._rng.random() < 0.3:
                activities.append("short_break")

        activities.append("logout")
        return activities

    # -- Detection Metrics --------------------------------------------------

    def calculate_risk_score(self, behavior_log: list[dict[str, Any]]) -> float:
        """Calculate a risk score based on recent behavior patterns.

        Higher scores indicate more bot-like behavior. A score above
        the configured threshold should trigger evasive adjustments.

        Args:
            behavior_log: Recent behavior entries to analyze.

        Returns:
            Risk score between 0.0 (human-like) and 1.0 (bot-like).
        """
        if not behavior_log:
            return 0.0

        score = 0.0

        # Factor 1: Action timing regularity
        timings: list[float] = []
        for entry in behavior_log:
            if entry.get("type") == "timing":
                actual = entry.get("data", {}).get("actual", 0)
                if actual > 0:
                    timings.append(actual)

        if len(timings) >= 5:
            # Calculate coefficient of variation (CV)
            mean = sum(timings) / len(timings)
            if mean > 0:
                variance = sum((t - mean) ** 2 for t in timings) / len(timings)
                std_dev = variance ** 0.5
                cv = std_dev / mean
                # Low CV = very regular timing = bot-like
                if cv < 0.1:
                    score += self.config["timing_regularity_penalty"] * 2
                elif cv < 0.2:
                    score += self.config["timing_regularity_penalty"]

        # Factor 2: Action repetition
        action_types: list[str] = [
            e.get("type", "unknown") for e in behavior_log[-50:]
        ]
        if action_types:
            most_common_count = max(
                action_types.count(t) for t in set(action_types)
            )
            repetition_ratio = most_common_count / len(action_types)
            score += repetition_ratio * self.config["action_repeat_penalty"]

        # Factor 3: Session length consistency
        session_logs = [
            e for e in behavior_log if e.get("type") == "session_end"
        ]
        if len(session_logs) >= 3:
            durations = [
                e.get("data", {}).get("duration", 0) for e in session_logs[-5:]
            ]
            if durations:
                mean_dur = sum(durations) / len(durations)
                if mean_dur > 0:
                    var_dur = sum((d - mean_dur) ** 2 for d in durations) / len(durations)
                    cv_dur = (var_dur ** 0.5) / mean_dur
                    if cv_dur < 0.1:
                        score += 0.15  # Too consistent session lengths

        # Factor 4: Chat pattern analysis
        chat_entries = [e for e in behavior_log if e.get("type") == "chat"]
        if len(chat_entries) >= 10:
            # Too frequent or too infrequent chat is suspicious
            chat_ratio = len(chat_entries) / len(behavior_log)
            if chat_ratio > 0.3:
                score += 0.1  # Too chatty
            elif chat_ratio < 0.01:
                score += 0.05  # Never chats

        # Clamp to [0, 1]
        return max(0.0, min(1.0, score))

    def should_adjust_behavior(self, risk_score: float) -> bool:
        """Decide if behavior should be adjusted to reduce risk.

        Args:
            risk_score: Current risk score from calculate_risk_score.

        Returns:
            True if behavior adjustments are recommended.
        """
        threshold = self.config["risk_threshold"]
        return risk_score > threshold

    def get_evasion_recommendations(self) -> list[str]:
        """Get a list of recommended evasion actions.

        Analyzes the current behavior log and returns actionable
        recommendations to reduce detection risk.

        Returns:
            List of recommendation strings.
        """
        recommendations: list[str] = []
        risk = self.calculate_risk_score(self._behavior_log)

        if risk > 0.8:
            recommendations.append(
                "CRITICAL: Take a long break (30+ min) — "
                "behavior pattern is highly suspicious"
            )
        if risk > 0.6:
            recommendations.append(
                "HIGH: Increase timing jitter to maximum "
                "and add random pauses between actions"
            )
        if risk > 0.4:
            recommendations.append(
                "MEDIUM: Vary session length and take "
                "short breaks between activities"
            )

        # Check specific patterns
        timings = [
            e for e in self._behavior_log if e.get("type") == "timing"
        ]
        if len(timings) >= 10:
            recommendations.append(
                "Timing randomization is active — "
                f"{len(timings)} timing events logged"
            )

        chat_entries = [
            e for e in self._behavior_log if e.get("type") == "chat"
        ]
        if len(chat_entries) < 3 and len(self._behavior_log) > 100:
            recommendations.append(
                "Consider sending occasional chat messages "
                "to appear more human-like"
            )

        route_entries = [
            e for e in self._behavior_log if e.get("type") == "route_variation"
        ]
        if len(route_entries) < 2 and len(self._behavior_log) > 100:
            recommendations.append(
                "Training routes appear too consistent — "
                "increase route variance in config"
            )

        if not recommendations:
            recommendations.append(
                "Behavior appears within normal parameters"
            )

        return recommendations

    # -- Internal logging ---------------------------------------------------

    def _log_behavior(self, action_type: str, data: dict[str, Any]) -> None:
        """Record a behavior event for risk analysis.

        Args:
            action_type: Type of behavior event.
            data: Event-specific data dict.
        """
        entry = {
            "timestamp": time.time(),
            "type": action_type,
            "data": data,
        }
        self._behavior_log.append(entry)

        # Prune old entries
        if len(self._behavior_log) > self._max_log_size:
            self._behavior_log = self._behavior_log[-self._max_log_size // 2:]

    def get_behavior_log(self) -> list[dict[str, Any]]:
        """Return the current behavior log.

        Returns:
            List of recent behavior entries.
        """
        return list(self._behavior_log)

    def clear_behavior_log(self) -> None:
        """Clear the behavior log. Call this after a session ends."""
        self._behavior_log.clear()
        self._action_timestamps.clear()

    def get_current_risk_score(self) -> float:
        """Convenience method to get the current risk score.

        Returns:
            Current risk score based on the behavior log.
        """
        return self.calculate_risk_score(self._behavior_log)


# ---------------------------------------------------------------------------
# BehaviorRandomizer
# ---------------------------------------------------------------------------


@dataclass
class RandomizedBehavior:
    """Container for a fully randomized behavior configuration."""

    timing_config: dict[str, Any] = field(default_factory=dict)
    mouse_config: dict[str, Any] = field(default_factory=dict)
    key_config: dict[str, Any] = field(default_factory=dict)
    chat_config: dict[str, Any] = field(default_factory=dict)
    session_config: dict[str, Any] = field(default_factory=dict)
    schedule: list[dict[str, Any]] = field(default_factory=list)
    risk_threshold: float = 0.7


class BehaviorRandomizer:
    """Randomize all aspects of bot behavior.

    Applies comprehensive randomization to a configuration dict,
    producing a unique behavior profile that varies between sessions.
    """

    def __init__(self, seed: Optional[int] = None) -> None:
        """Initialize the behavior randomizer.

        Args:
            seed: Optional random seed for reproducible randomization.
        """
        self._rng: random.Random = random.Random(seed)

    def randomize_all(self, config: dict[str, Any]) -> dict[str, Any]:
        """Apply randomization to an entire configuration.

        Each call produces a slightly different configuration to
        ensure no two sessions behave identically.

        Args:
            config: Base configuration dict to randomize.

        Returns:
            A new configuration dict with randomized parameters.
        """
        randomized = dict(config)

        # Randomize timing
        randomized["timing_jitter_factor"] = self._rng.uniform(0.2, 0.5)
        randomized["min_delay"] = self._rng.uniform(0.3, 0.8)
        randomized["max_delay"] = self._rng.uniform(3.0, 7.0)
        randomized["pause_probability"] = self._rng.uniform(0.05, 0.2)

        # Randomize mouse
        randomized["mouse_jitter"] = self._rng.uniform(1.5, 5.0)
        randomized["mouse_steps"] = self._rng.randint(15, 30)
        randomized["bezier_curvature"] = self._rng.uniform(0.1, 0.4)

        # Randomize key press
        randomized["key_press_variance_ms"] = self._rng.randint(15, 40)

        # Randomize session
        randomized["session_length_variance"] = self._rng.uniform(0.15, 0.35)
        randomized["min_session_minutes"] = self._rng.randint(20, 45)
        randomized["max_session_minutes"] = self._rng.randint(120, 240)

        # Randomize chat
        randomized["chat_probability"] = self._rng.uniform(0.03, 0.08)
        randomized["chat_interval_min"] = self._rng.randint(90, 180)
        randomized["chat_interval_max"] = self._rng.randint(400, 800)

        # Randomize breaks
        randomized["break_probability"] = self._rng.uniform(0.1, 0.25)
        break_min = self._rng.randint(30, 90)
        break_max = self._rng.randint(180, 600)
        randomized["break_duration_range"] = (break_min, break_max)

        # Randomize route variance
        randomized["route_variance"] = self._rng.uniform(0.1, 0.3)

        # Randomize risk threshold (slightly adaptive)
        randomized["risk_threshold"] = self._rng.uniform(0.6, 0.8)

        logger.info("Behavior randomization complete — new profile generated")
        return randomized

    def randomize_daily_schedule(
        self, base_config: Optional[dict[str, Any]] = None
    ) -> list[dict[str, Any]]:
        """Generate a completely random daily schedule.

        Args:
            base_config: Optional base configuration.

        Returns:
            A list of session dicts for the day.
        """
        num_sessions = self._rng.randint(1, 4)
        earliest = self._rng.randint(6, 12)
        latest = self._rng.randint(20, 24)

        manager = AntiBanManager(base_config)
        return manager.generate_daily_schedule(
            num_sessions=num_sessions,
            earliest_hour=earliest,
            latest_hour=latest,
        )

    def generate_behavior_fingerprint(self) -> str:
        """Generate a unique fingerprint for this behavior profile.

        Returns:
            A short hash string identifying the current randomization.
        """
        import hashlib

        params = [
            str(self._rng.random()),
            str(time.time()),
        ]
        data = "|".join(params).encode()
        return hashlib.sha256(data).hexdigest()[:16]
