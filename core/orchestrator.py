"""
Main Orchestrator for the Dragon Universe AI Automation System.

Coordinates all modules in a real-time loop:
    1. Screen capture (vision)
    2. State detection (template matching + OCR + auto-calibration)
    3. Game state update (brain.game_state)
    4. State machine update (brain.state_machine)
    5. Strategic decisions (brain.decision_router -> FSM + LLM)
    6. Action execution (input.controller)
    7. Plugin hooks (core.plugin_system)
    8. Telemetry export (core.telemetry)
    9. Periodic server intel updates

Handles graceful shutdown, keyboard interrupts, and stats tracking.
Can operate in demo mode without the game running.
Supports an optional Streamlit dashboard via --dashboard flag.
"""

from __future__ import annotations

import asyncio
import importlib.util
import subprocess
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
from core.plugin_system import PluginManager
from core.telemetry import Telemetry

# ---------------------------------------------------------------------------
# Optional module imports — graceful degradation when dependencies missing
# ---------------------------------------------------------------------------
_input_module: Any = None
_server_intel_module: Any = None

try:
    from brain.decision_router import DecisionRouter
    _decision_router_module = True
except Exception:
    _decision_router_module = None

# Input controller
try:
    from input.controller import InputController
    _input_module = True
except Exception:
    _input_module = None

# Server intel
try:
    from server_intel.topic_query import ServerInfo, TopicQuerier
    _server_intel_module = True
except Exception:
    _server_intel_module = None

# Auto-calibrator
try:
    from vision.auto_calibrate import AutoCalibrator
    _auto_calibrate_module = True
except Exception:
    _auto_calibrate_module = None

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

    def move_direction(self, direction: str) -> None:
        pass

    def use_skill(self, slot: int) -> None:
        pass

    def transform(self) -> None:
        pass

    def power_up(self) -> None:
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


class _PlaceholderDecisionRouter:  # pragma: no cover
    """Placeholder decision router when brain module is unavailable."""

    def route(self, game_state: Any, context: Dict[str, Any] | None = None) -> Any:
        class _PlaceholderDecision:
            action = "idle"
            target = ""
            reasoning = "DecisionRouter unavailable"
            priority = 1
            source = "placeholder"
            def to_action(self):
                from brain.game_state import Action
                return Action(type_="idle", params={"reason": "no_router"})
            def to_dict(self):
                return {"action": "idle", "source": "placeholder"}
        return _PlaceholderDecision()

    def get_stats(self) -> Dict[str, Any]:
        return {}


# ---------------------------------------------------------------------------
# Progress reporter for startup
# ---------------------------------------------------------------------------


class _StartupProgress:
    """Reports startup progress with named stages."""

    STAGES: List[Tuple[str, str]] = [
        ("config", "Loading configuration"),
        ("logging", "Setting up logging"),
        ("input", "Initialising input controller"),
        ("server_intel", "Initialising server intel"),
        ("vision", "Initialising vision modules"),
        ("brain", "Initialising brain modules"),
        ("router", "Initialising decision router"),
        ("plugins", "Loading plugins"),
        ("telemetry", "Starting telemetry"),
        ("calibration", "Running auto-calibration"),
        ("ready", "Ready to start"),
    ]

    def __init__(self, logger: Any) -> None:
        self.logger = logger
        self.current = 0
        self.total = len(self.STAGES)
        self._start_time = time.time()

    def step(self, name: str | None = None) -> None:
        """Advance to the next (or named) startup stage."""
        if name is not None:
            for i, (key, _) in enumerate(self.STAGES):
                if key == name:
                    self.current = i
                    break
        else:
            self.current = min(self.current + 1, self.total - 1)

        key, description = self.STAGES[self.current]
        pct = int(100 * (self.current + 1) / self.total)
        elapsed = time.time() - self._start_time
        self.logger.info("[%2d%%] %s (%s)", pct, description, key)

    def done(self) -> None:
        """Mark startup as complete and log total time."""
        elapsed = time.time() - self._start_time
        self.logger.info("Startup complete in %.2fs", elapsed)


# ---------------------------------------------------------------------------
# DUOrchestrator
# ---------------------------------------------------------------------------


