"""
Main Orchestrator for the Dragon Universe AI Automation System (V3).

Coordinates all modules in a real-time loop:
    1. Process memory reading (memory.process_scanner + state_extractor)
    2. State extraction (pointer chains, calibration, live memory values)
    3. Game state update (brain.game_state)
    4. State machine update (brain.state_machine)
    5. Strategic decisions (brain.decision_router -> FSM + LLM)
    6. Action execution (input.controller)
    7. Plugin hooks (core.plugin_system)
    8. Telemetry export (core.telemetry)
    9. Periodic server intel updates

V3 replaces V2's screenshot-based vision pipeline (BetterCam/MSS + OpenCV +
PaddleOCR) with direct process memory access. This eliminates OCR errors,
template matching overhead, and capture latency. The bot reads exact
numerical values straight from the game's memory.

Handles graceful shutdown, keyboard interrupts, and stats tracking.
Can operate in demo mode without the game running.
Supports an optional Streamlit dashboard via --dashboard flag.
"""

from __future__ import annotations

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
_memory_module: Any = None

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

# Memory reader (V3 — replaces vision)
try:
    from memory.process_scanner import ProcessScanner
    from memory.state_extractor import StateExtractor
    from memory.pointer_chain import ChainResolver
    _memory_module = True
except Exception:
    _memory_module = None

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


class _PlaceholderProcessScanner:  # pragma: no cover
    """Placeholder memory scanner for demo/testing without Windows APIs."""

    def find_process(self, name: str = "dreamseeker.exe") -> int | None:
        return None

    def open_process(self, pid: int) -> int | None:
        return None

    def close_process(self, handle: int) -> None:
        pass

    def read_memory(self, address: int, size: int) -> bytes | None:
        return None

    def read_int32(self, address: int) -> int | None:
        return None

    def read_float(self, address: int) -> float | None:
        return None

    def read_string(self, address: int, max_length: int = 256) -> str | None:
        return None

    def get_module_base(self, module_name: str) -> int | None:
        return None


