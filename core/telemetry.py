"""
Telemetry module for the Dragon Universe AI Automation System.

Collects and exports performance metrics in real-time:

- FPS (frames per second)
- Frame processing latency (ms)
- Decision counts (total and per-minute)
- State transition counts
- LLM call latency and success rate
- Plugin performance

Provides:
- In-memory ring buffer for recent metrics (last 1000 frames)
- ``write_status_json()`` for dashboard consumption
- ``write_csv_log()`` for historical analysis
- Periodic auto-export

Example::

    telemetry = Telemetry()
    telemetry.record_frame(frame_time_ms=12.5)
    telemetry.record_decision(source="llm", latency_ms=450)
    telemetry.record_state_transition("IDLE", "COMBAT")

    telemetry.write_status_json("status.json")
    telemetry.write_csv_log("metrics.csv")
"""

from __future__ import annotations

import csv
import json
import logging
import os
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Metric dataclasses
# ---------------------------------------------------------------------------


@dataclass
class FrameMetrics:
    """Metrics for a single frame iteration."""

    timestamp: float
    frame_time_ms: float
    fps: float
    state: str = "IDLE"
    decision_source: str = ""
    decision_latency_ms: float = 0.0


@dataclass
class DecisionMetrics:
    """Aggregated decision statistics."""

    total: int = 0
    fsm_count: int = 0
    llm_count: int = 0
    merged_count: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    avg_latency_ms: float = 0.0
    max_latency_ms: float = 0.0


@dataclass
class StateTransitionMetrics:
    """State transition tracking."""

    transition_count: int = 0
    current_state: str = "IDLE"
    state_durations: Dict[str, float] = field(default_factory=dict)
    transitions: Dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Ring buffer
# ---------------------------------------------------------------------------


class _RingBuffer:
    """Thread-safe fixed-size ring buffer for FrameMetrics."""

    def __init__(self, capacity: int = 1000) -> None:
        self._capacity = capacity
        self._buffer: Deque[FrameMetrics] = deque(maxlen=capacity)
        self._lock = threading.Lock()

    def append(self, item: FrameMetrics) -> None:
        with self._lock:
            self._buffer.append(item)

    def get_recent(self, n: int) -> List[FrameMetrics]:
        with self._lock:
            return list(self._buffer)[-n:]

    def get_all(self) -> List[FrameMetrics]:
        with self._lock:
            return list(self._buffer)

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._buffer)

    @property
    def capacity(self) -> int:
        return self._capacity

    def clear(self) -> None:
        with self._lock:
            self._buffer.clear()

    def avg_frame_time_ms(self, n: int = 60) -> float:
        """Average frame time over the last *n* frames."""
        with self._lock:
            recent = list(self._buffer)[-n:]
        if not recent:
            return 0.0
        return sum(m.frame_time_ms for m in recent) / len(recent)

    def avg_fps(self, n: int = 60) -> float:
        """Average FPS over the last *n* frames."""
        with self._lock:
            recent = list(self._buffer)[-n:]
        if not recent:
            return 0.0
        return sum(m.fps for m in recent) / len(recent)


# ---------------------------------------------------------------------------
# Telemetry
# ---------------------------------------------------------------------------


