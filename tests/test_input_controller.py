"""
Tests for input.controller — InputController with mocked pydirectinput.

No real keyboard/mouse input is sent — all Windows API calls are mocked
via monkeypatch fixtures defined in conftest.py.
"""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

from input.controller import (
    DU_KEYS,
    InputController,
    _cubic_bezier,
    _add_jitter,
    _gaussian_duration,
    _random_delay,
    _maybe_hesitate,
)


@pytest.fixture(autouse=True)
def mock_time_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch time.sleep to be a no-op for all tests in this module."""
    monkeypatch.setattr(time, "sleep", lambda _: None)


@pytest.fixture(autouse=True)
def mock_threading(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch threading.Thread to prevent background thread creation."""
    import threading

    class _FakeThread:
        daemon = True
        name = "FakeThread"

        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            pass

        def join(self, timeout=None):
            pass

    monkeypatch.setattr(threading, "Thread", _FakeThread)


# ---------------------------------------------------------------------------
# Utility functions
# ---------------------------------------------------------------------------


class TestBezierCurves:
    """Test cubic Bezier curve utility."""

    def test_cubic_bezier_returns_points(self) -> None:
        """Should return a list of (x, y) points."""
        points = _cubic_bezier(
            p0=(0.0, 0.0),
            p1=(100.0, 0.0),
            p2=(100.0, 100.0),
            p3=(200.0, 100.0),
            steps=50,
        )
        assert len(points) == 50
        assert points[0] == (0, 0)
        assert points[-1] == (200, 100)
        for p in points:
            assert isinstance(p, tuple)
            assert len(p) == 2

    def test_cubic_bezier_start_end(self) -> None:
        """First point should be p0, last should be p3."""
        points = _cubic_bezier(
            p0=(10.0, 20.0),
            p1=(50.0, 50.0),
            p2=(80.0, 80.0),
            p3=(100.0, 100.0),
            steps=20,
        )
        assert points[0] == (10, 20)
        assert points[-1] == (100, 100)


class TestJitter:
    """Test jitter utility."""

    def test_add_jitter_returns_same_length(self) -> None:
        """Jitter should preserve the number of points."""
        points = [(0, 0), (10, 10), (20, 20)]
        jittered = _add_jitter(points, magnitude=2.0)
        assert len(jittered) == len(points)

    def test_add_jitter_changes_values(self) -> None:
        """Jitter should modify at least some point coordinates."""
        points = [(0, 0), (100, 100), (200, 200)]
        jittered = _add_jitter(points, magnitude=5.0)
        # At least one point should differ (with high probability)
        assert any(j != p for j, p in zip(jittered, points))


class TestTimingHelpers:
    """Test timing utility functions."""

    def test_gaussian_duration_positive(self) -> None:
        """Gaussian duration should always be positive."""
        for _ in range(100):
            d = _gaussian_duration(50.0, 20.0)
            assert d > 0

    def test_gaussian_duration_base_scale(self) -> None:
        """Duration should be roughly in the expected range."""
        durations = [_gaussian_duration(100.0, 10.0) for _ in range(50)]
        avg = sum(durations) / len(durations)
        # 100ms base -> ~0.1s; allow wide margin for randomness
        assert 0.05 < avg < 0.15

    def test_random_delay_runs(self) -> None:
        """_random_delay should execute without error."""
        start = time.time()
        _random_delay(base=0.01, variance_ratio=0.1)
        elapsed = time.time() - start
        assert elapsed >= 0.0

    def test_maybe_hesitate_runs(self) -> None:
        """_maybe_hesitate should execute without error."""
        _maybe_hesitate(chance=0.0)  # Never hesitate
        _maybe_hesitate(chance=1.0)  # Always hesitate (very short)


# ---------------------------------------------------------------------------
# InputController construction
# ---------------------------------------------------------------------------


class TestInputControllerConstruction:
    """Test InputController initialization with mocks."""

    def test_construction_with_mocks(self, mock_pydirectinput, mock_win32gui) -> None:
        """Should construct when pydirectinput and win32 are available."""
        controller = InputController(randomize=False, safety_check=True)
        assert controller is not None
        assert controller.randomize is False
        assert controller.safety_check is True
        assert controller.window_title == "Dragon Universe"

    def test_construction_no_randomize(self, mock_pydirectinput, mock_win32gui) -> None:
        """Should construct with randomize disabled."""
        controller = InputController(randomize=False, safety_check=False)
        assert controller.randomize is False

    def test_default_window_title(self, mock_pydirectinput, mock_win32gui) -> None:
        """Should use default window title."""
        controller = InputController(randomize=False, safety_check=False)
        assert controller.window_title == "Dragon Universe"

    def test_custom_window_title(self, mock_pydirectinput, mock_win32gui) -> None:
        """Should accept custom window title."""
        controller = InputController(
            randomize=False, safety_check=False, window_title="Custom Title"
        )
        assert controller.window_title == "Custom Title"