class DUOrchestrator:
    """Main orchestrator that coordinates all DU AI Automation System modules.

    Runs the main real-time loop that captures the screen, detects game state,
    makes strategic decisions, and executes actions. Handles graceful startup
    and shutdown, statistics tracking, plugin management, telemetry export,
    and demo mode when dependencies are missing.

    Args:
        config_path: Path to the YAML configuration file.
        dashboard: If True, auto-launch the Streamlit dashboard.
    """

    def __init__(
        self,
        config_path: str = "config.yaml",
        dashboard: bool = False,
    ) -> None:
        self.config = Config(config_path)
        self.logger = setup_logging(
            log_dir=self.config.get("logging.log_dir", "logs"),
            level=self.config.get("logging.level", "INFO"),
            max_log_files=self.config.get("logging.max_log_files", 10),
            console=True,
        )

        self._running: bool = False
        self._shutdown_event = threading.Event()

        # Target frame timing
        self._fps: int = self.config.fps
        self._frame_time_target: float = 1.0 / max(self._fps, 1)

        # Dashboard flag
        self._dashboard = dashboard
        self._dashboard_proc: Any = None

        # Startup progress reporter
        self._progress = _StartupProgress(self.logger)
        self._progress.step("config")
        self._progress.step("logging")

        # --- Telemetry (always available) ---
        self.telemetry = Telemetry(
            ring_capacity=1000,
            status_json_path=self.config.get("telemetry.status_json_path", "status.json"),
            csv_log_path=self.config.get("telemetry.csv_log_path", "metrics.csv"),
            auto_export_interval_s=self.config.get(
                "telemetry.auto_export_interval_s", 1.0
            ),
        )
        self._progress.step("telemetry")

        # --- Plugin Manager (always available) ---
        self.plugin_manager = PluginManager(
            plugin_dir=self.config.get("plugins.directory", "plugins")
        )
        self._load_plugins()
        self._progress.step("plugins")

        # --- Input controller ---
        self._progress.step("input")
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

        # Give anti-afk plugin a reference to the input controller
        anti_afk = self.plugin_manager.get_plugin("anti_afk")
        if anti_afk is not None:
            anti_afk.input_controller = self.input_controller

        # --- Server intel ---
        self._progress.step("server_intel")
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

        # --- Vision modules ---
        self._progress.step("vision")
        self.screen_capture: Any = None
        self.template_matcher: Any = None
        self.ocr_reader: Any = None
        self.auto_calibrator: Any = None
        self._try_init_vision()

        # --- Brain modules ---
        self._progress.step("brain")
        self.game_state: Any = None
        self.state_machine: Any = None
        self.llm_strategist: Any = None
        self._try_init_brain()

        # --- Decision Router ---
        self._progress.step("router")
        if _decision_router_module is not None and self.state_machine is not None:
            try:
                self.decision_router = DecisionRouter(
                    llm_agent=self.llm_strategist,
                    state_machine=self.state_machine,
                )
                self.logger.info("DecisionRouter initialized")
            except Exception as exc:
                self.logger.warning(
                    "Failed to initialize DecisionRouter: %s. Using placeholder.", exc
                )
                self.decision_router = _PlaceholderDecisionRouter()
        else:
            self.decision_router = _PlaceholderDecisionRouter()
            self.logger.info("DecisionRouter placeholder (brain module unavailable)")

        # --- Auto-calibration ---
        self._progress.step("calibration")
        if _auto_calibrate_module is not None:
            try:
                self.auto_calibrator = AutoCalibrator(stability_frames=5)
                self.logger.info("AutoCalibrator initialized")
            except Exception as exc:
                self.logger.warning("AutoCalibrator init failed: %s", exc)
                self.auto_calibrator = None
        else:
            self.logger.info("AutoCalibrator not available")
            self.auto_calibrator = None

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

        # Previous state for transition tracking
        self._previous_state: str = "IDLE"

        self._progress.step("ready")
        self._progress.done()

        self.logger.info(
            "DUOrchestrator initialized - fps=%d, human_likeness=%s, "
            "plugins=%s, telemetry=%s",
            self._fps,
            self.config.human_likeness,
            self.plugin_manager.loaded_plugins,
            "active",
        )

    # ------------------------------------------------------------------
    # Optional module initialisation (with graceful fallback)
    # ------------------------------------------------------------------

    def _try_init_vision(self) -> None:
        """Attempt to initialise vision modules with graceful fallback."""
        # Screen capture
        try:
            from vision.capture import ScreenCapture
            self.screen_capture = ScreenCapture(target_fps=self._fps)
            self.logger.info("ScreenCapture initialized")
        except Exception as exc:
            self.logger.warning("ScreenCapture unavailable: %s", exc)
            self.screen_capture = None

        # Template matcher
        try:
            from vision.matcher import TemplateMatcher
            self.template_matcher = TemplateMatcher(
                templates_dir=self.config.get("vision.templates_dir", "assets/templates")
            )
            self.template_matcher.load_default_templates()
            self.logger.info("TemplateMatcher initialized")
        except Exception as exc:
            self.logger.warning("TemplateMatcher unavailable: %s", exc)
            self.template_matcher = None

        # OCR reader
        try:
            from vision.ocr_reader import OCRReader
            self.ocr_reader = OCRReader(
                use_gpu=self.config.get("vision.use_gpu_for_ocr", True)
            )
            self.logger.info("OCRReader initialized")
        except Exception as exc:
            self.logger.warning("OCRReader unavailable: %s", exc)
            self.ocr_reader = None

    def _try_init_brain(self) -> None:
        """Attempt to initialise brain modules with graceful fallback."""
        # Game state
        try:
            from brain.game_state import GameState
            self.game_state = GameState()
            self.logger.info("GameState initialized")
        except Exception as exc:
            self.logger.warning("GameState unavailable: %s", exc)
            self.game_state = None

        # State machine
        try:
            from brain.state_machine import GameStateMachine
            self.state_machine = GameStateMachine()
            self.logger.info("GameStateMachine initialized")
        except Exception as exc:
            self.logger.warning("GameStateMachine unavailable: %s", exc)
            self.state_machine = None

        # LLM strategist
        try:
            from brain.llm_agent import LLMStrategist
            self.llm_strategist = LLMStrategist(
                api_key=self.config.get("api_keys.anthropic")
                or self.config.get("api_keys.openai"),
                model=self.config.llm_model,
            )
            self.logger.info("LLMStrategist initialized (model=%s)", self.config.llm_model)
        except Exception as exc:
            self.logger.warning("LLMStrategist unavailable: %s", exc)
            self.llm_strategist = None

    def _load_plugins(self) -> None:
        """Discover and load all plugins from the plugin directory."""
        try:
            discovered = self.plugin_manager.discover_plugins()
            if discovered:
                loaded = self.plugin_manager.load_all()
                self.logger.info(
                    "Plugins: %d discovered, %d loaded (%s)",
                    len(discovered),
                    loaded,
                    ", ".join(self.plugin_manager.loaded_plugins),
                )
            else:
                self.logger.info("No plugins discovered in %s", self.plugin_manager._plugin_dir)
        except Exception as exc:
            self.logger.warning("Plugin loading failed: %s", exc)

    # ------------------------------------------------------------------
    # Dashboard
    # ------------------------------------------------------------------

    def _launch_dashboard(self) -> None:
        """Launch the Streamlit dashboard in a background process."""
        dashboard_script = self.config.get("dashboard.script_path", "dashboard/app.py")
        if not __import__("os").path.exists(dashboard_script):
            self.logger.warning("Dashboard script not found: %s", dashboard_script)
            return

        try:
            self._dashboard_proc = subprocess.Popen(
                [sys.executable, "-m", "streamlit", "run", dashboard_script],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.logger.info(
                "Dashboard launched (PID=%d)",
                self._dashboard_proc.pid,
            )
        except Exception as exc:
            self.logger.warning("Failed to launch dashboard: %s", exc)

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

        # Launch dashboard if requested
        if self._dashboard:
            self._launch_dashboard()

        # Notify plugins
        self.plugin_manager.hook("on_startup", self)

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

        # Notify plugins
        self.plugin_manager.hook("on_shutdown")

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

        # Final telemetry export
        try:
            self.telemetry.write_status_json()
            self.telemetry.write_csv_log()
        except Exception as exc:
            self.logger.debug("Final telemetry export error: %s", exc)

        # Kill dashboard if running
        if self._dashboard_proc is not None:
            try:
                self._dashboard_proc.terminate()
                self.logger.info("Dashboard process terminated")
            except Exception as exc:
                self.logger.debug("Dashboard kill error: %s", exc)

        self.logger.info(
            "Shutdown complete - uptime=%.1fs, total_frames=%d",
            self.telemetry.uptime_seconds,
            self.telemetry.total_frames,
        )

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------
    def _main_loop(self) -> None:
        """Core real-time loop running at the target FPS."""
        while self._running and not self._shutdown_event.is_set():
            loop_start = time.perf_counter()
            frame_time_ms = 0.0
            decision_source = ""
            decision_latency_ms = 0.0
            current_state = self._previous_state

            try:
                # 1. Capture screen
                frame = self._capture_screen()
                self.telemetry.record_screen_capture()

                # 2. Auto-calibrate (if enabled and vision available)
                calibration = self._run_auto_calibration(frame)

                # 3. Detect state (template matching + OCR)
                detections = self._detect_state(frame)

                # 4. Update game state
                self._update_game_state(frame, detections)

                # 5. Update state machine
                current_state = self._update_state_machine()

                # 6. Route and get decision (FSM + LLM via DecisionRouter)
                decision_start = time.perf_counter()
                strategy, source = self._get_routed_decision(current_state)
                decision_latency_ms = (time.perf_counter() - decision_start) * 1000.0
                decision_source = source

                # 7. Execute actions
                self._execute_actions(current_state, strategy)

                # 8. Plugin on_tick hooks
                if self.game_state is not None:
                    self.plugin_manager.hook("on_tick", self.game_state)

                # 9. Periodic tasks (server intel, telemetry)
                self._run_periodic_tasks()

            except Exception as exc:
                self.logger.error("Error in main loop iteration: %s", exc)
                self.logger.debug(traceback.format_exc())
                self.telemetry.record_error(category="general")

            # Frame timing control
            elapsed = time.perf_counter() - loop_start
            frame_time_ms = elapsed * 1000.0
            actual_fps = 1000.0 / max(frame_time_ms, 0.001)

            # Record telemetry
            self.telemetry.record_frame(
                frame_time_ms=frame_time_ms,
                fps=actual_fps,
                state=current_state,
                decision_source=decision_source,
                decision_latency_ms=decision_latency_ms,
            )
            if decision_source:
                self.telemetry.record_decision(
                    source=decision_source,
                    latency_ms=decision_latency_ms,
                )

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
                self.telemetry.record_error(category="vision")
        return None

    # ------------------------------------------------------------------
    # Step 2: Auto-calibration
    # ------------------------------------------------------------------
    def _run_auto_calibration(
        self, frame: Optional[Any]
    ) -> Optional[Any]:
        """Run auto-calibration if enabled and frame is available.

        Returns:
            UICalibration object or None.
        """
        if self.auto_calibrator is None or frame is None:
            return None

        try:
            calibration = self.auto_calibrator.calibrate(frame)
            if calibration.is_fully_calibrated:
                self.logger.debug(
                    "Auto-calibration: health=%s energy=%s conf=%.2f",
                    calibration.health_bar_rect,
                    calibration.energy_bar_rect,
                    calibration.overall_confidence,
                )
            return calibration
        except Exception as exc:
            self.logger.debug("Auto-calibration error: %s", exc)
            return None

    # ------------------------------------------------------------------
    # Step 3: State detection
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
                self.telemetry.record_template_match()
            except Exception as exc:
                self.logger.debug("Template matching error: %s", exc)
                self.telemetry.record_error(category="vision")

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
                self.telemetry.record_ocr_read()
            except Exception as exc:
                self.logger.debug("OCR error: %s", exc)
                self.telemetry.record_error(category="vision")

        return detections

    # ------------------------------------------------------------------
    # Step 4: Update game state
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

                # Notify plugins of frame capture
                if frame is not None:
                    self.plugin_manager.hook("on_frame_captured", frame)

            except Exception as exc:
                self.logger.debug("Game state update error: %s", exc)
        else:
            # Maintain minimal internal state for demo mode
            pass

    # ------------------------------------------------------------------
    # Step 5: Update state machine
    # ------------------------------------------------------------------
    def _update_state_machine(self) -> str:
        """Update the rule-based state machine and return current state.

        Detects state transitions and notifies plugins.

        Returns:
            Current state name (e.g., "IDLE", "TRAINING", "COMBAT").
        """
        if self.state_machine is not None and self.game_state is not None:
            try:
                previous = self.state_machine.current_state
                current = self.state_machine.update(self.game_state)

                # Detect and record transitions
                if current != previous and current != self._previous_state:
                    self.telemetry.record_state_transition(previous, current)

                    # Notify plugins
                    if previous == "IDLE" and current == "COMBAT":
                        self.plugin_manager.hook("on_combat_start", self.game_state)
                    elif previous == "COMBAT" and current != "COMBAT":
                        self.plugin_manager.hook("on_combat_end", self.game_state)

                    # Check for level-up (tier changed)
                    if hasattr(self.game_state, "tier"):
                        tier = getattr(self.game_state, "tier", 0)
                        self.plugin_manager.hook("on_level_up", tier, self.game_state)

                    self.plugin_manager.hook(
                        "on_state_change", previous, current, self.game_state
                    )

                self._previous_state = current
                return current
            except Exception as exc:
                self.logger.debug("State machine error: %s", exc)

        return self._previous_state

    # ------------------------------------------------------------------
    # Step 6: Routed strategic decisions (FSM + LLM)
    # ------------------------------------------------------------------
    def _get_routed_decision(
        self, current_state: str
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        """Get a decision via the DecisionRouter (FSM + LLM merge).

        Args:
            current_state: Current FSM state name.

        Returns:
            Tuple of (strategy_dict, source_string).
        """
        now = time.time()

        # Check if LLM strategy update is due
        if now - self._last_strategy_update >= self._strategy_interval:
            self._last_strategy_update = now
            if self.llm_strategist is not None and self.game_state is not None:
                try:
                    future = self._executor.submit(
                        self._async_strategy_call, self.game_state
                    )
                except Exception as exc:
                    self.logger.debug("Strategy submission error: %s", exc)

        # Route decision
        if self.decision_router is not None and self.game_state is not None:
            try:
                decision = self.decision_router.route(
                    self.game_state,
                    context={
                        "in_combat": self.game_state.combat_active,
                        "llm_available": self.llm_strategist is not None,
                    },
                )

                # Notify plugins
                self.plugin_manager.hook("on_decision", decision, self.game_state)
                if hasattr(decision, "llm_action") and decision.llm_action is not None:
                    self.plugin_manager.hook(
                        "on_strategy_update", decision, self.game_state
                    )

                # Convert to dict for action execution
                strategy = {
                    "action": getattr(decision, "action", "idle"),
                    "target": getattr(decision, "target", ""),
                    "reasoning": getattr(decision, "reasoning", ""),
                    "priority": getattr(decision, "priority", 5),
                }

                # Update cached strategy
                self._latest_strategy = strategy

                source = getattr(decision, "source", "fsm")
                return strategy, source

            except Exception as exc:
                self.logger.debug("Decision routing error: %s", exc)

        # Fallback: use cached strategy
        if self._latest_strategy is not None:
            return self._latest_strategy, "cached"

        return None, ""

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
            self.telemetry.record_llm_call(success=True)
        except Exception as exc:
            self.logger.debug("LLM strategy call error: %s", exc)
            self.telemetry.record_llm_call(success=False)

    # ------------------------------------------------------------------
    # Step 7: Execute actions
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
    # Step 8: Periodic tasks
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
                "Server %s:%s - players=%s, status=%s",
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
        telemetry_stats = self.telemetry.get_summary()
        router_stats = (
            self.decision_router.get_stats()
            if hasattr(self.decision_router, "get_stats")
            else {}
        )
        plugin_stats = self.plugin_manager.get_stats()

        return {
            "running": self._running,
            "telemetry": telemetry_stats,
            "decision_router": router_stats,
            "plugins": plugin_stats,
            "config": {
                "fps": self._fps,
                "human_likeness": self.config.human_likeness,
                "llm_model": self.config.llm_model,
            },
            "modules": {
                "input": _input_module is not None,
                "server_intel": _server_intel_module is not None,
                "decision_router": _decision_router_module is not None,
                "auto_calibrate": _auto_calibrate_module is not None,
                "vision_capture": self.screen_capture is not None,
                "vision_matcher": self.template_matcher is not None,
                "vision_ocr": self.ocr_reader is not None,
                "vision_auto_calibrate": self.auto_calibrator is not None,
                "brain_state": self.state_machine is not None,
                "brain_llm": self.llm_strategist is not None,
            },
            "latest_strategy": self._latest_strategy,
        }
