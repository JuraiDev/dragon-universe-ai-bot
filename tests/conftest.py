"""
Shared test fixtures for the DU AI Automation System test suite.

All fixtures are designed to be fast, isolated, and require no external
dependencies (no game window, no API keys, no real hardware).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock

import numpy as np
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
        "vision": {
            "capture_backend": "bettercam",
            "use_gpu_for_ocr": True,
            "templates_dir": "assets/templates",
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
"""


@pytest.fixture
def config_file(tmp_path: Path, sample_config_yaml: str) -> Path:
    """Create a temporary config.yaml file and return its path."""
    config_path = tmp_path / "config.yaml"
    config_path.write_text(sample_config_yaml, encoding="utf-8")
    return config_path


# ---------------------------------------------------------------------------
# Vision / frame fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_frame_small() -> np.ndarray:
    """Return a small synthetic BGR frame (100x100x3) for testing."""
    rng = np.random.default_rng(seed=42)
    return rng.integers(0, 256, size=(100, 100, 3), dtype=np.uint8)


@pytest.fixture
def mock_frame_large() -> np.ndarray:
    """Return a larger synthetic BGR frame (720x1280x3) for testing."""
    rng = np.random.default_rng(seed=123)
    return rng.integers(0, 256, size=(720, 1280, 3), dtype=np.uint8)


@pytest.fixture
def mock_frame_grayscale() -> np.ndarray:
    """Return a synthetic grayscale frame (200x200)."""
    rng = np.random.default_rng(seed=77)
    return rng.integers(0, 256, size=(200, 200), dtype=np.uint8)


@pytest.fixture
def mock_template() -> np.ndarray:
    """Return a synthetic template image (32x32 grayscale)."""
    # Create a high-contrast pattern so template matching can find it
    template = np.zeros((32, 32), dtype=np.uint8)
    template[8:24, 8:24] = 255  # white square on black background
    return template


@pytest.fixture
def mock_frame_with_match(mock_template: np.ndarray) -> np.ndarray:
    """Return a frame that definitely contains the template pattern."""
    # Create a dark frame and embed the template pattern at (50, 50)
    frame = np.zeros((200, 200), dtype=np.uint8)
    th, tw = mock_template.shape
    frame[50 : 50 + th, 50 : 50 + tw] = mock_template
    return frame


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
    mock_gui.GetForegroundWindow = MagicMock(return_value=12345)
    mock_gui.GetCursorPos = MagicMock(return_value=(500, 400))

    mock_con.SW_RESTORE = 9
    mock_con.VK_F12 = 0x7B

    mock_api.GetAsyncKeyState = MagicMock(return_value=0)

    monkeypatch.setattr("input.controller.win32gui", mock_gui)
    monkeypatch.setattr("input.controller.win32con", mock_con)
    monkeypatch.setattr("input.controller.win32api", mock_api)
    monkeypatch.setattr("input.controller._HAS_WIN32", True)

    return mock_gui


@pytest.fixture
def mock_anthropic_response() -> MagicMock:
    """Return a mock Anthropic API response."""
    mock = MagicMock()
    mock.content = [MagicMock(text=(
        "ACTION: train\n"
        "TARGET: Time Chamber\n"
        "PRIORITY: 5\n"
        "REASONING: Health is high, optimal training location available."
    ))]
    return mock


@pytest.fixture
def mock_openai_response() -> MagicMock:
    """Return a mock OpenAI API response."""
    mock = MagicMock()
    mock.choices = [MagicMock(message=MagicMock(content=(
        "ACTION: combat\n"
        "TARGET: DarkGoku\n"
        "PRIORITY: 8\n"
        "REASONING: Enemy detected at close range, engage in combat."
    )))]
    return mock