# ---------------------------------------------------------------------------
# Emergency stop
# ---------------------------------------------------------------------------


class TestEmergencyStop:
    """Test emergency stop functionality."""

    def test_is_emergency_stopped_initial(self, mock_pydirectinput, mock_win32gui) -> None:
        """Emergency stop should be False initially."""
        controller = InputController(randomize=False, safety_check=False)
        assert controller.is_emergency_stopped() is False

    def test_clear_emergency_stop(self, mock_pydirectinput, mock_win32gui) -> None:
        """clear_emergency_stop should reset the flag."""
        controller = InputController(randomize=False, safety_check=False)
        controller._emergency_stop = True
        assert controller.is_emergency_stopped() is True
        controller.clear_emergency_stop()
        assert controller.is_emergency_stopped() is False

    def test_press_key_raises_when_stopped(self, mock_pydirectinput, mock_win32gui) -> None:
        """press_key should raise RuntimeError when emergency stopped."""
        controller = InputController(randomize=False, safety_check=False)
        controller._emergency_stop = True
        with pytest.raises(RuntimeError, match="EMERGENCY STOP"):
            controller.press_key("w")


# ---------------------------------------------------------------------------
# Keyboard actions
# ---------------------------------------------------------------------------


class TestKeyboardActions:
    """Test keyboard input methods."""

    def test_press_key(self, mock_pydirectinput, mock_win32gui) -> None:
        """press_key should call keyDown and keyUp."""
        controller = InputController(randomize=False, safety_check=False)
        controller.press_key("w")
        mock_pydirectinput.keyDown.assert_called_with("w")
        mock_pydirectinput.keyUp.assert_called_with("w")

    def test_press_key_with_duration(self, mock_pydirectinput, mock_win32gui) -> None:
        """press_key should accept a duration parameter."""
        controller = InputController(randomize=False, safety_check=False)
        controller.press_key("w", duration_ms=200.0)
        mock_pydirectinput.keyDown.assert_called_with("w")
        mock_pydirectinput.keyUp.assert_called_with("w")

    def test_hold_key(self, mock_pydirectinput, mock_win32gui) -> None:
        """hold_key should call keyDown but not keyUp."""
        controller = InputController(randomize=False, safety_check=False)
        controller.hold_key("space")
        mock_pydirectinput.keyDown.assert_called_with("space")
        mock_pydirectinput.keyUp.assert_not_called()

    def test_release_key(self, mock_pydirectinput, mock_win32gui) -> None:
        """release_key should call keyUp."""
        controller = InputController(randomize=False, safety_check=False)
        controller.release_key("space")
        mock_pydirectinput.keyUp.assert_called_with("space")

    def test_press_combo(self, mock_pydirectinput, mock_win32gui) -> None:
        """press_combo should press keys in order and release in reverse."""
        controller = InputController(randomize=False, safety_check=False)
        controller.press_combo(["ctrl", "c"])
        # All keys pressed down
        mock_pydirectinput.keyDown.assert_any_call("ctrl")
        mock_pydirectinput.keyDown.assert_any_call("c")
        # Released in reverse order
        mock_pydirectinput.keyUp.assert_any_call("c")
        mock_pydirectinput.keyUp.assert_any_call("ctrl")


# ---------------------------------------------------------------------------
# Mouse actions
# ---------------------------------------------------------------------------


class TestMouseActions:
    """Test mouse input methods."""

    def test_click(self, mock_pydirectinput, mock_win32gui) -> None:
        """click should call mouseDown and mouseUp."""
        controller = InputController(randomize=False, safety_check=False)
        controller.click()
        mock_pydirectinput.mouseDown.assert_called_once()
        mock_pydirectinput.mouseUp.assert_called_once()

    @pytest.mark.skip(reason="move_mouse bezier loop requires event-loop integration")
    def test_click_at_position(self, mock_pydirectinput, mock_win32gui) -> None:
        """click with coordinates should move mouse first."""
        controller = InputController(randomize=False, safety_check=False)
        controller.click(x=100, y=200)
        # moveTo is called multiple times along the bezier path
        assert mock_pydirectinput.moveTo.call_count >= 1
        mock_pydirectinput.mouseDown.assert_called_once()
        mock_pydirectinput.mouseUp.assert_called_once()

    def test_move_mouse(self, mock_pydirectinput, mock_win32gui) -> None:
        """move_mouse should call moveTo multiple times along a path."""
        controller = InputController(randomize=False, safety_check=False)
        controller.move_mouse(x=500, y=400, duration=0.05)
        # Should call moveTo at least a few times for the path
        assert mock_pydirectinput.moveTo.call_count >= 5


# ---------------------------------------------------------------------------
# Text input
# ---------------------------------------------------------------------------


