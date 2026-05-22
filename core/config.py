"""
Configuration management for Dragon Universe AI Automation System.

Loads settings from ``config.yaml`` with sensible defaults. Creates a default
configuration file if one does not exist.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import yaml
    _HAS_YAML = True
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]
    _HAS_YAML = False


# ---------------------------------------------------------------------------
# Default configuration dictionary
# ---------------------------------------------------------------------------
DEFAULT_CONFIG: Dict[str, Any] = {
    "fps": 30,
    "llm_model": "claude-sonnet-4-20250514",
    "human_likeness": "high",  # low / medium / high
    "detection_thresholds": {
        "template": 0.8,
        "ocr_confidence": 0.7,
    },
    "game_window_title": "Dragon Universe",
    "training_preference": "auto",  # auto / leech / time_chamber / shadow_spar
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
        "anthropic": "",
        "openai": "",
    },
    "server_intel": {
        "enabled": True,
        "monitor_interval_seconds": 60,
        "default_server_ip": "",
        "default_server_port": 5000,
    },
    "vision": {
        "capture_backend": "bettercam",  # bettercam / mss
        "use_gpu_for_ocr": True,
        "templates_dir": "assets/templates",
    },
    "brain": {
        "llm_strategy_interval_seconds": 5,
        "max_chat_history": 20,
        "combat_health_threshold": 0.3,  # Flee below 30% health
    },
    "logging": {
        "level": "INFO",
        "log_dir": "logs",
        "max_log_files": 10,
    },
}

# YAML text for the default config file
DEFAULT_CONFIG_YAML: str = """\
# Dragon Universe AI Automation System — Configuration
# ====================================================

# Target frames per second for the main loop
fps: 30

# LLM model for strategic decisions
llm_model: "claude-sonnet-4-20250514"

# Human-likeness level for input randomization
# Options: low, medium, high
human_likeness: "high"

# Detection thresholds for computer vision
detection_thresholds:
  template: 0.8        # Template matching confidence (0.0 - 1.0)
  ocr_confidence: 0.7  # Minimum OCR confidence (0.0 - 1.0)

# Game window identification
game_window_title: "Dragon Universe"

# Training preference when multiple options are available
# Options: auto, leech, time_chamber, shadow_spar
training_preference: "auto"

# Emergency stop key (press to immediately halt all input)
emergency_stop_key: "f12"

# AFK timeout — pause automation after this many minutes of no human input
afk_timeout_minutes: 5

# Key bindings (DU game controls)
key_bindings:
  up: "w"
  down: "s"
  left: "a"
  right: "d"
  fly: "space"
  descend: "shift"
  interact: "enter"
  cancel: "esc"
  target_lock: "tab"
  skills: ["f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10"]
  transform: "f"
  power_up: "p"
  command: ";"

# API keys for LLM providers (keep secret)
api_keys:
  anthropic: ""
  openai: ""

# Server intelligence settings
server_intel:
  enabled: true
  monitor_interval_seconds: 60
  default_server_ip: ""
  default_server_port: 5000

# Vision module settings
vision:
  capture_backend: "bettercam"  # bettercam or mss
  use_gpu_for_ocr: true
  templates_dir: "assets/templates"

# Brain / strategy settings
brain:
  llm_strategy_interval_seconds: 5
  max_chat_history: 20
  combat_health_threshold: 0.3  # Flee below 30% health

# Logging configuration
logging:
  level: "INFO"
  log_dir: "logs"
  max_log_files: 10