class Telemetry:
    """Collect and export performance metrics for the DU AI Automation System.

    Provides real-time metrics collection with a ring buffer for recent data,
    plus JSON/CSV export for dashboards and historical analysis.

    Args:
        ring_capacity: Number of recent frame metrics to keep in memory.
        status_json_path: Path for the auto-exported status JSON file.
        csv_log_path: Path for the append-only CSV log file.
        auto_export_interval_s: How often to auto-write status JSON.

    Example::

        telemetry = Telemetry(
            ring_capacity=1000,
            status_json_path="status.json",
            csv_log_path="metrics.csv",
        )

        # In the main loop:
        telemetry.record_frame(frame_time_ms=frame_time * 1000)
    """

    def __init__(
        self,
        ring_capacity: int = 1000,
        status_json_path: str = "status.json",
        csv_log_path: str = "metrics.csv",
        auto_export_interval_s: float = 1.0,
    ) -> None:
        self._ring = _RingBuffer(capacity=ring_capacity)
        self._status_json_path = status_json_path
        self._csv_log_path = csv_log_path
        self._auto_export_interval_s = auto_export_interval_s

        # Decision tracking
        self._decision_metrics = DecisionMetrics()
        self._decision_lock = threading.Lock()

        # State transition tracking
        self._state_metrics = StateTransitionMetrics()
        self._state_lock = threading.Lock()

        # Uptime
        self._start_time: float = time.time()

        # Auto-export timer
        self._last_export_time: float = 0.0
        self._export_lock = threading.Lock()

        # Cumulative counters
        self._total_frames: int = 0
        self._total_errors: int = 0
        self._llm_calls: int = 0
        self._llm_errors: int = 0
        self._screen_captures: int = 0
        self._ocr_reads: int = 0
        self._template_matches: int = 0

        logger.info(
            "Telemetry initialised (ring=%d, json=%s, csv=%s)",
            ring_capacity,
            status_json_path,
            csv_log_path,
        )

    # -- frame recording ------------------------------------------------------

    def record_frame(
        self,
        frame_time_ms: float,
        fps: float = 0.0,
        state: str = "IDLE",
        decision_source: str = "",
        decision_latency_ms: float = 0.0,
    ) -> None:
        """Record metrics for one completed loop iteration.

        Args:
            frame_time_ms: Time spent processing this frame (milliseconds).
            fps: Current frames per second.
            state: Current FSM state name.
            decision_source: Which engine made the decision ("fsm", "llm", "merged").
            decision_latency_ms: How long the decision took (ms).
        """
        metric = FrameMetrics(
            timestamp=time.time(),
            frame_time_ms=frame_time_ms,
            fps=fps,
            state=state,
            decision_source=decision_source,
            decision_latency_ms=decision_latency_ms,
        )
        self._ring.append(metric)
        self._total_frames += 1

        # Auto-export if interval elapsed
        self._maybe_auto_export()

    def record_error(self, category: str = "general") -> None:
        """Record that an error occurred.

        Args:
            category: Error category ("vision", "brain", "input", "general").
        """
        self._total_errors += 1
        logger.debug("Telemetry recorded error: category=%s", category)

    # -- decision recording ---------------------------------------------------

    def record_decision(
        self,
        source: str = "fsm",
        latency_ms: float = 0.0,
        cache_hit: bool = False,
    ) -> None:
        """Record a decision event.

        Args:
            source: Which engine produced the decision ("fsm", "llm", "merged").
            latency_ms: Decision latency in milliseconds.
            cache_hit: Whether this was served from cache.
        """
        with self._decision_lock:
            dm = self._decision_metrics
            dm.total += 1

            if source == "fsm":
                dm.fsm_count += 1
            elif source == "llm":
                dm.llm_count += 1
            elif source == "merged":
                dm.merged_count += 1

            if cache_hit:
                dm.cache_hits += 1
            else:
                dm.cache_misses += 1

            # Rolling average latency
            if dm.total == 1:
                dm.avg_latency_ms = latency_ms
            else:
                dm.avg_latency_ms = (
                    dm.avg_latency_ms * 0.9 + latency_ms * 0.1
                )
            dm.max_latency_ms = max(dm.max_latency_ms, latency_ms)

    def record_llm_call(self, success: bool = True, latency_ms: float = 0.0) -> None:
        """Record an LLM API call.

        Args:
            success: Whether the call succeeded.
            latency_ms: API call latency.
        """
        self._llm_calls += 1
        if not success:
            self._llm_errors += 1
        logger.debug(
            "LLM call recorded: success=%s, latency=%.1fms", success, latency_ms
        )

    # -- state transition recording -------------------------------------------

    def record_state_transition(self, old_state: str, new_state: str) -> None:
        """Record a state machine transition.

        Args:
            old_state: Previous state name.
            new_state: New state name.
        """
        with self._state_lock:
            sm = self._state_metrics
            sm.transition_count += 1
            sm.current_state = new_state

            # Count transitions
            key = f"{old_state}->{new_state}"
            sm.transitions[key] = sm.transitions.get(key, 0) + 1

        logger.debug("State transition recorded: %s -> %s", old_state, new_state)

    def record_state_duration(self, state: str, duration_s: float) -> None:
        """Record time spent in a state.

        Args:
            state: State name.
            duration_s: Seconds spent in that state.
        """
        with self._state_lock:
            sm = self._state_metrics
            sm.state_durations[state] = (
                sm.state_durations.get(state, 0.0) + duration_s
            )

    # -- vision recording -----------------------------------------------------

    def record_screen_capture(self) -> None:
        """Record a successful screen capture."""
        self._screen_captures += 1

    def record_ocr_read(self) -> None:
        """Record an OCR read operation."""
        self._ocr_reads += 1

    def record_template_match(self) -> None:
        """Record a template matching operation."""
        self._template_matches += 1

    # -- export ---------------------------------------------------------------

    def write_status_json(self, path: str | None = None) -> None:
        """Write current metrics to a JSON file for dashboard consumption.

        The output is a single JSON object suitable for web dashboards,
        monitoring tools, or external log shippers.

        Args:
            path: Output file path. Uses the default if None.
        """
        output_path = path or self._status_json_path
        data = self._build_status_dict()

        try:
            with open(output_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, default=str)
            logger.debug("Status JSON written to %s", output_path)
        except OSError as exc:
            logger.warning("Failed to write status JSON: %s", exc)

    def write_csv_log(self, path: str | None = None) -> None:
        """Append recent frame metrics to a CSV log for historical analysis.

        Creates the file with a header if it does not exist.

        Args:
            path: Output CSV file path. Uses the default if None.
        """
        output_path = path or self._csv_log_path
        recent = self._ring.get_recent(n=60)  # Last ~1 second of frames

        if not recent:
            return

        fieldnames = [
            "timestamp",
            "frame_time_ms",
            "fps",
            "state",
            "decision_source",
            "decision_latency_ms",
        ]

        file_exists = os.path.exists(output_path)
        try:
            with open(output_path, "a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                if not file_exists:
                    writer.writeheader()
                for m in recent:
                    writer.writerow(asdict(m))
            logger.debug("CSV log appended to %s (%d rows)", output_path, len(recent))
        except OSError as exc:
            logger.warning("Failed to write CSV log: %s", exc)

    # -- auto-export ----------------------------------------------------------

    def _maybe_auto_export(self) -> None:
        """Auto-write status JSON if the export interval has elapsed."""
        now = time.time()
        with self._export_lock:
            if (now - self._last_export_time) < self._auto_export_interval_s:
                return
            self._last_export_time = now

        # Write outside the lock to avoid blocking frame recording
        self.write_status_json()
        self.write_csv_log()

    # -- query ----------------------------------------------------------------

    def get_summary(self) -> Dict[str, Any]:
        """Return a summary of all telemetry data.

        Returns:
            Dictionary with all aggregated metrics.
        """
        return self._build_status_dict()

    def get_recent_frame_metrics(self, n: int = 60) -> List[FrameMetrics]:
        """Get the most recent *n* frame metrics."""
        return self._ring.get_recent(n)

    @property
    def uptime_seconds(self) -> float:
        return time.time() - self._start_time

    @property
    def current_fps(self) -> float:
        return self._ring.avg_fps(n=30)

    @property
    def avg_frame_time_ms(self) -> float:
        return self._ring.avg_frame_time_ms(n=60)

    @property
    def total_frames(self) -> int:
        return self._total_frames

    @property
    def total_errors(self) -> int:
        return self._total_errors

    @property
    def llm_success_rate(self) -> float:
        if self._llm_calls == 0:
            return 1.0
        return 1.0 - (self._llm_errors / self._llm_calls)

    # -- internal --------------------------------------------------------------

    def _build_status_dict(self) -> Dict[str, Any]:
        """Build the status dictionary for JSON export."""
        with self._decision_lock:
            dm = DecisionMetrics(
                total=self._decision_metrics.total,
                fsm_count=self._decision_metrics.fsm_count,
                llm_count=self._decision_metrics.llm_count,
                merged_count=self._decision_metrics.merged_count,
                cache_hits=self._decision_metrics.cache_hits,
                cache_misses=self._decision_metrics.cache_misses,
                avg_latency_ms=round(self._decision_metrics.avg_latency_ms, 2),
                max_latency_ms=round(self._decision_metrics.max_latency_ms, 2),
            )

        with self._state_lock:
            sm = StateTransitionMetrics(
                transition_count=self._state_metrics.transition_count,
                current_state=self._state_metrics.current_state,
                state_durations=dict(self._state_metrics.state_durations),
                transitions=dict(self._state_metrics.transitions),
            )

        return {
            "timestamp": time.time(),
            "uptime_seconds": round(self.uptime_seconds, 1),
            "performance": {
                "current_fps": round(self.current_fps, 1),
                "avg_frame_time_ms": round(self.avg_frame_time_ms, 2),
                "total_frames": self._total_frames,
                "total_errors": self._total_errors,
            },
            "decisions": asdict(dm),
            "state": asdict(sm),
            "llm": {
                "total_calls": self._llm_calls,
                "errors": self._llm_errors,
                "success_rate": round(self.llm_success_rate, 3),
            },
            "vision": {
                "screen_captures": self._screen_captures,
                "ocr_reads": self._ocr_reads,
                "template_matches": self._template_matches,
            },
            "ring_buffer": {
                "size": self._ring.size,
                "capacity": self._ring.capacity,
            },
        }

    def __repr__(self) -> str:
        return (
            f"Telemetry(frames={self._total_frames}, "
            f"fps={self.current_fps:.1f}, "
            f"uptime={self.uptime_seconds:.0f}s)"
        )
