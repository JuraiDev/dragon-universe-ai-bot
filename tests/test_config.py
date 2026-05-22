"""
Tests for core.config — Config class loading, defaults, and overrides.

All tests use temporary files (tmp_path) and monkeypatch for isolation.
No external I/O or API calls are made.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import pytest

from core.config import Config, DEFAULT_CONFIG


# ---------------------------------------------------------------------------
# Basic construction & defaults
# ---------------------------------------------------------------------------


class TestConfigDefaults:
    """Test Config falls back to built-in defaults correctly."""

    def test_config_uses_defaults_when_file_missing(self, tmp_path: Path) -> None:
        """When config.yaml does not exist, defaults should be used."""
        config = Config(str(tmp_path / "nonexistent.yaml"))
        assert config.fps == 30
        assert config.llm_model == "claude-sonnet-4-20250514"
        assert config.human_likeness == "high"
        assert config.template_threshold == 0.8
        assert config.ocr_confidence == 0.7
        assert config.game_window_title == "Dragon Universe"
        assert config.emergency_stop_key == "f12"
        assert config.afk_timeout_minutes == 5
        assert config.training_preference == "auto"

    def test_config_creates_default_file_when_missing(self, tmp_path: Path) -> None:
        """Config should auto-create a default config file if none exists."""
        config_path = tmp_path / "config.yaml"
        assert not config_path.exists()
        Config(str(config_path))
        assert config_path.exists()
        content = config_path.read_text(encoding="utf-8")
        assert "fps: 30" in content
        assert "Dragon Universe" in content

    def test_config_repr(self, tmp_path: Path) -> None:
        """Config repr should include path and fps."""
        config = Config(str(tmp_path / "config.yaml"))
        r = repr(config)
        assert "Config(path=" in r
        assert "fps=" in r


# ---------------------------------------------------------------------------
# YAML loading & overrides
# ---------------------------------------------------------------------------


class TestConfigLoading:
    """Test loading configuration from YAML files."""

    def test_load_valid_yaml(self, tmp_path: Path) -> None:
        """Config should load a valid YAML file correctly."""
        config_path = tmp_path / "custom.yaml"
        config_path.write_text(
            'fps: 60\nllm_model: "gpt-4o"\nhuman_likeness: "medium"\n',
            encoding="utf-8",
        )
        config = Config(str(config_path))
        assert config.fps == 60
        assert config.llm_model == "gpt-4o"
        assert config.human_likeness == "medium"

    def test_nested_override(self, tmp_path: Path) -> None:
        """Nested dict values should be deep-merged, not replaced."""
        config_path = tmp_path / "nested.yaml"
        config_path.write_text(
            "detection_thresholds:\n  template: 0.95\n",
            encoding="utf-8",
        )
        config = Config(str(config_path))
        # Template threshold overridden
        assert config.template_threshold == 0.95
        # OCR confidence should still be the default (deep merge preserves it)
        assert config.ocr_confidence == 0.7

    def test_empty_yaml(self, tmp_path: Path) -> None:
        """An empty YAML file should result in all defaults."""
        config_path = tmp_path / "empty.yaml"
        config_path.write_text("", encoding="utf-8")
        config = Config(str(config_path))
        assert config.fps == 30

    def test_invalid_yaml_falls_back_to_defaults(self, tmp_path: Path) -> None:
        """Invalid YAML content should fall back to defaults gracefully."""
        config_path = tmp_path / "bad.yaml"
        config_path.write_text("{invalid yaml: [", encoding="utf-8")
        config = Config(str(config_path))
        assert config.fps == 30


# ---------------------------------------------------------------------------
# Dot-notation accessors
# ---------------------------------------------------------------------------


class TestConfigAccessors:
    """Test get() / set() with dot-notation key access."""

    def test_get_top_level(self, tmp_path: Path) -> None:
        """get() should return top-level keys."""
        config = Config(str(tmp_path / "config.yaml"))
        assert config.get("fps") == 30
        assert config.get("human_likeness") == "high"

    def test_get_nested_dot_notation(self, tmp_path: Path) -> None:
        """get() should support dot-notation for nested keys."""
        config = Config(str(tmp_path / "config.yaml"))
        assert config.get("detection_thresholds.template") == 0.8
        assert config.get("detection_thresholds.ocr_confidence") == 0.7

    def test_get_missing_key_returns_default(self, tmp_path: Path) -> None:
        """get() should return the provided default for missing keys."""
        config = Config(str(tmp_path / "config.yaml"))
        assert config.get("does_not_exist", "fallback") == "fallback"
        assert config.get("nested.does.not.exist", 42) == 42

    def test_set_top_level(self, tmp_path: Path) -> None:
        """set() should modify top-level keys."""
        config = Config(str(tmp_path / "config.yaml"))
        config.set("fps", 60)
        assert config.get("fps") == 60

    def test_set_nested_dot_notation(self, tmp_path: Path) -> None:
        """set() should create nested keys via dot notation."""
        config = Config(str(tmp_path / "config.yaml"))
        config.set("detection_thresholds.template", 0.99)
        assert config.get("detection_thresholds.template") == 0.99

    def test_set_new_nested_key(self, tmp_path: Path) -> None:
        """set() should create intermediate dicts for new nested keys."""
        config = Config(str(tmp_path / "config.yaml"))
        config.set("new.nested.key", "value")
        assert config.get("new.nested.key") == "value"

    def test_to_dict_returns_deep_copy(self, tmp_path: Path) -> None:
        """to_dict() should return an independent deep copy."""
        config = Config(str(tmp_path / "config.yaml"))
        d = config.to_dict()
        d["fps"] = 999
        # Original config should be unaffected
        assert config.fps == 30


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------


class TestConfigProperties:
    """Test convenience properties return correct types and values."""

    def test_fps_returns_int(self, tmp_path: Path) -> None:
        config = Config(str(tmp_path / "config.yaml"))
        assert isinstance(config.fps, int)

    def test_llm_model_returns_str(self, tmp_path: Path) -> None:
        config = Config(str(tmp_path / "config.yaml"))
        assert isinstance(config.llm_model, str)

    def test_template_threshold_returns_float(self, tmp_path: Path) -> None:
        config = Config(str(tmp_path / "config.yaml"))
        assert isinstance(config.template_threshold, float)

    def test_emergency_stop_key(self, tmp_path: Path) -> None:
        config = Config(str(tmp_path / "config.yaml"))
        assert config.emergency_stop_key == "f12"
