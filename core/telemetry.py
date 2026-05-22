"""
Telemetry module for the Dragon Universe AI Automation System.

Collects performance metrics, state transitions, LLM call statistics, and
detection accuracy data. Writes a ``status.json`` file every second for the
Streamlit dashboard to consume, and appends to ``logs/telemetry.csv`` for
historical analysis.

Usage::

    from core.telemetry import Telemetry
    telemetry = Telemetry()
    telemetry.start()

    # In the main loop:
    telemetry.record_frame(frame_time=0.032, fps=30.5)
    telemetry.record_decision(strategy={"action": "train", "reasoning": "..."})
    telemetry.record_ocr(success=True, confidence=0.92, region="health_bar")
    telemetry.record_detection(template="enemy_indicator", found=True, confidence=0.87)
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import csv
from collections import deque
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

logger = logging.getLogger("du_bot.telemetry")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
STATUS_FILE: str = "status.json"
TELEMETRY_LOG: str = "logs/telemetry.csv"
DEFAULT_HISTORY_SECONDS: int = 300  # Keep 5 minutes of rolling history
STATUS_WRITE_INTERVAL: float = 1.0  # Write status.json every second


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------
@dataclass
class FrameMetrics:
    """Metrics for a single frame iteration."""

    timestamp: float
    frame_time_ms: float
    fps: float
    state: str = "IDLE"


@dataclass
class DecisionMetrics:
    """Metrics for a single strategic decision."""

    timestamp: float
    action: str
    target: str
    reasoning: str
    priority: int
    latency_ms: float = 0.0
    source: str = "llm"  # "llm" | "rule" | "cache"


@dataclass
class OCRMetrics:
    """Metrics for an OCR read attempt."""

    timestamp: float
    success: bool
    confidence: float
    region: str
    text_extracted: str = ""


@dataclass
class DetectionMetrics:
    """Metrics for a template detection attempt."""

    timestamp: float
    template_name: str
    found: bool
    confidence: float
    position: Optional[tuple[int, int]] = None


@dataclass
class LLMCallMetrics:
    """Metrics for a single LLM API call."""

    timestamp: float
    provider: str  # "anthropic" | "openai"
    model: str
    latency_ms: float
    tokens_prompt: int = 0
    tokens_completion: int = 0
    success: bool = True
    error: str = ""


@dataclass
class MemoryReadMetrics:
    """Metrics for a single memory read operation (V3)."""

    timestamp: float
    latency_ms: float
    success: bool = True


# ---------------------------------------------------------------------------
# Telemetry
# ---------------------------------------------------------------------------


class Telemetry:
    """Central metrics collector for the DU AI Automation System.

    Runs a background thread that periodically writes ``status.json`` for the
    dashboard. All recording methods are thread-safe and non-blocking.

    Args:
        project_root: Root directory for writing status.json and telemetry.csv.
        history_seconds: How many seconds of rolling history to keep in memory.
    """

    def __init__(
        self,
        project_root: str = ".",
        history_seconds: int = DEFAULT_HISTORY_SECONDS,
    ) -> None:
        self._root = Path(project_root)
        self._history_seconds = history_seconds

        # Thread safety
        self._lock = threading.Lock()
        self._running: bool = False
        self._writer_thread: Optional[threading.Thread] = None

        # Rolling deques for time-series data
        self._frames: Deque[FrameMetrics] = deque(maxlen=history_seconds * 60)
        self._decisions: Deque[DecisionMetrics] = deque(maxlen=1000)
        self._ocr_reads: Deque[OCRMetrics] = deque(maxlen=500)
        self._detections: Deque[DetectionMetrics] = deque(maxlen=500)
        self._llm_calls: Deque[LLMCallMetrics] = deque(maxlen=200)
        self._state_transitions: Deque[Dict[str, Any]] = deque(maxlen=200)
        self._memory_reads: Deque[MemoryReadMetrics] = deque(maxlen=1000)

        # Counters
        self._frame_count: int = 0
        self._decision_count: int = 0
        self._ocr_success_count: int = 0
        self._ocr_total_count: int = 0
        self._detection_success_count: int = 0
        self._detection_total_count: int = 0
        self._llm_call_count: int = 0
        self._llm_error_count: int = 0
        self._state_transition_count: int = 0
        self._memory_read_count: int = 0
        self._memory_read_success: int = 0
        self._memory_read_latency_total_ms: float = 0.0

        # Current values
        self._current_state: str = "IDLE"
        self._current_health_pct: float = 1.0
        self._current_energy_pct: float = 1.0
        self._current_fps: float = 0.0
        self._current_location: str = "Unknown"
        self._latest_strategy: Optional[Dict[str, Any]] = None
        self._modules_status: Dict[str, bool] = {}

        # Timing
        self._start_time: float = time.time()
        self._last_status_write: float = 0.0

        # Ensure directories exist
        self._root.mkdir(parents=True, exist_ok=True)
        (self._root / "logs").mkdir(parents=True, exist_ok=True)

        # Initialize CSV file with headers
        self._init_csv()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the background status writer thread."""
        if self._running:
            return

        self._running = True
        self._writer_thread = threading.Thread(
            target=self._status_writer_loop,
            name="TelemetryWriter",
            daemon=True,
        )
        self._writer_thread.start()
        logger.info("Telemetry started -- writing to %s", self._root / STATUS_FILE)

    def stop(self) -> None:
        """Stop the background writer and flush remaining data."""
        self._running = False
        if self._writer_thread is not None:
            self._writer_thread.join(timeout=3.0)
        self._write_status_json(force=True)
        logger.info("Telemetry stopped")

    # ------------------------------------------------------------------
    # Recording methods (all thread-safe)
    # ------------------------------------------------------------------

    def record_frame(
        self,
        frame_time_ms: float,
        fps: float,
        state: Optional[str] = None,
    ) -> None:
        """Record metrics for one completed main-loop iteration.

        Args:
            frame_time_ms: Time taken for the frame in milliseconds.
            fps: Current frames per second.
            state: Optional current state-machine state name.
        """
        now = time.time()
        metric = FrameMetrics(
            timestamp=now,
            frame_time_ms=frame_time_ms,
            fps=fps,
            state=state or self._current_state,
        )

        with self._lock:
            self._frames.append(metric)
            self._frame_count += 1
            self._current_fps = fps
            if state:
                self._current_state = state

    def record_decision(
        self,
        strategy: Dict[str, Any],
        latency_ms: float = 0.0,
        source: str = "llm",
    ) -> None:
        """Record that a strategic decision was made.

        Args:
            strategy: The strategy dict with ``action``, ``target``,
                      ``reasoning``, ``priority`` keys.
            latency_ms: Time taken to make the decision (LLM call latency).
            source: Origin of the decision -- ``"llm"``, ``"rule"``, or ``"cache"``.
        """
        now = time.time()
        metric = DecisionMetrics(
            timestamp=now,
            action=strategy.get("action", "idle"),
            target=strategy.get("target", ""),
            reasoning=strategy.get("reasoning", ""),
            priority=strategy.get("priority", 1),
            latency_ms=latency_ms,
            source=source,
        )

        with self._lock:
            self._decisions.append(metric)
            self._decision_count += 1
            self._latest_strategy = strategy

    def record_ocr(
        self,
        success: bool,
        confidence: float = 0.0,
        region: str = "unknown",
        text: str = "",
    ) -> None:
        """Record an OCR read attempt.

        Args:
            success: Whether text was successfully extracted.
            confidence: OCR confidence score (0.0-1.0).
            region: Which UI region was read (e.g., ``"health_bar"``).
            text: The extracted text.
        """
        now = time.time()
        metric = OCRMetrics(
            timestamp=now,
            success=success,
            confidence=confidence,
            region=region,
            text_extracted=text,
        )

        with self._lock:
            self._ocr_reads.append(metric)
            self._ocr_total_count += 1
            if success:
                self._ocr_success_count += 1

    def record_detection(
        self,
        template_name: str,
        found: bool,
        confidence: float = 0.0,
        position: Optional[tuple[int, int]] = None,
    ) -> None:
        """Record a template detection attempt.

        Args:
            template_name: Name of the template that was searched.
            found: Whether the template was detected.
            confidence: Match confidence score (0.0-1.0).
            position: Screen coordinates of the detection centre.
        """
        now = time.time()
        metric = DetectionMetrics(
            timestamp=now,
            template_name=template_name,
            found=found,
            confidence=confidence,
            position=position,
        )

        with self._lock:
            self._detections.append(metric)
            self._detection_total_count += 1
            if found:
                self._detection_success_count += 1

    def record_llm_call(
        self,
        provider: str,
        model: str,
        latency_ms: float,
        tokens_prompt: int = 0,
        tokens_completion: int = 0,
        success: bool = True,
        error: str = "",
    ) -> None:
        """Record an LLM API call.

        Args:
            provider: ``"anthropic"`` or ``"openai"``.
            model: Model identifier string.
            latency_ms: API call latency in milliseconds.
            tokens_prompt: Number of prompt tokens.
            tokens_completion: Number of completion tokens.
            success: Whether the call succeeded.
            error: Error message if the call failed.
        """
        now = time.time()
        metric = LLMCallMetrics(
            timestamp=now,
            provider=provider,
            model=model,
            latency_ms=latency_ms,
            tokens_prompt=tokens_prompt,
            tokens_completion=tokens_completion,
            success=success,
            error=error,
        )

        with self._lock:
            self._llm_calls.append(metric)
            self._llm_call_count += 1
            if not success:
                self._llm_error_count += 1

    def record_state_transition(self, from_state: str, to_state: str) -> None:
        """Record a state-machine state transition.

        Args:
            from_state: Previous state name.
            to_state: New state name.
        """
        now = time.time()
        entry = {
            "timestamp": now,
            "from": from_state,
            "to": to_state,
        }

        with self._lock:
            self._state_transitions.append(entry)
            self._state_transition_count += 1
            self._current_state = to_state

    def record_memory_read(self, success: bool = True) -> None:
        """Record that a memory read operation completed (V3).

        Args:
            success: Whether the read was successful.
        """
        with self._lock:
            self._memory_read_count += 1
            if success:
                self._memory_read_success += 1

    def record_memory_latency(self, latency_ms: float) -> None:
        """Record the latency of a memory read operation (V3).

        Args:
            latency_ms: Time taken for the memory read in milliseconds.
        """
        now = time.time()
        metric = MemoryReadMetrics(
            timestamp=now,
            latency_ms=latency_ms,
        )
        with self._lock:
            self._memory_reads.append(metric)
            self._memory_read_latency_total_ms += latency_ms

    @property
    def uptime_seconds(self) -> float:
        """Return the elapsed uptime in seconds."""
        return time.time() - self._start_time

    @property
    def total_frames(self) -> int:
        """Return the total number of frames processed."""
        return self._frame_count

    def on_frame(
        self,
        frame_time_ms: float,
        state: str,
        decision_source: str,
        decision_latency_ms: float,
    ) -> None:
        """V3 convenience wrapper for per-frame telemetry update.

        Args:
            frame_time_ms: Time taken for the frame.
            state: Current state-machine state.
            decision_source: Source of the decision (fsm, llm, router).
            decision_latency_ms: Time taken to make the decision.
        """
        self.record_frame(
            frame_time_ms=frame_time_ms,
            fps=1000.0 / max(frame_time_ms, 0.001),
            state=state,
        )

    def write_status_json(self) -> None:
        """Public wrapper to write status.json immediately."""
        self._write_status_json(force=True)

    def write_csv_log(self) -> None:
        """Public wrapper to write a CSV row immediately."""
        self._write_csv_row()

    def update_health_energy(
        self,
        health_pct: float,
        energy_pct: float,
        location: Optional[str] = None,
    ) -> None:
        """Update the current health/energy percentages.

        Args:
            health_pct: Health as a fraction (0.0-1.0).
            energy_pct: Energy as a fraction (0.0-1.0).
            location: Current game location.
        """
        with self._lock:
            self._current_health_pct = max(0.0, min(1.0, health_pct))
            self._current_energy_pct = max(0.0, min(1.0, energy_pct))
            if location:
                self._current_location = location

    def update_modules_status(self, modules: Dict[str, bool]) -> None:
        """Update the availability status of system modules.

        Args:
            modules: Dict mapping module name to ``True`` (available) or
                     ``False`` (unavailable).
        """
        with self._lock:
            self._modules_status.update(modules)

    # ------------------------------------------------------------------
    # Summary & export
    # ------------------------------------------------------------------

    def get_summary(self) -> Dict[str, Any]:
        """Return a summary of all collected metrics.

        Returns:
            Dictionary with aggregated statistics suitable for dashboard
            consumption and for writing to ``status.json``.
        """
        with self._lock:
            uptime = time.time() - self._start_time
            decisions_per_min = (
                self._decision_count / max(uptime / 60.0, 0.001)
            )

            # Calculate rolling averages from recent frames
            recent_fps_values: List[float] = []
            recent_frame_times: List[float] = []
            cutoff = time.time() - 60.0  # Last 60 seconds
            for f in self._frames:
                if f.timestamp >= cutoff:
                    recent_fps_values.append(f.fps)
                    recent_frame_times.append(f.frame_time_ms)

            avg_fps = (
                sum(recent_fps_values) / len(recent_fps_values)
                if recent_fps_values else 0.0
            )
            avg_frame_time = (
                sum(recent_frame_times) / len(recent_frame_times)
                if recent_frame_times else 0.0
            )
            min_fps = min(recent_fps_values) if recent_fps_values else 0.0
            max_fps = max(recent_fps_values) if recent_fps_values else 0.0

            # OCR accuracy
            ocr_accuracy = (
                self._ocr_success_count / max(self._ocr_total_count, 1)
            )
            detection_accuracy = (
                self._detection_success_count / max(self._detection_total_count, 1)
            )

            # LLM stats
            recent_llm_calls = [
                c for c in self._llm_calls if c.timestamp >= cutoff
            ]
            avg_llm_latency = (
                sum(c.latency_ms for c in recent_llm_calls)
                / len(recent_llm_calls)
                if recent_llm_calls else 0.0
            )

            # Memory read stats (V3)
            recent_memory_reads = [
                m for m in self._memory_reads if m.timestamp >= cutoff
            ]
            avg_memory_latency = (
                sum(m.latency_ms for m in recent_memory_reads)
                / len(recent_memory_reads)
                if recent_memory_reads else 0.0
            )
            memory_success_rate = (
                self._memory_read_success / max(self._memory_read_count, 1)
            )

            # Recent decisions (last 10)
            recent_decisions = [
                {
                    "time": datetime.fromtimestamp(d.timestamp).strftime(
                        "%H:%M:%S"
                    ),
                    "action": d.action,
                    "target": d.target,
                    "priority": d.priority,
                    "reasoning": d.reasoning[:80],
                    "source": d.source,
                }
                for d in list(self._decisions)[-10:]
            ]

            # State transition history (last 10)
            recent_transitions = list(self._state_transitions)[-10:]

            # Recent detections summary
            recent_detections: Dict[str, Dict[str, Any]] = {}
            for d in list(self._detections)[-50:]:
                recent_detections[d.template_name] = {
                    "found": d.found,
                    "confidence": round(d.confidence, 3),
                    "position": d.position,
                }

            return {
                "timestamp": time.time(),
                "datetime": datetime.now().isoformat(),
                "uptime_seconds": round(uptime, 1),
                "running": True,
                # Performance
                "performance": {
                    "current_fps": round(self._current_fps, 1),
                    "avg_fps_1m": round(avg_fps, 1),
                    "min_fps_1m": round(min_fps, 1),
                    "max_fps_1m": round(max_fps, 1),
                    "avg_frame_time_ms": round(avg_frame_time, 2),
                    "total_frames": self._frame_count,
                },
                # Decisions
                "decisions": {
                    "total": self._decision_count,
                    "per_minute": round(decisions_per_min, 1),
                    "recent": recent_decisions,
                },
                # Game state
                "game_state": {
                    "current_state": self._current_state,
                    "health_pct": round(self._current_health_pct, 2),
                    "energy_pct": round(self._current_energy_pct, 2),
                    "location": self._current_location,
                },
                # Memory (V3)
                "memory": {
                    "read_latency_ms": round(avg_memory_latency, 2),
                    "read_count": self._memory_read_count,
                    "read_success": self._memory_read_success,
                    "success_rate": round(memory_success_rate, 4),
                },
                # Vision (deprecated in V3, kept for compatibility)
                "vision": {
                    "ocr_accuracy": round(ocr_accuracy, 3),
                    "ocr_total_reads": self._ocr_total_count,
                    "detection_accuracy": round(detection_accuracy, 3),
                    "detection_total": self._detection_total_count,
                    "recent_detections": recent_detections,
                },
                # LLM
                "llm": {
                    "total_calls": self._llm_call_count,
                    "error_count": self._llm_error_count,
                    "avg_latency_ms": round(avg_llm_latency, 1),
                    "recent_calls": [
                        {
                            "provider": c.provider,
                            "model": c.model,
                            "latency_ms": round(c.latency_ms, 1),
                            "success": c.success,
                        }
                        for c in recent_llm_calls[-5:]
                    ],
                },
                # State transitions
                "state_transitions": {
                    "total": self._state_transition_count,
                    "recent": recent_transitions,
                },
                # Latest strategy
                "latest_strategy": self._latest_strategy,
                # Module status
                "modules": dict(self._modules_status),
            }

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _init_csv(self) -> None:
        """Create the telemetry CSV file with headers if it doesn't exist."""
        csv_path = self._root / TELEMETRY_LOG
        if not csv_path.exists():
            try:
                with open(csv_path, "w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    writer.writerow([
                        "timestamp",
                        "datetime",
                        "fps",
                        "frame_time_ms",
                        "state",
                        "health_pct",
                        "energy_pct",
                        "decisions_total",
                        "ocr_accuracy",
                        "detection_accuracy",
                        "llm_calls",
                        "llm_errors",
                    ])
                logger.info("Created telemetry CSV: %s", csv_path)
            except OSError as exc:
                logger.warning("Could not create telemetry CSV: %s", exc)

    def _write_status_json(self, force: bool = False) -> None:
        """Write the current status summary to ``status.json``.

        Args:
            force: Write even if the interval hasn't elapsed.
        """
        now = time.time()
        if not force and now - self._last_status_write < STATUS_WRITE_INTERVAL:
            return

        self._last_status_write = now

        try:
            status = self.get_summary()
            status_path = self._root / STATUS_FILE
            with open(status_path, "w", encoding="utf-8") as f:
                json.dump(status, f, indent=2, default=str)
        except OSError as exc:
            logger.debug("Failed to write status.json: %s", exc)

    def _write_csv_row(self) -> None:
        """Append a summary row to the telemetry CSV."""
        try:
            csv_path = self._root / TELEMETRY_LOG
            with self._lock:
                row = [
                    time.time(),
                    datetime.now().isoformat(),
                    round(self._current_fps, 1),
                    0.0,  # frame_time_ms placeholder
                    self._current_state,
                    round(self._current_health_pct, 2),
                    round(self._current_energy_pct, 2),
                    self._decision_count,
                    round(
                        self._ocr_success_count
                        / max(self._ocr_total_count, 1),
                        3,
                    ),
                    round(
                        self._detection_success_count
                        / max(self._detection_total_count, 1),
                        3,
                    ),
                    self._llm_call_count,
                    self._llm_error_count,
                ]

            with open(csv_path, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(row)
        except OSError as exc:
            logger.debug("Failed to write telemetry CSV: %s", exc)

    def _status_writer_loop(self) -> None:
        """Background thread: write status.json and CSV every second."""
        csv_counter = 0
        while self._running:
            try:
                self._write_status_json()

                # Write CSV every 10 seconds
                csv_counter += 1
                if csv_counter >= 10:
                    self._write_csv_row()
                    csv_counter = 0

            except Exception as exc:
                logger.debug("Status writer error: %s", exc)

            time.sleep(STATUS_WRITE_INTERVAL)

    def __enter__(self) -> "Telemetry":
        self.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.stop()