"""


# ---------------------------------------------------------------------------
# Config class
# ---------------------------------------------------------------------------
class Config:
    """Configuration manager for the DU AI Automation System.

    Loads settings from a YAML file with fallback to built-in defaults.
    Automatically creates a default config file if none exists.

    Args:
        config_path: Path to the YAML configuration file.
    """

    def __init__(self, config_path: str = "config.yaml") -> None:
        self.config_path = Path(config_path)
        self._data: Dict[str, Any] = {}
        self._logger = logging.getLogger("du_bot.config")

        if not _HAS_YAML:
            self._logger.warning(
                "PyYAML not installed. Using default config. "
                "Install it: pip install pyyaml"
            )
            self._data = dict(DEFAULT_CONFIG)
            return

        # Create default config if missing
        if not self.config_path.exists():
            self._create_default_config()

        self._load()

    def _create_default_config(self) -> None:
        """Write the default configuration file to disk."""
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            self.config_path.write_text(DEFAULT_CONFIG_YAML, encoding="utf-8")
            self._logger.info("Created default config at %s", self.config_path)
        except OSError as exc:
            self._logger.error("Failed to create default config: %s", exc)

    def _load(self) -> None:
        """Load configuration from the YAML file."""
        self._data = dict(DEFAULT_CONFIG)  # Start with defaults

        if not _HAS_YAML:
            return

        try:
            raw = self.config_path.read_text(encoding="utf-8")
            user_data = yaml.safe_load(raw) or {}
            self._deep_merge(self._data, user_data)
            self._logger.info("Loaded config from %s", self.config_path)
        except Exception as exc:
            self._logger.error("Failed to load config: %s. Using defaults.", exc)

    @staticmethod
    def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> None:
        """Recursively merge override dict into base dict (in-place)."""
        for key, value in override.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                Config._deep_merge(base[key], value)
            else:
                base[key] = value

    # ------------------------------------------------------------------
    # Accessors
    # ------------------------------------------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        """Get a top-level configuration value.

        Supports dot-notation for nested access (e.g., ``detection_thresholds.template``).

        Args:
            key: Configuration key (supports dot notation).
            default: Fallback value if key is not found.

        Returns:
            Configuration value or default.
        """
        keys = key.split(".")
        value: Any = self._data
        for k in keys:
            if isinstance(value, dict) and k in value:
                value = value[k]
            else:
                return default
        return value

    def set(self, key: str, value: Any) -> None:
        """Set a configuration value.

        Args:
            key: Configuration key (supports dot notation).
            value: Value to set.
        """
        keys = key.split(".")
        target = self._data
        for k in keys[:-1]:
            if k not in target or not isinstance(target[k], dict):
                target[k] = {}
            target = target[k]
        target[keys[-1]] = value

    @property
    def fps(self) -> int:
        """Target frames per second."""
        return int(self.get("fps", 30))

    @property
    def llm_model(self) -> str:
        """LLM model identifier."""
        return str(self.get("llm_model", "claude-sonnet-4-20250514"))

    @property
    def human_likeness(self) -> str:
        """Human-likeness level: low, medium, or high."""
        return str(self.get("human_likeness", "high"))

    @property
    def game_window_title(self) -> str:
        """Game window title substring."""
        return str(self.get("game_window_title", "Dragon Universe"))

    @property
    def emergency_stop_key(self) -> str:
        """Emergency stop key name."""
        return str(self.get("emergency_stop_key", "f12"))

    @property
    def afk_timeout_minutes(self) -> int:
        """AFK timeout in minutes."""
        return int(self.get("afk_timeout_minutes", 5))

    @property
    def template_threshold(self) -> float:
        """Template matching confidence threshold."""
        return float(self.get("detection_thresholds.template", 0.8))

    @property
    def ocr_confidence(self) -> float:
        """Minimum OCR confidence threshold."""
        return float(self.get("detection_thresholds.ocr_confidence", 0.7))

    @property
    def training_preference(self) -> str:
        """Preferred training method."""
        return str(self.get("training_preference", "auto"))

    def to_dict(self) -> Dict[str, Any]:
        """Return a deep copy of the full configuration as a dict."""
        import copy
        return copy.deepcopy(self._data)

    def __repr__(self) -> str:
        return f"Config(path={self.config_path!r}, fps={self.fps})"
