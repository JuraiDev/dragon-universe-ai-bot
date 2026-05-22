"""
Input Controller for Dragon Universe AI Automation System.

Provides human-like keyboard and mouse input to the BYOND game window using
PyDirectInput with scan codes. All actions include randomization to mimic
human timing patterns.

Safety features:
- Window title verification before sending any input
- Emergency stop via F12 key
- Optional safety checks that can be disabled for testing
"""

from __future__ import annotations

import random
import threading
import time
from typing import Dict, List, Optional, Tuple

import numpy as np

# ---------------------------------------------------------------------------
# Optional imports with graceful fallbacks for demo / cross-platform testing
# ---------------------------------------------------------------------------
try:
    import pydirectinput
    pydirectinput.PAUSE = 0  # Disable default delays; we handle timing ourselves
    _HAS_PYDIRECTINPUT = True
except ImportError:  # pragma: no cover
    pydirectinput = None  # type: ignore[assignment]
    _HAS_PYDIRECTINPUT = False

try:
    import win32gui
    import win32con
    import win32api
    _HAS_WIN32 = True
except ImportError:  # pragma: no cover
    win32gui = None  # type: ignore[assignment]
    win32con = None  # type: ignore[assignment]
    win32api = None  # type: ignore[assignment]
    _HAS_WIN32 = False


# ---------------------------------------------------------------------------
# Dragon Universe key mapping
# ---------------------------------------------------------------------------
DU_KEYS: Dict[str, str | List[str]] = {
    'up': 'w',
    'down': 's',
    'left': 'a',
    'right': 'd',
    'fly': 'space',
    'descend': 'shift',
    'interact': 'enter',
    'cancel': 'esc',
    'target_lock': 'tab',
    'skills': ['f1', 'f2', 'f3', 'f4', 'f5', 'f6', 'f7', 'f8', 'f9', 'f10'],
    'transform': 'f',
    'power_up': 'p',
    'command': ';',  # Opens command input box
}

# Default BYOND / DU window title substring to search for
_DEFAULT_WINDOW_TITLE: str = "Dragon Universe"
# Emergency stop key
_EMERGENCY_STOP_KEY: str = "f12"


# ---------------------------------------------------------------------------
# Bezier curve utilities for human-like mouse movement
# ---------------------------------------------------------------------------
def _cubic_bezier(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    p3: Tuple[float, float],
    steps: int = 50,
) -> List[Tuple[int, int]]:
    """Return a list of (x, y) points along a cubic Bezier curve."""
    t_vals = np.linspace(0.0, 1.0, steps)
    points: List[Tuple[int, int]] = []
    for t in t_vals:
        u = 1.0 - t
        x = (
            u**3 * p0[0]
            + 3 * u**2 * t * p1[0]
            + 3 * u * t**2 * p2[0]
            + t**3 * p3[0]
        )
        y = (
            u**3 * p0[1]
            + 3 * u**2 * t * p1[1]
            + 3 * u * t**2 * p2[1]
            + t**3 * p3[1]
        )
        points.append((int(round(x)), int(round(y))))
    return points


def _add_jitter(
    points: List[Tuple[int, int]], magnitude: float = 2.0
) -> List[Tuple[int, int]]:
    """Add slight random jitter to a list of points."""
    jittered: List[Tuple[int, int]] = []
    for x, y in points:
        jx = x + int(round(random.uniform(-magnitude, magnitude)))
        jy = y + int(round(random.uniform(-magnitude, magnitude)))
        jittered.append((jx, jy))
    return jittered


# ---------------------------------------------------------------------------
# Human-like timing helpers
# ---------------------------------------------------------------------------
def _gaussian_duration(base_ms: float, variance_ms: float = 20.0) -> float:
    """Return a duration in seconds with Gaussian randomization."""
    duration_ms = random.gauss(base_ms, variance_ms)
    return max(0.01, duration_ms / 1000.0)


def _random_delay(base: float = 0.05, variance_ratio: float = 0.2) -> None:
    """Sleep for a randomized delay (base +/- variance_ratio)."""
    delay = base * (1.0 + random.uniform(-variance_ratio, variance_ratio))
    time.sleep(max(0.001, delay))


def _maybe_hesitate(chance: float = 0.1) -> None:
    """Occasionally pause to simulate human hesitation."""
    if random.random() < chance:
        time.sleep(random.uniform(0.05, 0.2))


