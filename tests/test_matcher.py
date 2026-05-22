"""
Tests for vision.matcher — TemplateMatcher with synthetic images (numpy arrays).

No actual image files or game windows are needed — all tests use synthetic
numpy arrays created on the fly.
"""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from vision.matcher import MatchResult, TemplateMatcher


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestTemplateMatcherConstruction:
    """Test TemplateMatcher initialization."""

    def test_default_construction(self) -> None:
        """Should construct with default templates directory."""
        matcher = TemplateMatcher()
        assert matcher is not None
        assert matcher.loaded_templates == []

    def test_custom_templates_dir(self, tmp_path: Path) -> None:
        """Should accept a custom templates directory."""
        templates_dir = str(tmp_path / "templates")
        os.makedirs(templates_dir, exist_ok=True)
        matcher = TemplateMatcher(templates_dir=templates_dir)
        assert matcher is not None

    def test_has_template_false_when_empty(self) -> None:
        """has_template should return False for unloaded template."""
        matcher = TemplateMatcher()
        assert matcher.has_template("nonexistent") is False


# ---------------------------------------------------------------------------
# Template loading (with synthetic files)
# ---------------------------------------------------------------------------


class TestTemplateLoading:
    """Test loading template images from disk."""

    def test_load_template_from_file(self, tmp_path: Path) -> None:
        """Should load a template image file."""
        templates_dir = tmp_path / "templates"
        templates_dir.mkdir()
        template_path = templates_dir / "test_template.png"
        # Create a synthetic image
        img = np.zeros((32, 32, 3), dtype=np.uint8)
        img[8:24, 8:24] = 255
        cv2.imwrite(str(template_path), img)

        matcher = TemplateMatcher(templates_dir=str(templates_dir))
        result = matcher.load_template("test_template")
        assert result is True
        assert matcher.has_template("test_template")
        assert "test_template" in matcher.loaded_templates

    def test_load_missing_template(self, tmp_path: Path) -> None:
        """Should return False for missing template file."""
        matcher = TemplateMatcher(templates_dir=str(tmp_path))
        result = matcher.load_template("missing")
        assert result is False

    def test_load_template_with_explicit_path(self, tmp_path: Path) -> None:
        """Should load template from explicit path."""
        template_path = tmp_path / "my_template.png"
        img = np.full((16, 16, 3), 128, dtype=np.uint8)
        cv2.imwrite(str(template_path), img)

        matcher = TemplateMatcher()
        result = matcher.load_template("custom", path=str(template_path))
        assert result is True
        assert matcher.has_template("custom")

    def test_load_template_with_region(self, tmp_path: Path) -> None:
        """Should load template with search region constraint."""
        templates_dir = tmp_path / "templates"
        templates_dir.mkdir()
        template_path = templates_dir / "regioned.png"
        img = np.zeros((16, 16, 3), dtype=np.uint8)
        cv2.imwrite(str(template_path), img)

        matcher = TemplateMatcher(templates_dir=str(templates_dir))
        result = matcher.load_template("regioned", region=(100, 100, 200, 200))
        assert result is True


# ---------------------------------------------------------------------------
# find() — template matching
# ---------------------------------------------------------------------------