class _PlaceholderStateExtractor:  # pragma: no cover
    """Placeholder state extractor for demo/testing."""

    def __init__(self, process: Any, config: Any = None) -> None:
        pass

    def calibrate(self) -> Any:
        return None

    def is_calibrated(self) -> bool:
        return False

    def load_calibration(self, path: str) -> bool:
        return False

    def save_calibration(self, path: str) -> None:
        pass

    def get_player_state(self) -> Dict[str, Any]:
        return {}

    def get_health(self) -> tuple[int, int] | None:
        return None

    def get_ki(self) -> tuple[int, int] | None:
        return None

    def get_bp(self) -> int | None:
        return None

    def get_tier(self) -> int | None:
        return None

    def get_stats(self) -> Dict[str, Any] | None:
        return None

    def get_location(self) -> Dict[str, Any] | None:
        return None

    def is_in_combat(self) -> bool:
        return False

    def get_nearby_entities(self) -> List[Dict[str, Any]]:
        return []

    def get_chat_messages(self, count: int = 10) -> List[str]:
        return []

    def is_menu_open(self) -> bool:
        return False

    def is_flying(self) -> bool:
        return False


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
        ("memory", "Initialising memory reader"),
        ("brain", "Initialising brain modules"),
        ("router", "Initialising decision router"),
        ("plugins", "Loading plugins"),
        ("telemetry", "Starting telemetry"),
        ("calibration", "Loading memory calibration"),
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
    """Main orchestrator that coordinates all DU AI Automation System modules (V3).

    Runs the main real-time loop that reads process memory, extracts game state,
    makes strategic decisions, and executes actions. Handles graceful startup
    and shutdown, statistics tracking, plugin management, telemetry export,
    and demo mode when dependencies are missing.

    V3 Architecture:
        - ProcessScanner finds and opens dreamseeker.exe
        - StateExtractor reads memory via pointer chains for exact values
        - No screenshots, no CV, no OCR — direct memory access

    Args:
        config_path: Path to the YAML configuration file.
        dashboard: If True, auto-launch the Streamlit dashboard.
        calibration_path: Optional path to a saved calibration JSON file.
    """

    def __init__(
        self,
        config_path: str = "config.yaml",
        dashboard: bool = False,
        calibration_path: Optional[str] = None,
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

        # Calibration path (V3)
        self._calibration_path = calibration_path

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
                self.logger.warning("InputController unavailable: %s", exc)
                self.input_controller = _PlaceholderInputController()
        else:
            self.input_controller = _PlaceholderInputController()

        # --- Server intel ---
        self._progress.step("server_intel")
        if _server_intel_module is not None:
            try:
                self.server_querier = TopicQuerier()
                self.logger.info("TopicQuerier initialized")
            except Exception as exc:
                self.logger.warning("TopicQuerier unavailable: %s", exc)
                self.server_querier = _PlaceholderTopicQuerier()
        else:
            self.server_querier = _PlaceholderTopicQuerier()

        # --- Memory reader (V3 — replaces vision) ---
        self._progress.step("memory")
        self.process_scanner: Any = None
        self.state_extractor: Any = None
        self.chain_resolver: Any = None
        self._memory_read_latency_ms: float = 0.0
        self._memory_read_count: int = 0
        self._memory_read_success: int = 0
        self._init_memory_reader()

        # --- Brain modules ---
        self._progress.step("brain")
        self.game_state = None
        self.state_machine = None
        self.llm_strategist = None
        self._try_init_brain()

        # --- Decision Router ---
        self._progress.step("router")
        if _decision_router_module is not None and self.game_state is not None:
            try:
                self.decision_router = DecisionRouter(self.config)
                self.logger.info("DecisionRouter initialized")
            except Exception as exc:
                self.logger.warning("DecisionRouter unavailable: %s", exc)
                self.decision_router = _PlaceholderDecisionRouter()
        else:
            self.decision_router = _PlaceholderDecisionRouter()

        # Thread pool for async tasks
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="orchestrator")

        # Latest LLM decision cache
        self._latest_strategy: Optional[Dict[str, Any]] = None

        # Previous state for transition tracking
        self._previous_state: str = "IDLE"

        self._progress.step("ready")
        self._progress.done()

        self.logger.info(
            "DUOrchestrator V3 initialized - fps=%d, human_likeness=%s, "
            "memory=%s, plugins=%s, telemetry=%s",
            self._fps,
            self.config.human_likeness,
            "active" if _memory_module else "unavailable",
            ", ".join(self.plugin_manager.loaded_plugins) or "none",
            "active",
        )

    # ------------------------------------------------------------------
    # Memory reader initialisation (V3)
    # ------------------------------------------------------------------

    def _init_memory_reader(self) -> None:
        """Initialise the V3 memory reader pipeline.

        Startup sequence:
            1) Find the BYOND process (dreamseeker.exe)
            2) Open the process for memory reading
            3) Create StateExtractor and ChainResolver
            4) Load calibration if a calibration file was provided
            5) If not calibrated, log instructions to run find_offsets.py
        """
        if _memory_module is None:
            self.logger.warning(
                "Memory module unavailable (expected on non-Windows platforms). "
                "Running in demo mode with placeholder values."
            )
            self.process_scanner = _PlaceholderProcessScanner()
            self.state_extractor = _PlaceholderStateExtractor(self.process_scanner)
            return

        # Step 1: Find the BYOND process
        try:
            self.process_scanner = ProcessScanner()
            pid = self.process_scanner.find_process(name="dreamseeker.exe")
            if pid is None:
                self.logger.warning(
                    "dreamseeker.exe not found. Is Dragon Universe running? "
                    "The bot will retry each frame."
                )
                # Keep the scanner — we'll retry find_process in the main loop
                self.state_extractor = _PlaceholderStateExtractor(self.process_scanner)
                return
            self.logger.info("Found dreamseeker.exe (PID=%d)", pid)
        except Exception as exc:
            self.logger.error("Failed to create ProcessScanner: %s", exc)
            self.process_scanner = _PlaceholderProcessScanner()
            self.state_extractor = _PlaceholderStateExtractor(self.process_scanner)
            return

        # Step 2: Open the process
        try:
            handle = self.process_scanner.open_process(pid)
            if handle is None:
                self.logger.error(
                    "Failed to open process handle for PID %d. "
                    "Try running as Administrator.",
                    pid,
                )
                self.state_extractor = _PlaceholderStateExtractor(self.process_scanner)
                return
            self.logger.info("Opened process handle for PID %d", pid)
        except Exception as exc:
            self.logger.error("Failed to open process: %s", exc)
            self.state_extractor = _PlaceholderStateExtractor(self.process_scanner)
            return

        # Step 3: Create StateExtractor and ChainResolver
        try:
            self.state_extractor = StateExtractor(
                process=self.process_scanner,
                config=self.config,
            )
            self.chain_resolver = ChainResolver(process=self.process_scanner)
            self.logger.info("StateExtractor and ChainResolver initialized")
        except Exception as exc:
            self.logger.error("Failed to create StateExtractor: %s", exc)
            self.state_extractor = _PlaceholderStateExtractor(self.process_scanner)
            return

        # Step 4: Load calibration if provided
        self._progress.step("calibration")
        if self._calibration_path:
            try:
                loaded = self.state_extractor.load_calibration(self._calibration_path)
                if loaded:
                    self.logger.info(
                        "Calibration loaded from %s", self._calibration_path
                    )
                else:
                    self.logger.warning(
                        "Failed to load calibration from %s", self._calibration_path
                    )
            except Exception as exc:
                self.logger.warning("Calibration load error: %s", exc)

        # Step 5: Check calibration status
        if not self.state_extractor.is_calibrated():
            self.logger.warning(
                "Memory calibration not loaded. Pointer chains will not work.\n"
                "  To find memory offsets, run:  python tools/find_offsets.py\n"
                "  Then restart with:             python du_bot.py --calibration offsets.json"
            )

    # ------------------------------------------------------------------
    # Optional module initialisation (with graceful fallback)
    # ------------------------------------------------------------------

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
        self.logger.info("Starting DU AI Automation System V3 main loop...")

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

        # Close process handle
        try:
            if self.process_scanner is not None:
                self.logger.info("Closing process handle")
                # Cleanup is handled by StateExtractor / ProcessScanner
        except Exception as exc:
            self.logger.debug("Process cleanup error: %s", exc)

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
        """Core real-time loop running at the target FPS.

        V3 Loop (per frame, ~33ms @ 30 FPS):
            1. Read process memory (get_player_state)
            2. Update game state from memory values
            3. Update state machine
            4. Route and get decision (FSM + LLM via DecisionRouter)
            5. Execute actions
            6. Plugin on_tick hooks
            7. Telemetry export
            8. Server intel update (periodic)
        """
        while self._running and not self._shutdown_event.is_set():
            loop_start = time.perf_counter()
            frame_time_ms = 0.0
            decision_source = ""
            decision_latency_ms = 0.0
            current_state = self._previous_state

            try:
                # 1. Read memory state (V3 — replaces screen capture + template matching + OCR)
                mem_state = self._read_memory_state()
                self.telemetry.record_memory_read()

                # 2. Update game state from memory values
                self._update_game_state_from_memory(mem_state)

                # 3. Update state machine
                current_state = self._update_state_machine()

                # 4. Route and get decision (FSM + LLM via DecisionRouter)
                decision_start = time.perf_counter()
                strategy, source = self._get_routed_decision(current_state)
                decision_latency_ms = (time.perf_counter() - decision_start) * 1000.0
                decision_source = source

                # 5. Execute actions
                self._execute_actions(current_state, strategy)

                # 6. Plugin on_tick hooks
                if self.game_state is not None:
                    try:
                        self.plugin_manager.hook("on_tick", self.game_state)
                    except Exception as exc:
                        self.logger.debug("Plugin on_tick error: %s", exc)

                # 7. Telemetry export (non-blocking)
                self.telemetry.on_frame(
                    frame_time_ms=frame_time_ms,
                    state=current_state,
                    decision_source=decision_source,
                    decision_latency_ms=decision_latency_ms,
                )

                # 8. Server intel update (periodic)
                self._maybe_update_server_intel()

            except Exception as exc:
                self.logger.error("Error in main loop: %s", exc)
                self.logger.debug(traceback.format_exc())

            # Frame timing
            elapsed = time.perf_counter() - loop_start
            frame_time_ms = elapsed * 1000.0
            sleep_time = self._frame_time_target - elapsed
            if sleep_time > 0:
                time.sleep(sleep_time)

            # Update frame counter
            self.telemetry.total_frames += 1

        self._previous_state = current_state

    # ------------------------------------------------------------------
    # Memory reading (V3)
    # ------------------------------------------------------------------

    def _read_memory_state(self) -> Dict[str, Any]:
        """Read the full game state from process memory.

        Returns:
            Dictionary containing all memory-extracted state values.
            Returns empty dict if state_extractor is not available.
        """
        if self.state_extractor is None:
            return {}

        read_start = time.perf_counter()
        try:
            # If not calibrated, try to find the process again (it may have started)
            if not self.state_extractor.is_calibrated():
                if self.process_scanner is not None:
                    pid = self.process_scanner.find_process(name="dreamseeker.exe")
                    if pid is not None and hasattr(self.process_scanner, "open_process"):
                        handle = self.process_scanner.open_process(pid)
                        if handle is not None:
                            self.logger.info("Late-bind: found dreamseeker.exe (PID=%d)", pid)

            state = self.state_extractor.get_player_state()
            self._memory_read_count += 1
            if state:
                self._memory_read_success += 1

            latency_ms = (time.perf_counter() - read_start) * 1000.0
            self._memory_read_latency_ms = latency_ms
            self.telemetry.record_memory_latency(latency_ms)

            return state
        except Exception as exc:
            self.logger.debug("Memory read error: %s", exc)
            return {}

    def _update_game_state_from_memory(self, mem_state: Dict[str, Any]) -> None:
        """Update the GameState object from memory-extracted values.

        Args:
            mem_state: Dictionary returned by StateExtractor.get_player_state()
        """
        if self.game_state is None or not mem_state:
            return

        try:
            # Health: (current, max) from memory
            health = mem_state.get("health")
            if health and isinstance(health, (list, tuple)) and len(health) >= 2:
                self.game_state.health = (int(health[0]), int(health[1]))

            # Energy / Ki: (current, max)
            ki = mem_state.get("ki")
            if ki and isinstance(ki, (list, tuple)) and len(ki) >= 2:
                self.game_state.energy = (int(ki[0]), int(ki[1]))

            # Battle Power
            bp = mem_state.get("bp")
            if bp is not None:
                self.game_state.bp = int(bp)

            # Tier
            tier = mem_state.get("tier")
            if tier is not None:
                self.game_state.tier = int(tier)

            # Stats
            stats = mem_state.get("stats")
            if stats and isinstance(stats, dict):
                self.game_state.stats = stats

            # Location
            location = mem_state.get("location")
            if location:
                self.game_state.location = str(location)

            # Combat state
            self.game_state.combat_active = bool(mem_state.get("in_combat", False))

            # Nearby entities
            entities = mem_state.get("nearby_entities", [])
            if entities and isinstance(entities, list):
                self.game_state.nearby_entities = entities

            # Chat messages
            chat = mem_state.get("chat_messages", [])
            if chat and isinstance(chat, list):
                self.game_state.chat_messages = chat[-20:]  # keep last 20

            # Menu state
            self.game_state.in_menu = bool(mem_state.get("menu_open", False))

            # Flying state
            self.game_state.is_flying = bool(mem_state.get("flying", False))

        except Exception as exc:
            self.logger.debug("Game state update from memory error: %s", exc)

    # ------------------------------------------------------------------
    # State machine
    # ------------------------------------------------------------------

    def _update_state_machine(self) -> str:
        """Update the finite state machine based on current game state.

        Returns:
            Current state name string.
        """
        if self.state_machine is None or self.game_state is None:
            return self._previous_state

        try:
            self.state_machine.update(self.game_state)
            current = self.state_machine.current_state

            if current != self._previous_state:
                self.logger.info(
                    "State transition: %s -> %s",
                    self._previous_state,
                    current,
                )
                self.telemetry.record_state_transition(
                    self._previous_state, current
                )
                self._previous_state = current

            return current
        except Exception as exc:
            self.logger.debug("State machine update error: %s", exc)
            return self._previous_state

    # ------------------------------------------------------------------
    # Decision routing
    # ------------------------------------------------------------------

    def _get_routed_decision(self, current_state: str) -> tuple[Any, str]:
        """Get a decision from the decision router.

        Combines FSM reflex decisions with LLM strategic planning.

        Args:
            current_state: Name of the current FSM state.

        Returns:
            Tuple of (decision, source) where source is 'fsm', 'llm', or 'router'.
        """
        if self.game_state is None:
            return None, "none"

        context = {
            "state": current_state,
            "strategy": self._latest_strategy,
        }

        try:
            decision = self.decision_router.route(self.game_state, context)
            source = getattr(decision, "source", "router")

            if hasattr(decision, "to_dict"):
                self.telemetry.record_decision(decision.to_dict())

            # Cache LLM strategies for dashboard display
            if source == "llm" and hasattr(decision, "to_dict"):
                self._latest_strategy = decision.to_dict()

            return decision, source
        except Exception as exc:
            self.logger.debug("Decision routing error: %s", exc)
            return None, "error"

    # ------------------------------------------------------------------
    # Action execution
    # ------------------------------------------------------------------

    def _execute_actions(self, current_state: str, strategy: Any) -> None:
        """Execute actions based on the current state and strategy decision.

        Args:
            current_state: Current FSM state name.
            strategy: Decision object from the router.
        """
        if strategy is None or self.game_state is None:
            return

        try:
            action = strategy.to_action() if hasattr(strategy, "to_action") else None
            if action is None:
                return

            action_type = getattr(action, "type_", "idle")
            params = getattr(action, "params", {}) or {}

            if action_type == "idle":
                pass  # do nothing
            elif action_type == "move":
                direction = params.get("target", "")
                if direction:
                    self.input_controller.move_direction(direction)
            elif action_type == "combat":
                target = params.get("target", "")
                self.input_controller.press_key("target_lock")
                # Use appropriate skill based on strategy
                skill_slot = params.get("skill_slot", 1)
                self.input_controller.use_skill(skill_slot)
            elif action_type == "train":
                location = params.get("target", "")
                # Navigate to training location
                self.input_controller.send_command("train")
            elif action_type == "interact":
                self.input_controller.press_key("interact")
            elif action_type == "transform":
                self.input_controller.transform()
            elif action_type == "flee":
                direction = params.get("direction", "left")
                self.input_controller.move_direction(direction)
                self.input_controller.hold_key("fly")
            elif action_type == "menu":
                self.input_controller.press_key("cancel")
            elif action_type == "chat":
                message = params.get("message", "")
                if message:
                    self.input_controller.type_text(message)
            elif action_type == "command":
                command = params.get("command", "")
                if command:
                    self.input_controller.send_command(command)
            else:
                self.logger.debug("Unknown action type: %s", action_type)

            # Notify plugins
            self.plugin_manager.hook("on_action", action_type, params)

        except Exception as exc:
            self.logger.debug("Action execution error: %s", exc)

    # ------------------------------------------------------------------
    # Server intel
    # ------------------------------------------------------------------

    def _maybe_update_server_intel(self) -> None:
        """Periodically update server intelligence (non-blocking)."""
        try:
            if hasattr(self, "server_querier") and hasattr(self.server_querier, "_monitors"):
                # Monitors run in background; just ensure they're alive
                pass
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    def get_status(self) -> Dict[str, Any]:
        """Return comprehensive system status for dashboard / telemetry.

        Returns:
            Dictionary with performance, game state, memory, decisions,
            module availability, and LLM statistics.
        """
        # Calculate memory read success rate
        mem_success_rate = 0.0
        if self._memory_read_count > 0:
            mem_success_rate = self._memory_read_success / self._memory_read_count

        # Determine calibration status
        calibration_status = "unknown"
        if self.state_extractor is not None and hasattr(self.state_extractor, "is_calibrated"):
            calibration_status = "calibrated" if self.state_extractor.is_calibrated() else "uncalibrated"

        return {
            "timestamp": time.time(),
            "datetime": time.strftime("%Y-%m-%d %H:%M:%S"),
            "running": self._running,
            "uptime_seconds": self.telemetry.uptime_seconds,
            "version": "3.0.0",
            "architecture": "memory-based",
            "performance": self.telemetry.get_performance_stats(),
            "game_state": self._get_game_state_dict(),
            "memory": {
                "read_latency_ms": round(self._memory_read_latency_ms, 2),
                "read_count": self._memory_read_count,
                "read_success": self._memory_read_success,
                "success_rate": round(mem_success_rate, 4),
                "calibration_status": calibration_status,
                "process_found": self.process_scanner is not None
                and not isinstance(self.process_scanner, _PlaceholderProcessScanner),
            },
            "decisions": self.telemetry.get_decision_stats(),
            "state_transitions": self.telemetry.get_state_transition_stats(),
            "latest_strategy": self._latest_strategy,
            "modules": {
                "input": _input_module is not None,
                "memory": _memory_module is not None,
                "brain": True,
                "decision_router": _decision_router_module is not None,
                "server_intel": _server_intel_module is not None,
                "llm": self.llm_strategist is not None,
            },
            "llm": self._get_llm_stats(),
        }

    def _get_game_state_dict(self) -> Dict[str, Any]:
        """Serialize current game state to a dictionary."""
        if self.game_state is None:
            return {
                "current_state": self._previous_state,
                "health_pct": 0.0,
                "energy_pct": 0.0,
                "location": "Unknown",
            }

        health = getattr(self.game_state, "health", (0, 100))
        energy = getattr(self.game_state, "energy", (0, 100))
        max_hp = max(health[1], 1) if health else 100
        max_en = max(energy[1], 1) if energy else 100

        return {
            "current_state": getattr(self.game_state, "current_state", self._previous_state),
            "health": health,
            "health_pct": (health[0] / max_hp) if health else 0.0,
            "energy": energy,
            "energy_pct": (energy[0] / max_en) if energy else 0.0,
            "bp": getattr(self.game_state, "bp", 0),
            "tier": getattr(self.game_state, "tier", 0),
            "race": getattr(self.game_state, "race", "Unknown"),
            "location": getattr(self.game_state, "location", "Unknown"),
            "combat_active": getattr(self.game_state, "combat_active", False),
            "in_menu": getattr(self.game_state, "in_menu", False),
            "is_flying": getattr(self.game_state, "is_flying", False),
            "nearby_entities": [
                getattr(e, "name", str(e)) for e in getattr(self.game_state, "nearby_entities", [])
            ],
        }

    def _get_llm_stats(self) -> Dict[str, Any]:
        """Return LLM call statistics."""
        if self.llm_strategist is None:
            return {
                "total_calls": 0,
                "error_count": 0,
                "avg_latency_ms": 0.0,
                "recent_calls": [],
            }

        strategist = self.llm_strategist
        total_calls = getattr(strategist, "_api_calls", 0)
        error_count = getattr(strategist, "_api_errors", 0)
        total_latency = getattr(strategist, "_total_latency_ms", 0.0)
        avg_latency = total_latency / max(total_calls, 1)

        return {
            "total_calls": total_calls,
            "error_count": error_count,
            "avg_latency_ms": round(avg_latency, 1),
            "recent_calls": [],  # Could be populated from telemetry
        }
