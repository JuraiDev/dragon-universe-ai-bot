"""
Shared test fixtures for the DU AI Automation System V3 test suite.

All fixtures are designed to be fast, isolated, and require no external
dependencies (no game window, no API keys, no real hardware).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock

import pytest


# ---------------------------------------------------------------------------
# Config fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def sample_config_dict() -> Dict[str, Any]:
    """Return a complete configuration dictionary for testing."""
    return {
        "fps": 30,
        "llm_model": "claude-sonnet-4-20250514",
        "human_likeness": "high",
        "detection_thresholds": {
            "template": 0.8,
            "ocr_confidence": 0.7,
        },
        "game_window_title": "Dragon Universe",
        "training_preference": "auto",
        "emergency_stop_key": "f12",
        "afk_timeout_minutes": 5,
        "key_bindings": {
            "up": "w",
            "down": "s",
            "left": "a",
            "right": "d",
            "fly": "space",
            "descend": "shift",
            "interact": "enter",
            "cancel": "esc",
            "target_lock": "tab",
            "skills": ["f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10"],
            "transform": "f",
            "power_up": "p",
            "command": ";",
        },
        "api_keys": {
            "anthropic": "test-key-anthropic",
            "openai": "test-key-openai",
        },
        "server_intel": {
            "enabled": True,
            "monitor_interval_seconds": 60,
            "default_server_ip": "",
            "default_server_port": 5000,
        },
        "memory": {
            "process_name": "dreamseeker.exe",
            "calibration_file": "offsets.json",
        },
        "brain": {
            "llm_strategy_interval_seconds": 5,
            "max_chat_history": 20,
            "combat_health_threshold": 0.3,
        },
        "logging": {
            "level": "INFO",
            "log_dir": "logs",
            "max_log_files": 10,
        },
    }


@pytest.fixture
def sample_config_yaml() -> str:
    """Return a minimal config YAML string for testing."""
    return """\
fps: 30
llm_model: "claude-sonnet-4-20250514"
human_likeness: "high"
detection_thresholds:
  template: 0.8
  ocr_confidence: 0.7
game_window_title: "Dragon Universe"
training_preference: "auto"
emergency_stop_key: "f12"
memory:
  process_name: "dreamseeker.exe"
  calibration_file: "offsets.json"