# ---------------------------------------------------------------------------
# InputController class
# ---------------------------------------------------------------------------
class InputController:
    """Human-like input controller for the BYOND Dragon Universe game window.

    Wraps PyDirectInput to provide randomized keyboard and mouse actions that
    mimic human timing patterns. All actions include safety checks to ensure
    input is only sent to the verified BYOND game window.

    Args:
        randomize: Whether to enable human-like randomization on all actions.
        safety_check: Whether to verify the target window before sending input.
        window_title: Substring to match when looking for the game window.
    """

    def __init__(
        self,
        randomize: bool = True,
        safety_check: bool = True,
        window_title: Optional[str] = None,
    ) -> None:
        self.randomize = randomize
        self.safety_check = safety_check
        self.window_title = window_title or _DEFAULT_WINDOW_TITLE
        self._emergency_stop = False
        self._lock = threading.Lock()
        self._game_hwnd: Optional[int] = None

        # Safety check: verify we have the required libraries
        if safety_check and not _HAS_WIN32:
            raise RuntimeError(
                "win32gui/win32con not available. "
                "Install pywin32 or disable safety_check."
            )
        if not _HAS_PYDIRECTINPUT:
            raise RuntimeError(
                "pydirectinput not available. Install it: pip install pydirectinput"
            )

        # Start emergency-stop listener thread
        self._stop_thread = threading.Thread(target=self._emergency_stop_listener, daemon=True)
        self._stop_thread.start()

    # ------------------------------------------------------------------
    # Window management
    # ------------------------------------------------------------------
    def _find_game_window(self) -> Optional[int]:
        """Find the BYOND game window handle. Returns hwnd or None."""
        if not _HAS_WIN32:
            return None

        hwnds: List[int] = []

        def _enum_callback(hwnd: int, _extra: None) -> bool:
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd)
                if self.window_title.lower() in title.lower() or "byond" in title.lower():
                    hwnds.append(hwnd)
            return True

        try:
            win32gui.EnumWindows(_enum_callback, None)
        except Exception:
            pass

        return hwnds[0] if hwnds else None

    def focus_game_window(self) -> bool:
        """Bring the BYOND game window to the foreground.

        Returns:
            True if the window was found and focused, False otherwise.
        """
        if not _HAS_WIN32:
            return False

        self._game_hwnd = self._find_game_window()
        if self._game_hwnd is None:
            return False

        try:
            # Show the window if minimized
            if win32gui.IsIconic(self._game_hwnd):
                win32gui.ShowWindow(self._game_hwnd, win32con.SW_RESTORE)
            # Bring to foreground
            win32gui.SetForegroundWindow(self._game_hwnd)
            return True
        except Exception:
            return False

    def _verify_window_active(self) -> bool:
        """Check that the game window is currently active (foreground).

        Returns:
            True if the game window is active or safety checks are disabled.
        """
        if not self.safety_check:
            return True
        if not _HAS_WIN32:
            return True  # Can't verify; allow through in fallback mode

        try:
            foreground_hwnd = win32gui.GetForegroundWindow()
            if self._game_hwnd is None:
                self._game_hwnd = self._find_game_window()
            return foreground_hwnd == self._game_hwnd and self._game_hwnd is not None
        except Exception:
            return False

    def _check_emergency_stop(self) -> None:
        """Raise RuntimeError if emergency stop has been triggered."""
        if self._emergency_stop:
            raise RuntimeError("EMERGENCY STOP triggered (F12 pressed). Halting all input.")

    # ------------------------------------------------------------------
    # Emergency stop listener
    # ------------------------------------------------------------------
    def _emergency_stop_listener(self) -> None:
        """Background thread that monitors for the emergency stop key."""
        while True:
            try:
                if _HAS_WIN32 and win32api.GetAsyncKeyState(win32con.VK_F12) & 0x8000:
                    self._emergency_stop = True
                    break
            except Exception:
                pass
            time.sleep(0.05)

    # ------------------------------------------------------------------
    # Keyboard actions
    # ------------------------------------------------------------------
    def press_key(self, key: str, duration_ms: Optional[float] = None) -> None:
        """Press and release a key with human-like timing.

        Args:
            key: The key to press (e.g., 'w', 'enter', 'f1', ';').
            duration_ms: Override the base press duration in milliseconds.
                         If None, uses a randomized default (50-100ms).
        """
        self._check_emergency_stop()

        with self._lock:
            if self.safety_check and not self._verify_window_active():
                return

            base_dur = duration_ms if duration_ms is not None else random.uniform(50.0, 100.0)
            dur = _gaussian_duration(base_dur, 20.0) if self.randomize else base_dur / 1000.0

            pydirectinput.keyDown(key)
            time.sleep(dur)
            pydirectinput.keyUp(key)

            if self.randomize:
                _maybe_hesitate(chance=0.1)
                _random_delay(base=0.05)

    def hold_key(self, key: str) -> None:
        """Hold a key down until ``release_key`` is called.

        Args:
            key: The key to hold down.
        """
        self._check_emergency_stop()

        with self._lock:
            if self.safety_check and not self._verify_window_active():
                return
            pydirectinput.keyDown(key)

    def release_key(self, key: str) -> None:
        """Release a previously held key.

        Args:
            key: The key to release.
        """
        with self._lock:
            if self.safety_check and not self._verify_window_active():
                return
            pydirectinput.keyUp(key)
            if self.randomize:
                _random_delay(base=0.03)

    def press_combo(self, keys: List[str]) -> None:
        """Press a key combination (all keys down, then all up in reverse).

        Args:
            keys: Ordered list of keys for the combination (e.g., ['ctrl', 'c']).
        """
        self._check_emergency_stop()

        with self._lock:
            if self.safety_check and not self._verify_window_active():
                return

            # Press all keys down in order
            for key in keys:
                pydirectinput.keyDown(key)
                if self.randomize:
                    time.sleep(random.uniform(0.01, 0.03))

            # Small hold at the peak
            hold_time = _gaussian_duration(60.0, 15.0) if self.randomize else 0.06
            time.sleep(hold_time)

            # Release in reverse order
            for key in reversed(keys):
                pydirectinput.keyUp(key)
                if self.randomize:
                    time.sleep(random.uniform(0.01, 0.03))

            if self.randomize:
                _maybe_hesitate(chance=0.1)
                _random_delay(base=0.05)

    # ------------------------------------------------------------------
    # Mouse actions
    # ------------------------------------------------------------------
    def move_mouse(
        self,
        x: int,
        y: int,
        duration: float = 0.3,
    ) -> None:
        """Move the mouse to (x, y) along a human-like Bezier curve.

        Args:
            x: Target X screen coordinate.
            y: Target Y screen coordinate.
            duration: Target duration for the movement in seconds.
        """
        self._check_emergency_stop()

        with self._lock:
            if self.safety_check and not self._verify_window_active():
                return

            # Get current position
            try:
                if _HAS_WIN32:
                    cur_x, cur_y = win32gui.GetCursorPos()
                else:
                    cur_x, cur_y = pydirectinput.position()
            except Exception:
                cur_x, cur_y = pydirectinput.position()

            p0 = (float(cur_x), float(cur_y))
            p3 = (float(x), float(y))

            # Generate two random control points between start and end
            dx = p3[0] - p0[0]
            dy = p3[1] - p0[1]

            if self.randomize:
                # Control point 1: roughly 25-35% along with perpendicular offset
                t1 = random.uniform(0.25, 0.35)
                offset1 = random.uniform(-abs(dy) * 0.3, abs(dy) * 0.3) if dy != 0 else random.uniform(-50, 50)
                p1 = (
                    p0[0] + dx * t1 + offset1,
                    p0[1] + dy * t1 - offset1,
                )
                # Control point 2: roughly 65-75% along with perpendicular offset
                t2 = random.uniform(0.65, 0.75)
                offset2 = random.uniform(-abs(dy) * 0.2, abs(dy) * 0.2) if dy != 0 else random.uniform(-30, 30)
                p2 = (
                    p0[0] + dx * t2 + offset2,
                    p0[1] + dy * t2 - offset2,
                )
            else:
                p1 = (p0[0] + dx * 0.33, p0[1] + dy * 0.33)
                p2 = (p0[0] + dx * 0.66, p0[1] + dy * 0.66)

            # Build Bezier path
            steps = max(10, int(duration * 60))  # ~60 points per second
            points = _cubic_bezier(p0, p1, p2, p3, steps=steps)

            if self.randomize:
                points = _add_jitter(points, magnitude=random.uniform(1.0, 3.0))

            # Execute movement with variable timing between steps
            step_delay = duration / max(len(points) - 1, 1)
            for i, (px, py) in enumerate(points):
                pydirectinput.moveTo(px, py)
                # Variable delay: some steps faster, some slower
                if self.randomize:
                    d = step_delay * (1.0 + random.uniform(-0.3, 0.3))
                else:
                    d = step_delay
                time.sleep(max(0.001, d))

            if self.randomize:
                _maybe_hesitate(chance=0.1)

    def click(self, x: Optional[int] = None, y: Optional[int] = None) -> None:
        """Perform a left mouse click.

        Args:
            x: Optional X coordinate. If provided, mouse moves there first.
            y: Optional Y coordinate. If provided, mouse moves there first.
        """
        self._check_emergency_stop()

        with self._lock:
            if self.safety_check and not self._verify_window_active():
                return

            if x is not None and y is not None:
                self.move_mouse(x, y)

            # Randomized click duration
            click_dur = _gaussian_duration(80.0, 15.0) if self.randomize else 0.08
            pydirectinput.mouseDown()
            time.sleep(click_dur)
            pydirectinput.mouseUp()

            if self.randomize:
                _maybe_hesitate(chance=0.1)
                _random_delay(base=0.05)

    # ------------------------------------------------------------------
    # Text input
    # ------------------------------------------------------------------
    def type_text(self, text: str) -> None:
        """Type text with human-like variable speed.

        Each character is typed with a random delay to simulate real typing.

        Args:
            text: The text string to type.
        """
        self._check_emergency_stop()

        with self._lock:
            if self.safety_check and not self._verify_window_active():
                return

            for char in text:
                pydirectinput.typewrite(char, interval=0)

                if self.randomize:
                    # Variable typing speed: base ~60-120 WPM range
                    delay = random.gauss(0.08, 0.025)
                    delay = max(0.01, min(0.25, delay))
                    time.sleep(delay)
                    # Occasional longer pause (typo correction thinking)
                    if random.random() < 0.03:
                        time.sleep(random.uniform(0.2, 0.5))
                else:
                    time.sleep(0.05)

            if self.randomize:
                _maybe_hesitate(chance=0.1)

    def send_command(self, command: str) -> None:
        """Send a BYOND command via the in-game command box.

        Opens the command input (semicolon), types the command, and presses Enter.

        Args:
            command: The command string to send (e.g., 'say Hello').
        """
        self._check_emergency_stop()

        with self._lock:
            if self.safety_check and not self._verify_window_active():
                return

            # Open command box with semicolon
            semicolon_dur = _gaussian_duration(60.0, 15.0) if self.randomize else 0.06
            pydirectinput.keyDown(DU_KEYS['command'])  # type: ignore[arg-type]
            time.sleep(semicolon_dur)
            pydirectinput.keyUp(DU_KEYS['command'])  # type: ignore[arg-type]

            if self.randomize:
                _random_delay(base=0.1)
                _maybe_hesitate(chance=0.1)

            # Type the command
            self.type_text(command)

            if self.randomize:
                _random_delay(base=0.1)

            # Press Enter to submit
            enter_dur = _gaussian_duration(60.0, 15.0) if self.randomize else 0.06
            pydirectinput.keyDown('return')
            time.sleep(enter_dur)
            pydirectinput.keyUp('return')

            if self.randomize:
                _random_delay(base=0.1)

    # ------------------------------------------------------------------
    # DU-specific convenience methods
    # ------------------------------------------------------------------
    def move_direction(self, direction: str, duration_ms: Optional[float] = None) -> None:
        """Press a movement key.

        Args:
            direction: One of 'up', 'down', 'left', 'right'.
            duration_ms: How long to hold the key, in milliseconds.
        """
        key = DU_KEYS.get(direction)
        if isinstance(key, str):
            self.press_key(key, duration_ms=duration_ms)

    def use_skill(self, slot: int) -> None:
        """Use a skill bound to an F-key slot (1-10).

        Args:
            slot: Skill slot number (1-10), maps to F1-F10.
        """
        skills = DU_KEYS.get('skills')
        if isinstance(skills, list) and 1 <= slot <= len(skills):
            self.press_key(skills[slot - 1])

    def transform(self) -> None:
        """Press the transform key."""
        key = DU_KEYS.get('transform')
        if isinstance(key, str):
            self.press_key(key)

    def power_up(self) -> None:
        """Press the power-up key."""
        key = DU_KEYS.get('power_up')
        if isinstance(key, str):
            self.press_key(key)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def reset(self) -> None:
        """Release all held keys and reset state."""
        if not _HAS_PYDIRECTINPUT:
            return
        # Release common keys that might be stuck
        for key in ['w', 'a', 's', 'd', 'space', 'shift', 'f', 'p', 'tab']:
            try:
                pydirectinput.keyUp(key)
            except Exception:
                pass
        self._emergency_stop = False

    def is_emergency_stopped(self) -> bool:
        """Return True if emergency stop has been triggered."""
        return self._emergency_stop

    def clear_emergency_stop(self) -> None:
        """Clear the emergency stop flag (use with caution)."""
        self._emergency_stop = False