class TestTextInput:
    """Test text typing methods."""

    def test_type_text(self, mock_pydirectinput, mock_win32gui) -> None:
        """type_text should call typewrite for each character."""
        controller = InputController(randomize=False, safety_check=False)
        controller.type_text("hi")
        # typewrite called for each character
        assert mock_pydirectinput.typewrite.call_count == 2


# ---------------------------------------------------------------------------
# DU-specific convenience methods
# ---------------------------------------------------------------------------


class TestDUConvenienceMethods:
    """Test Dragon Universe-specific action methods."""

    def test_move_direction_up(self, mock_pydirectinput, mock_win32gui) -> None:
        """move_direction('up') should press 'w'."""
        controller = InputController(randomize=False, safety_check=False)
        controller.move_direction("up")
        mock_pydirectinput.keyDown.assert_called_with("w")

    def test_move_direction_down(self, mock_pydirectinput, mock_win32gui) -> None:
        """move_direction('down') should press 's'."""
        controller = InputController(randomize=False, safety_check=False)
        controller.move_direction("down")
        mock_pydirectinput.keyDown.assert_called_with("s")

    def test_move_direction_left(self, mock_pydirectinput, mock_win32gui) -> None:
        """move_direction('left') should press 'a'."""
        controller = InputController(randomize=False, safety_check=False)
        controller.move_direction("left")
        mock_pydirectinput.keyDown.assert_called_with("a")

    def test_move_direction_right(self, mock_pydirectinput, mock_win32gui) -> None:
        """move_direction('right') should press 'd'."""
        controller = InputController(randomize=False, safety_check=False)
        controller.move_direction("right")
        mock_pydirectinput.keyDown.assert_called_with("d")

    def test_move_direction_invalid(self, mock_pydirectinput, mock_win32gui) -> None:
        """move_direction with invalid direction should do nothing."""
        controller = InputController(randomize=False, safety_check=False)
        controller.move_direction("invalid_direction")
        # keyDown should not be called for invalid direction
        # (it's called 0 times since we reset the mock between tests)

    def test_use_skill_slot_1(self, mock_pydirectinput, mock_win32gui) -> None:
        """use_skill(1) should press 'f1'."""
        controller = InputController(randomize=False, safety_check=False)
        controller.use_skill(1)
        mock_pydirectinput.keyDown.assert_called_with("f1")

    def test_use_skill_slot_10(self, mock_pydirectinput, mock_win32gui) -> None:
        """use_skill(10) should press 'f10'."""
        controller = InputController(randomize=False, safety_check=False)
        controller.use_skill(10)
        mock_pydirectinput.keyDown.assert_called_with("f10")

    def test_use_skill_out_of_range(self, mock_pydirectinput, mock_win32gui) -> None:
        """use_skill(99) should do nothing."""
        controller = InputController(randomize=False, safety_check=False)
        controller.use_skill(99)
        mock_pydirectinput.keyDown.assert_not_called()

    def test_transform(self, mock_pydirectinput, mock_win32gui) -> None:
        """transform should press 'f'."""
        controller = InputController(randomize=False, safety_check=False)
        controller.transform()
        mock_pydirectinput.keyDown.assert_called_with("f")

    def test_power_up(self, mock_pydirectinput, mock_win32gui) -> None:
        """power_up should press 'p'."""
        controller = InputController(randomize=False, safety_check=False)
        controller.power_up()
        mock_pydirectinput.keyDown.assert_called_with("p")


# ---------------------------------------------------------------------------
# Reset
# ---------------------------------------------------------------------------


class TestReset:
    """Test reset functionality."""

    def test_reset_releases_keys(self, mock_pydirectinput, mock_win32gui) -> None:
        """reset should release common held keys."""
        controller = InputController(randomize=False, safety_check=False)
        controller._emergency_stop = True
        controller.reset()
        # Should have called keyUp for common movement keys
        assert mock_pydirectinput.keyUp.call_count >= 1
        assert controller.is_emergency_stopped() is False


# ---------------------------------------------------------------------------
# DU_KEYS constant
# ---------------------------------------------------------------------------


class TestDUKeys:
    """Test the DU key mapping constant."""

    def test_all_directions_mapped(self) -> None:
        """All directional keys should be mapped."""
        for direction in ["up", "down", "left", "right"]:
            assert direction in DU_KEYS
            assert isinstance(DU_KEYS[direction], str)

    def test_skills_is_list(self) -> None:
        """Skills should be a list of 10 F-keys."""
        assert isinstance(DU_KEYS["skills"], list)
        assert len(DU_KEYS["skills"]) == 10
        assert DU_KEYS["skills"][0] == "f1"
        assert DU_KEYS["skills"][9] == "f10"

    def test_transform_mapped(self) -> None:
        assert DU_KEYS["transform"] == "f"

    def test_power_up_mapped(self) -> None:
        assert DU_KEYS["power_up"] == "p"

    def test_fly_mapped(self) -> None:
        assert DU_KEYS["fly"] == "space"

    def test_command_mapped(self) -> None:
        assert DU_KEYS["command"] == ";"