class TestTemplateMatching:
    """Test template matching with synthetic images."""

    @pytest.fixture
    def matcher_with_template(self, tmp_path: Path) -> tuple[TemplateMatcher, np.ndarray]:
        """Create a matcher with a loaded template and return the template array."""
        templates_dir = tmp_path / "templates"
        templates_dir.mkdir()
        template_path = templates_dir / "test.png"
        template = np.zeros((32, 32), dtype=np.uint8)
        template[8:24, 8:24] = 255  # White square on black
        cv2.imwrite(str(template_path), template)

        matcher = TemplateMatcher(templates_dir=str(templates_dir))
        matcher.load_template("test")
        return matcher, template

    def test_find_exact_match(self, matcher_with_template) -> None:
        """Should find the template embedded in a frame."""
        matcher, template = matcher_with_template
        # Create a frame with the template at (50, 50)
        frame = np.zeros((200, 200), dtype=np.uint8)
        th, tw = template.shape
        frame[50 : 50 + th, 50 : 50 + tw] = template

        matches = matcher.find("test", frame, threshold=0.95)
        assert len(matches) >= 1
        # Top match should be near (50, 50)
        best = matches[0]
        assert abs(best.x - 50) <= 2
        assert abs(best.y - 50) <= 2
        assert best.confidence >= 0.95

    def test_find_single(self, matcher_with_template) -> None:
        """find_single should return the best match or None."""
        matcher, template = matcher_with_template
        frame = np.zeros((200, 200), dtype=np.uint8)
        th, tw = template.shape
        frame[50 : 50 + th, 50 : 50 + tw] = template

        match = matcher.find_single("test", frame, threshold=0.95)
        assert match is not None
        assert match.confidence >= 0.95

    def test_find_single_no_match(self, matcher_with_template) -> None:
        """find_single should return None when nothing matches."""
        matcher, _template = matcher_with_template
        frame = np.zeros((200, 200), dtype=np.uint8)  # Empty frame — no match
        match = matcher.find_single("test", frame, threshold=0.99)
        assert match is None

    def test_find_unloaded_template(self, matcher_with_template) -> None:
        """find() should return empty list for unloaded template."""
        matcher, _template = matcher_with_template
        frame = np.zeros((100, 100), dtype=np.uint8)
        matches = matcher.find("not_loaded", frame)
        assert matches == []

    def test_find_empty_frame(self, matcher_with_template) -> None:
        """find() should handle an empty frame."""
        matcher, _template = matcher_with_template
        frame = np.zeros((0, 0), dtype=np.uint8)
        matches = matcher.find("test", frame)
        assert matches == []

    def test_find_none_frame(self, matcher_with_template) -> None:
        """find() should handle None frame."""
        matcher, _template = matcher_with_template
        matches = matcher.find("test", None)
        assert matches == []

    def test_find_returns_matchresult_type(self, matcher_with_template) -> None:
        """find() should return MatchResult namedtuples."""
        matcher, template = matcher_with_template
        frame = np.zeros((200, 200), dtype=np.uint8)
        th, tw = template.shape
        frame[50 : 50 + th, 50 : 50 + tw] = template

        matches = matcher.find("test", frame, threshold=0.95)
        assert len(matches) > 0
        assert isinstance(matches[0], tuple)  # MatchResult is a namedtuple
        m = matches[0]
        assert hasattr(m, "x")
        assert hasattr(m, "y")
        assert hasattr(m, "w")
        assert hasattr(m, "h")
        assert hasattr(m, "confidence")
        assert hasattr(m, "center")
        assert isinstance(m.center, tuple)


# ---------------------------------------------------------------------------
# find_scaled() — multi-scale matching
# ---------------------------------------------------------------------------


class TestScaledMatching:
    """Test multi-scale template matching."""

    @pytest.fixture
    def matcher_with_template(self, tmp_path: Path) -> tuple[TemplateMatcher, np.ndarray]:
        """Create a matcher with a loaded template."""
        templates_dir = tmp_path / "templates"
        templates_dir.mkdir()
        template_path = templates_dir / "test.png"
        template = np.zeros((32, 32), dtype=np.uint8)
        template[8:24, 8:24] = 255
        cv2.imwrite(str(template_path), template)

        matcher = TemplateMatcher(templates_dir=str(templates_dir))
        matcher.load_template("test")
        return matcher, template

    def test_find_scaled_detects_at_native_scale(self, matcher_with_template) -> None:
        """find_scaled should detect template at scale 1.0."""
        matcher, template = matcher_with_template
        frame = np.zeros((200, 200), dtype=np.uint8)
        th, tw = template.shape
        frame[50 : 50 + th, 50 : 50 + tw] = template

        matches = matcher.find_scaled("test", frame, scales=(1.0,), threshold=0.95)
        assert len(matches) >= 1
        assert matches[0].confidence >= 0.95

    def test_find_scaled_with_multiple_scales(self, matcher_with_template) -> None:
        """find_scaled should search across multiple scales."""
        matcher, template = matcher_with_template
        frame = np.zeros((200, 200), dtype=np.uint8)
        th, tw = template.shape
        frame[50 : 50 + th, 50 : 50 + tw] = template

        matches = matcher.find_scaled("test", frame, scales=(0.8, 0.9, 1.0, 1.1), threshold=0.95)
        assert len(matches) >= 1

    def test_find_scaled_empty_frame(self, matcher_with_template) -> None:
        """find_scaled should handle empty frames."""
        matcher, _template = matcher_with_template
        matches = matcher.find_scaled("test", np.zeros((0, 0), dtype=np.uint8))
        assert matches == []

    def test_find_scaled_unloaded_template(self, matcher_with_template) -> None:
        """find_scaled should return empty list for unloaded template."""
        matcher, _template = matcher_with_template
        frame = np.zeros((100, 100), dtype=np.uint8)
        matches = matcher.find_scaled("not_loaded", frame)
        assert matches == []


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


