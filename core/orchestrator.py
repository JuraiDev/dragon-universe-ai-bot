"""
Main Orchestrator for the Dragon Universe AI Automation System.

Coordinates all modules in a real-time loop:
    1. Screen capture (vision)
    2. State detection (template matching + OCR)
    3. Game state update (brain.game_state)
    4. State machine update (brain.state_machine)
    5. Strategic decisions (brain.llm_agent, async)
    6. Action execution (input.controller)
    7. Periodic server intel updates

Handles graceful shutdown, keyboard interrupts, and stats tracking.
Can operate in demo mode without the game running.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Import core modules (always available)
# ---------------------------------------------------------------------------
from core.config import Config
from core.logger import get_logger, setup_logging

# ---------------------------------------------------------------------------
# Optional module imports — graceful degradation when dependencies missing
# ---------------------------------------------------------------------------
_input_module: Any = None
_server_intel_module: Any = None

# Input controller
if importlib.util.find_spec("pydirectinput") and importlib.util.find_spec("win32gui"):
    try:
        from input.controller import InputController
        _input_module = True
    except Exception:
        _input_module = None
else:
    _input_module = None

# Server intel
if importlib.util.find_spec("socket"):
    try:
        from server_intel.topic_query import ServerInfo, TopicQuerier
        _server_intel_module = True
    except Exception:
        _server_intel_module = None
else:
    _server_intel_module = None

# ---------------------------------------------------------------------------
# Placeholder / demo implementations for missing dependencies
# ---------------------------------------------------------------------------


class _PlaceholderInputController:  # pragma: no cover
    """Placeholder input controller for demo/testing without PyDirectInput."""

    DU_KEYS: Dict[str, Any] = {}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def focus_game_window(self) -> bool:
        return False

    def press_key(self, key: str, duration_ms: Optional[float] = None) -> None:
        pass

    def hold_key(self, key: str) -> None:
        pass

    def release_key(self, key: str) -> None:
        pass

    def press_combo(self, keys: List[str]) -> None:
        pass

    def move_mouse(self, x: int, y: int, duration: float = 0.3) -> None:
        pass

    def click(self, x: Optional[int] = None, y: Optional[int] = None) -> None:
        pass

    def type_text(self, text: str) -> None:
        pass

    def send_command(self, command: str) -> None:
        pass

    def reset(self) -> None:
        pass

    def is_emergency_stopped(self) -> bool:
        return False

    def clear_emergency_stop(self) -> None:
        pass


class _PlaceholderTopicQuerier:  # pragma: no cover
    """Placeholder server intel for demo/testing without sockets."""

    def query_server(self, ip: str, port: int, query: str = "?status") -> Dict[str, Any]:
        return {}

    def get_player_list(self, ip: str, port: int) -> List[str]:
        return []

    def find_du_servers(self) -> List[Any]:
        return []

    def monitor_popularity(self, ip: str, port: int, interval: int = 60) -> None:
        pass

    def stop_monitor(self, ip: str, port: int) -> None:
        pass

    def stop_all_monitors(self) -> None:
        pass

    def get_popularity_history(self, ip: str, port: int) -> List[Dict[str, Any]]:
        return []


# ---------------------------------------------------------------------------
# Stats tracking
# ---------------------------------------------------------------------------
class _LoopStats:
    """Tracks performance statistics for the main loop."""

    def __init__(self) -> None:
        self.frame_count: int = 0
        self.decision_count: int = 0
        self.start_time: float = time.time()
        self.last_fps_update: float = time.time()
        self.current_fps: float = 0.0
        self.avg_frame_time_ms: float = 0.0
        self._frame_times: List[float] = []
        self._decisions_last_minute: int = 0
        self._last_decision_reset: float = time.time()

    def record_frame(self, frame_time_s: float) -> None:
        """Record metrics for one completed loop iteration."""
        self.frame_count += 1
        self._frame_times.append(frame_time_s)

        # Keep only last 60 frame times for rolling average
        if len(self._frame_times) > 60:
            self._frame_times.pop(0)

        # Update FPS every second
        now = time.time()
        if now - self.last_fps_update >= 1.0:
            elapsed = now - self.last_fps_update
            self.current_fps = self.frame_count / max(elapsed, 0.001)
            self.frame_count = 0
            self.last_fps_update = now

        # Update average frame time
        if self._frame_times:
            self.avg_frame_time_ms = sum(self._frame_times) / len(self._frame_times) * 1000.0

    def record_decision(self) -> None:
        """Record that a strategic decision was made."""
        self.decision_count += 1
        self._decisions_last_minute += 1

    @property
    def uptime_seconds(self) -> float:
        return time.time() - self.start_time

    @property
    def decisions_per_minute(self) -> float:
        now = time.time()
        elapsed = now - self._last_decision_reset
        if elapsed >= 60.0:
            dpm = self._decisions_last_minute / (elapsed / 60.0)
            self._decisions_last_minute = 0
            self._last_decision_reset = now
            return dpm
        return self._decisions_last_minute / max(elapsed / 60.0, 0.001)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "fps": round(self.current_fps, 1),
            "avg_frame_time_ms": round(self.avg_frame_time_ms, 2),
            "total_decisions": self.decision_count,
            "decisions_per_minute": round(self.decisions_per_minute, 1),
            "uptime_seconds": round(self.uptime_seconds, 1),
        }


# ---------------------------------------------------------------------------
# DUOrchestrator
# ---------------------------------------------------------------------------


class DUOrchestrator:
    """Main orchestrator that coordinates all DU AI Automation System modules.

    Runs the main real-time loop that captures the screen, detects game state,
    makes strategic decisions, and executes actions. Handles graceful startup
    and shutdown, statistics tracking, and demo mode when dependencies are missing.

    Args:
        config_path: Path to the YAML configuration file.
    """

    def __init__(self, config_path: str = "config.yaml") -> None:
        self.config = Config(config_path)
        self.logger = setup_logging(
            log_dir=self.config.get("logging.log_dir", "logs"),
            level=self.config.get("logging.level", "INFO"),
            max_log_files=self.config.get("logging.max_log_files", 10),
            console=True,
        )

        self._running: bool = False
        self._shutdown_event = threading.Event()
        self._stats = _LoopStats()

        # Target frame timing
        self._fps: int = self.config.fps
        self._frame_time_target: float = 1.0 / max(self._fps, 1)

        # --- Initialize modules (with graceful fallback) ---

        # Input controller
        if _input_module is not None:
            try:
                likeness = self.config.human_likeness
                randomize = likeness in ("medium", "high")
                self.input_controller: Any = InputController(
                    randomize=randomize,
                    safety_check=True,
                    window_title=self.config.game_window_title,
                )
                self.logger.info(
                    "InputController initialized (randomize=%s)", randomize
                )
            except Exception as exc:
                self.logger.warning(
                    "Failed to initialize InputController: %s. Using placeholder.", exc
                )
                self.input_controller = _PlaceholderInputController()
        else:
            self.logger.warning(
                "pydirectinput/pywin32 not available. Input disabled (demo mode)."
            )
            self.input_controller = _PlaceholderInputController()

        # Server intel
        if _server_intel_module is not None:
            try:
                self.server_querier: Any = TopicQuerier()
                self.logger.info("TopicQuerier initialized")
            except Exception as exc:
                self.logger.warning(
                    "Failed to initialize TopicQuerier: %s. Using placeholder.", exc
                )
                self.server_querier = _PlaceholderTopicQuerier()
        else:
            self.logger.warning("socket module unavailable. Server intel disabled.")
            self.server_querier = _PlaceholderTopicQuerier()

        # Vision placeholders (brain module may not exist yet)
        self.screen_capture: Any = None
        self.template_matcher: Any = None
        self.ocr_reader: Any = None

        # Brain placeholders
        self.game_state: Any = None
        self.state_machine: Any = None
        self.llm_strategist: Any = None

        # Thread pool for async LLM calls
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="du_bot_")

        # Timers for periodic tasks
        self._last_server_update: float = 0.0
        self._last_strategy_update: float = 0.0
        self._strategy_interval: float = self.config.get(
            "brain.llm_strategy_interval_seconds", 5.0
        )
        self._server_interval: float = self.config.get(
            "server_intel.monitor_interval_seconds", 60.0
        )

        # Latest LLM decision cache
        self._latest_strategy: Optional[Dict[str, Any]] = None

        self.logger.info(
            "DUOrchestrator initialized — fps=%d, human_likeness=%s",
            self._fps,
            self.config.human_likeness,
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Start the main automation loop.

        Runs until ``stop()`` is called or a keyboard interrupt is received.
        """
        if self._running:
            self.logger.warning("Orchestrator is already running.")
            return

        self._running = True
        self._shutdown_event.clear()
        self.logger.info("Starting DU AI Automation System main loop...")

        # Try to focus the game window
        try:
            focused = self.input_controller.focus_game_window()
            if focused:
                self.logger.info("Game window focused successfully.")
            else:
                self.logger.info(
                    "Game window not found (running in demo/test mode)."
                )
        except Exception as exc:
            self.logger.warning("Could not focus game window: %s", exc)

        # Main loop
        try:
            self._main_loop()
        except KeyboardInterrupt:
            self.logger.info("Keyboard interrupt received.")
        except Exception as exc:
            self.logger.error("Fatal error in main loop: %s", exc)
            self.logger.debug(traceback.format_exc())
        finally:
            self.stop()

    def stop(self) -> None:
        """Gracefully shut down all modules and clean up resources."""
        if not self._running:
            return

        self.logger.info("Shutting down DU AI Automation System...")
        self._running = False
        self._shutdown_event.set()

        # Release held keys
        try:
            self.input_controller.reset()
        except Exception as exc:
            self.logger.debug("Input reset error: %s", exc)

        # Stop server monitors
        try:
            self.server_querier.stop_all_monitors()
        except Exception as exc:
            self.logger.debug("Server monitor stop error: %s", exc)

        # Shutdown thread pool
        self._executor.shutdown(wait=False)

        self.logger.info(
            "Shutdown complete — uptime=%.1fs, total_decisions=%d",
            self._stats.uptime_seconds,
            self._stats.decision_count,
        )

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------
    def _main_loop(self) -> None:
        """Core real-time loop running at the target FPS."""
        while self._running and not self._shutdown_event.is_set():
            loop_start = time.perf_counter()

            try:
                # 1. Capture screen
                frame = self._capture_screen()

                # 2. Detect state (template matching + OCR)
                detections = self._detect_state(frame)

                # 3. Update game state
                self._update_game_state(frame, detections)

                # 4. Update state machine
                current_state = self._update_state_machine()

                # 5. Get strategic decision (async, non-blocking)
                strategy = self._get_strategy()

                # 6. Execute actions
                self._execute_actions(current_state, strategy)

                # 7. Periodic tasks (server intel)
                self._run_periodic_tasks()

            except Exception as exc:
                self.logger.error("Error in main loop iteration: %s", exc)
                self.logger.debug(traceback.format_exc())

            # Frame timing control
            elapsed = time.perf_counter() - loop_start
            self._stats.record_frame(elapsed)

            sleep_time = self._frame_time_target - elapsed
            if sleep_time > 0.001:
                time.sleep(sleep_time)

    # ------------------------------------------------------------------
    # Step 1: Screen capture
    # ------------------------------------------------------------------
    def _capture_screen(self) -> Optional[Any]:
        """Capture the latest frame from the game window.

        Returns:
            Numpy array (BGR) or None if capture is unavailable.
        """
        if self.screen_capture is not None:
            try:
                return self.screen_capture.get_latest_frame()
            except Exception as exc:
                self.logger.debug("Screen capture error: %s", exc)
        return None

    # ------------------------------------------------------------------
    # Step 2: State detection
    # ------------------------------------------------------------------
    def _detect_state(self, frame: Optional[Any]) -> Dict[str, Any]:
        """Run template matching and OCR on the captured frame.

        Returns:
            Dictionary with detection results.
        """
        detections: Dict[str, Any] = {
            "templates": {},
            "health": None,
            "energy": None,
            "chat": [],
            "text_regions": {},
        }

        if frame is None:
            return detections

        # Template matching
        if self.template_matcher is not None:
            try:
                template_names = [
                    "health_bar",
                    "energy_bar",
                    "chat_box",
                    "menu_button",
                    "enemy_indicator",
                    "npc_indicator",
                    "training_icon",
                ]
                for name in template_names:
                    result = self.template_matcher.find_single(
                        name, frame, threshold=self.config.template_threshold
                    )
                    if result is not None:
                        detections["templates"][name] = result
            except Exception as exc:
                self.logger.debug("Template matching error: %s", exc)

        # OCR
        if self.ocr_reader is not None:
            try:
                health = self.ocr_reader.read_health(frame)
                if health:
                    detections["health"] = health

                energy = self.ocr_reader.read_energy(frame)
                if energy:
                    detections["energy"] = energy

                chat = self.ocr_reader.read_chat(frame)
                detections["chat"] = chat
            except Exception as exc:
                self.logger.debug("OCR error: %s", exc)

        return detections

    # ------------------------------------------------------------------
    # Step 3: Update game state
    # ------------------------------------------------------------------
    def _update_game_state(
        self,
        frame: Optional[Any],
        detections: Dict[str, Any],
    ) -> None:
        """Update the unified game state from detection results.

        Falls back to placeholder state when the brain module is not available.
        """
        if self.game_state is not None:
            try:
                self.game_state.update(frame, detections)
            except Exception as exc:
                self.logger.debug("Game state update error: %s", exc)
        else:
            # Maintain minimal internal state for demo mode
            pass

    # ------------------------------------------------------------------
    # Step 4: Update state machine
    # ------------------------------------------------------------------
    def _update_state_machine(self) -> str:
        """Update the rule-based state machine and return current state.

        Returns:
            Current state name (e.g., "IDLE", "TRAINING", "COMBAT").
        """
        if self.state_machine is not None and self.game_state is not None:
            try:
                return self.state_machine.update(self.game_state)
            except Exception as exc:
                self.logger.debug("State machine error: %s", exc)
        return "IDLE"

    # ------------------------------------------------------------------
    # Step 5: Strategic decisions (async)
    # ------------------------------------------------------------------
    def _get_strategy(self) -> Optional[Dict[str, Any]]:
        """Get the latest strategic decision.

        The LLM strategist runs on a background thread so it never blocks
        the main loop. Returns the most recent cached decision.

        Returns:
            Strategy decision dict or None.
        """
        now = time.time()
        if now - self._last_strategy_update < self._strategy_interval:
            return self._latest_strategy

        self._last_strategy_update = now

        if self.llm_strategist is not None and self.game_state is not None:
            try:
                future = self._executor.submit(
                    self._async_strategy_call, self.game_state
                )
                # Don't block; the result will be available next frame
            except Exception as exc:
                self.logger.debug("Strategy submission error: %s", exc)

        return self._latest_strategy

    def _async_strategy_call(self, game_state: Any) -> None:
        """Run an LLM strategy call in the background thread pool."""
        try:
            decision = self.llm_strategist.get_strategy(
                game_state,
                history=[],  # Could pass recent history here
            )
            self._latest_strategy = {
                "action": getattr(decision, "action", "idle"),
                "target": getattr(decision, "target", ""),
                "reasoning": getattr(decision, "reasoning", ""),
                "priority": getattr(decision, "priority", 5),
            }
            self._stats.record_decision()
        except Exception as exc:
            self.logger.debug("LLM strategy call error: %s", exc)

    # ------------------------------------------------------------------
    # Step 6: Execute actions
    # ------------------------------------------------------------------
    def _execute_actions(
        self,
        current_state: str,
        strategy: Optional[Dict[str, Any]],
    ) -> None:
        """Execute input actions based on the current state and strategy.

        In demo mode, this logs actions without sending real input.
        """
        if strategy is None:
            return

        action = strategy.get("action", "idle")
        target = strategy.get("target", "")
        priority = strategy.get("priority", 5)

        # Skip low-priority actions unless we're idle
        if priority < 4 and current_state not in ("IDLE", "EXPLORING"):
            return

        self.logger.debug(
            "Executing action: state=%s, action=%s, target=%s, priority=%d",
            current_state,
            action,
            target,
            priority,
        )

        try:
            if action == "move":
                self.input_controller.move_direction(target)
            elif action == "skill":
                try:
                    slot = int(target)
                    self.input_controller.use_skill(slot)
                except ValueError:
                    pass
            elif action == "transform":
                self.input_controller.transform()
            elif action == "power_up":
                self.input_controller.power_up()
            elif action == "command":
                self.input_controller.send_command(target)
            elif action == "click":
                # Parse "x,y" target
                try:
                    x, y = map(int, target.split(","))
                    self.input_controller.click(x, y)
                except (ValueError, AttributeError):
                    self.input_controller.click()
            elif action == "flee":
                # Run in a random direction
                import random
                dirs = ["up", "down", "left", "right"]
                self.input_controller.move_direction(random.choice(dirs))
            # "idle" and unrecognized actions require no input
        except Exception as exc:
            self.logger.debug("Action execution error: %s", exc)

    # ------------------------------------------------------------------
    # Step 7: Periodic tasks
    # ------------------------------------------------------------------
    def _run_periodic_tasks(self) -> None:
        """Run tasks that don't need to execute every frame."""
        now = time.time()

        # Server intel update (every N seconds)
        if now - self._last_server_update >= self._server_interval:
            self._last_server_update = now
            try:
                if self.config.get("server_intel.enabled", True):
                    self._update_server_intel()
            except Exception as exc:
                self.logger.debug("Server intel update error: %s", exc)

    def _update_server_intel(self) -> None:
        """Query the default server for status information."""
        ip = self.config.get("server_intel.default_server_ip", "")
        port = self.config.get("server_intel.default_server_port", 5000)

        if not ip:
            # No default server configured; try discovery
            try:
                servers = self.server_querier.find_du_servers()
                if servers:
                    self.logger.info("Discovered %d server(s)", len(servers))
                    for s in servers[:3]:
                        self.logger.info("  %s", s)
            except Exception as exc:
                self.logger.debug("Server discovery error: %s", exc)
            return

        try:
            status = self.server_querier.query_server(ip, port)
            players = status.get("players", "?")
            self.logger.info(
                "Server %s:%s — players=%s, status=%s",
                ip,
                port,
                players,
                "online" if status else "offline",
            )
        except Exception as exc:
            self.logger.debug("Server query error: %s", exc)

    # ------------------------------------------------------------------
    # Public status
    # ------------------------------------------------------------------
    def get_status(self) -> Dict[str, Any]:
        """Return the current system status.

        Returns:
            Dictionary with stats, current state, and module availability.
        """
        return {
            "running": self._running,
            "stats": self._stats.to_dict(),
            "config": {
                "fps": self._fps,
                "human_likeness": self.config.human_likeness,
                "llm_model": self.config.llm_model,
            },
            "modules": {
                "input": _input_module is not None,
                "server_intel": _server_intel_module is not None,
                "vision_capture": self.screen_capture is not None,
                "vision_matcher": self.template_matcher is not None,
                "vision_ocr": self.ocr_reader is not None,
                "brain_state": self.state_machine is not None,
                "brain_llm": self.llm_strategist is not None,
            },
            "latest_strategy": self._latest_strategy,
        }