"""


@pytest.fixture
def config_file(tmp_path: Path, sample_config_yaml: str) -> Path:
    """Create a temporary config.yaml file and return its path."""
    config_path = tmp_path / "config.yaml"
    config_path.write_text(sample_config_yaml, encoding="utf-8")
    return config_path


# ---------------------------------------------------------------------------
# Memory reader fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_process_scanner() -> MagicMock:
    """Return a mock ProcessScanner for testing."""
    scanner = MagicMock()
    scanner.find_process.return_value = 12345
    scanner.open_process.return_value = 0xABC
    scanner.read_int32.return_value = 850
    scanner.read_float.return_value = 100.0
    scanner.read_string.return_value = "Earth"
    scanner.read_memory.return_value = b"\x52\x03\x00\x00"  # 850 as int32
    scanner.get_module_base.return_value = 0x400000
    return scanner


@pytest.fixture
def mock_state_extractor(mock_process_scanner: MagicMock) -> MagicMock:
    """Return a mock StateExtractor that returns a known player state."""
    extractor = MagicMock()
    extractor.is_calibrated.return_value = True
    extractor.get_player_state.return_value = {
        "health": (850, 1000),
        "ki": (420, 500),
        "bp": 2500000,
        "tier": 15,
        "stats": {"str": 500, "dex": 450, "con": 480, "int": 300},
        "location": "Earth",
        "in_combat": True,
        "flying": False,
        "menu_open": False,
        "nearby_entities": [
            {"name": "Goblin", "type": "enemy", "distance": 5.0},
            {"name": "Trainer", "type": "npc", "distance": 10.0},
        ],
        "chat_messages": ["Welcome!", "Player2: hello"],
    }
    extractor.get_health.return_value = (850, 1000)
    extractor.get_ki.return_value = (420, 500)
    extractor.get_bp.return_value = 2500000
    extractor.get_tier.return_value = 15
    extractor.get_stats.return_value = {"str": 500, "dex": 450, "con": 480, "int": 300}
    extractor.get_location.return_value = {"name": "Earth", "x": 100, "y": 200}
    extractor.is_in_combat.return_value = True
    extractor.is_flying.return_value = False
    extractor.is_menu_open.return_value = False
    extractor.get_nearby_entities.return_value = [
        {"name": "Goblin", "type": "enemy", "distance": 5.0},
    ]
    extractor.get_chat_messages.return_value = ["Welcome!"]
    extractor.load_calibration.return_value = True
    extractor.calibrate.return_value = MagicMock(
        total=10, found=9, failed=["one_thing"],
        success_rate=0.9, details={"health": True, "ki": True},
    )
    return extractor


# ---------------------------------------------------------------------------
# GameState fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def sample_game_state() -> "GameState":
    """Return a fresh GameState instance for testing."""
    from brain.game_state import GameState

    return GameState(
        health=(85, 100),
        energy=(90, 100),
        location="Earth",
        tier=5,
        bp=50000,
        race="Saiyan",
        combat_active=False,
        in_menu=False,
        is_flying=False,
    )


@pytest.fixture
def combat_game_state() -> "GameState":
    """Return a GameState in active combat for testing."""
    from brain.game_state import Entity, GameState

    enemy = Entity(name="TestEnemy", type_="enemy", distance=5.0, health_pct=0.8, x=400, y=300)
    return GameState(
        health=(45, 100),
        energy=(60, 100),
        location="Earth",
        tier=10,
        bp=200000,
        race="Saiyan",
        combat_active=True,
        in_menu=False,
        is_flying=False,
        nearby_entities=[enemy],
    )


@pytest.fixture
def low_health_game_state() -> "GameState":
    """Return a GameState with critically low health for testing flee logic."""
    from brain.game_state import Entity, GameState

    enemy = Entity(name="StrongEnemy", type_="enemy", distance=3.0, health_pct=1.0, x=300, y=200)
    return GameState(
        health=(10, 100),
        energy=(20, 100),
        location="Earth",
        tier=15,
        bp=500000,
        race="Saiyan",
        combat_active=True,
        in_menu=False,
        is_flying=False,
        nearby_entities=[enemy],
    )


@pytest.fixture
def training_game_state() -> "GameState":
    """Return a GameState at a training location for testing training logic."""
    from brain.game_state import GameState

    return GameState(
        health=(100, 100),
        energy=(100, 100),
        location="Time Chamber",
        tier=8,
        bp=150000,
        race="Saiyan",
        combat_active=False,
        in_menu=False,
        is_flying=False,
    )


@pytest.fixture
def menu_open_game_state() -> "GameState":
    """Return a GameState with an open menu for testing menu transitions."""
    from brain.game_state import GameState

    return GameState(
        health=(100, 100),
        energy=(100, 100),
        location="Earth",
        tier=5,
        bp=50000,
        race="Saiyan",
        combat_active=False,
        in_menu=True,
        is_flying=False,
    )


@pytest.fixture
def dead_game_state() -> "GameState":
    """Return a GameState where the player is dead."""
    from brain.game_state import GameState

    return GameState(
        health=(0, 100),
        energy=(0, 100),
        location="Earth",
        tier=5,
        bp=50000,
        race="Saiyan",
        combat_active=False,
        in_menu=False,
        is_flying=False,
    )


@pytest.fixture
def sample_entity() -> "Entity":
    """Return a sample Entity for testing."""
    from brain.game_state import Entity

    return Entity(name="TestNPC", type_="npc", distance=10.0, health_pct=0.5, x=200, y=150)


@pytest.fixture
def sample_enemy() -> "Entity":
    """Return a sample enemy Entity for testing."""
    from brain.game_state import Entity

    return Entity(name="DarkGoku", type_="enemy", distance=5.0, health_pct=0.9, x=400, y=300)


# ---------------------------------------------------------------------------
# Mock / patch fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_pydirectinput(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Mock pydirectinput module for input controller tests."""
    mock = MagicMock()
    mock.PAUSE = 0
    mock.keyDown = MagicMock()
    mock.keyUp = MagicMock()
    mock.typewrite = MagicMock()
    mock.moveTo = MagicMock()
    mock.mouseDown = MagicMock()
    mock.mouseUp = MagicMock()
    mock.position = MagicMock(return_value=(0, 0))
    monkeypatch.setattr("input.controller.pydirectinput", mock)
    monkeypatch.setattr("input.controller._HAS_PYDIRECTINPUT", True)
    return mock


@pytest.fixture
def mock_win32gui(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Mock win32gui / win32con / win32api for window management tests."""
    mock_gui = MagicMock()
    mock_con = MagicMock()
    mock_api = MagicMock()

    mock_gui.IsWindowVisible = MagicMock(return_value=True)
    mock_gui.GetWindowText = MagicMock(return_value="Dragon Universe")
    mock_gui.EnumWindows = MagicMock(
        side_effect=lambda cb, _: cb(12345, None) if cb(12345, None) is not True else None
    )
    mock_gui.GetWindowRect = MagicMock(return_value=(100, 100, 900, 700))
    mock_gui.IsIconic = MagicMock(return_value=False)
    mock_gui.SetForegroundWindow = MagicMock()
    mock_gui.ShowWindow = MagicMock()

    mock_con.SW_RESTORE = 9

    monkeypatch.setattr("input.controller.win32gui", mock_gui)
    monkeypatch.setattr("input.controller.win32con", mock_con)
    monkeypatch.setattr("input.controller.win32api", mock_api)
    monkeypatch.setattr("input.controller._HAS_WIN32", True)

    return mock_gui