class TestInternalHelpers:
    """Test TemplateMatcher internal utility methods."""

    def test_to_grayscale_grayscale(self) -> None:
        """_to_grayscale should passthrough a grayscale image."""
        gray = np.random.randint(0, 256, (50, 50), dtype=np.uint8)
        result = TemplateMatcher._to_grayscale(gray)
        assert result is gray  # Same object for 2D input

    def test_to_grayscale_bgr(self) -> None:
        """_to_grayscale should convert BGR to grayscale."""
        bgr = np.random.randint(0, 256, (50, 50, 3), dtype=np.uint8)
        result = TemplateMatcher._to_grayscale(bgr)
        assert result.shape == (50, 50)
        assert result.dtype == np.uint8

    def test_to_grayscale_empty(self) -> None:
        """_to_grayscale should return None for empty frame."""
        assert TemplateMatcher._to_grayscale(None) is None
        assert TemplateMatcher._to_grayscale(np.array([])) is None
        assert TemplateMatcher._to_grayscale(np.zeros((0, 0), dtype=np.uint8)) is None

    def test_nms_empty(self) -> None:
        """_nms should return empty list for empty input."""
        result = TemplateMatcher._nms([])
        assert result == []

    def test_nms_single_box(self) -> None:
        """_nms should keep a single box."""
        boxes = [(0, 0, 10, 10, 0.9)]
        result = TemplateMatcher._nms(boxes)
        assert len(result) == 1

    def test_nms_removes_overlapping(self) -> None:
        """_nms should suppress overlapping boxes."""
        boxes = [
            (0, 0, 10, 10, 0.9),  # Strong match
            (1, 1, 11, 11, 0.5),  # Overlaps with first — should be suppressed
            (50, 50, 60, 60, 0.8),  # Non-overlapping — should be kept
        ]
        result = TemplateMatcher._nms(boxes, overlap_thresh=0.3)
        assert len(result) == 2
        # Highest scoring box should be first
        assert result[0][4] == 0.9

    def test_nms_keeps_non_overlapping(self) -> None:
        """_nms should keep non-overlapping boxes."""
        boxes = [
            (0, 0, 10, 10, 0.9),
            (50, 50, 60, 60, 0.8),
            (100, 100, 110, 110, 0.7),
        ]
        result = TemplateMatcher._nms(boxes, overlap_thresh=0.3)
        assert len(result) == 3

    def test_apply_region_no_constraint(self) -> None:
        """_apply_region should return original when no region is set."""
        matcher = TemplateMatcher()
        gray = np.zeros((100, 100), dtype=np.uint8)
        result, offset = matcher._apply_region("test", gray)
        assert result is gray
        assert offset == (0, 0)

    def test_apply_region_with_constraint(self) -> None:
        """_apply_region should crop when region is set."""
        matcher = TemplateMatcher()
        matcher._template_regions["test"] = (10, 10, 30, 30)
        gray = np.zeros((100, 100), dtype=np.uint8)
        result, offset = matcher._apply_region("test", gray)
        assert result.shape == (30, 30)
        assert offset == (10, 10)
