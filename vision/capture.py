"""
Screen capture module for the Dragon Universe AI Automation System.

Provides high-performance screen capture using BetterCam (Windows Desktop Duplication API)
with a fallback to MSS for cross-platform compatibility.

The :class:`ScreenCapture` class auto-detects the BYOND game window, captures frames
at the requested FPS, and returns them as BGR numpy arrays suitable for OpenCV processing.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Callable, Optional

import numpy as np

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Platform helpers
# ---------------------------------------------------------------------------

def _is_windows() -> bool:
    """Return ``True`` if running on Windows."""
    return sys.platform.startswith("win")


def _get_window_rect(title_substring: str) -> Optional[tuple[int, int, int, int]]:
    """Find the first top-level window whose title contains *title_substring*.

    Returns a ``(left, top, right, bottom)`` rectangle in screen coordinates,
    or ``None`` if no matching window is found.
    """
    if not _is_windows():
        logger.debug("Window detection is only supported on Windows")
        return None

    try:
        import win32gui
    except ImportError:  # pragma: no cover
        logger.warning("pywin32 not installed; cannot detect game window")
        return None

    result: Optional[tuple[int, int, int, int]] = None

    def _enum_callback(hwnd: int, _: None) -> None:
        nonlocal result
        if result is not None:
            return
        if not win32gui.IsWindowVisible(hwnd):
            return
        try:
            text = win32gui.GetWindowText(hwnd)
        except Exception:
            return
        if title_substring.lower() in text.lower():
            try:
                rect = win32gui.GetWindowRect(hwnd)
                # Filter out minimised / zero-area windows
                if rect[2] > rect[0] and rect[3] > rect[1]:
                    result = rect
            except Exception:
                pass

    win32gui.EnumWindows(_enum_callback, None)
    return result


# ---------------------------------------------------------------------------
# ScreenCapture
# ---------------------------------------------------------------------------

class ScreenCapture:
    """High-performance screen capture for the BYOND *Dragon Universe* window.

    The class first tries to use **BetterCam** (Windows Desktop Duplication API)
    and falls back to **MSS** if BetterCam is unavailable.  The capture runs in a
    background thread so callers can always grab the latest frame without blocking.

    Parameters
    ----------
    target_fps:
        Desired capture framerate.  The actual rate may be lower if the CPU
        cannot keep up.
    region:
        Optional manual capture region ``(x, y, width, height)`` in screen
        coordinates.  When *None* the class attempts to auto-detect the game
        window.
    """

    # Titles to search for when auto-detecting the BYOND window
    _WINDOW_TITLES = ("BYOND", "Dragon Universe")

    def __init__(
        self,
        target_fps: int = 30,
        region: Optional[tuple[int, int, int, int]] = None,
    ) -> None:
        self.target_fps = max(1, target_fps)
        self._requested_region = region  # (x, y, w, h) or None

        # Internal state
        self._latest_frame: Optional[np.ndarray] = None
        self._capture_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._running = False

        # Backend handles (populated in *start*)
        self._bettercam: Optional[object] = None
        self._mss: Optional[object] = None
        self._mss_monitor: Optional[dict] = None
        self._backend_name: str = "none"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the background capture thread.

        This method is safe to call multiple times; subsequent calls are ignored
        while the capture is already running.
        """
        if self._running:
            logger.debug("ScreenCapture.start() called while already running")
            return

        region = self._get_effective_region()
        if region is None:
            logger.warning(
                "No capture region available.  "
                "Call get_game_window_region() to check window detection."
            )
            # Still start the thread; it will retry periodically.

        self._stop_event.clear()
        self._running = True

        # Attempt to initialise a capture backend
        if not self._init_bettercam(region):
            if not self._init_mss(region):
                logger.error(
                    "No capture backend available.  "
                    "Install bettercam or mss:  pip install bettercam mss"
                )
                self._running = False
                return

        self._capture_thread = threading.Thread(
            target=self._capture_loop,
            name="ScreenCaptureThread",
            daemon=True,
        )
        self._capture_thread.start()
        logger.info(
            "ScreenCapture started — backend=%s fps=%d region=%s",
            self._backend_name,
            self.target_fps,
            region,
        )

    def stop(self) -> None:
        """Stop the background capture thread and release resources."""
        if not self._running:
            return

        logger.info("ScreenCapture stopping …")
        self._stop_event.set()
        self._running = False

        if self._capture_thread is not None:
            self._capture_thread.join(timeout=2.0)
            self._capture_thread = None

        self._release_backends()
        with self._lock:
            self._latest_frame = None

        logger.info("ScreenCapture stopped")

    def get_latest_frame(self) -> Optional[np.ndarray]:
        """Return the most recently captured frame.

        Returns
        -------
        np.ndarray or None
            A BGR ``uint8`` numpy array with shape ``(H, W, 3)``, or ``None``
            if no frame has been captured yet.
        """
        with self._lock:
            if self._latest_frame is None:
                return None
            # Return a copy so callers cannot mutate internal state
            return self._latest_frame.copy()

    def get_game_window_region(self) -> Optional[tuple[int, int, int, int]]:
        """Auto-detect the BYOND / Dragon Universe window region.

        Scans all visible top-level windows and returns the bounding box of the
        first window whose title contains "BYOND" or "Dragon Universe".

        Returns
        -------
        tuple[int, int, int, int] or None
            ``(x, y, width, height)`` in screen coordinates, or ``None`` when
            the window cannot be found (e.g. the game is not running).
        """
        if not _is_windows():
            logger.debug("Window auto-detection requires Windows")
            return None

        for title in self._WINDOW_TITLES:
            rect = _get_window_rect(title)
            if rect is not None:
                x, y, right, bottom = rect
                w, h = right - x, bottom - y
                logger.info(
                    "Detected game window '%s' at (%d, %d, %d, %d)",
                    title,
                    x,
                    y,
                    w,
                    h,
                )
                return (x, y, w, h)

        logger.debug(
            "No game window found (tried titles: %s)", self._WINDOW_TITLES
        )
        return None

    @property
    def is_running(self) -> bool:
        """``True`` when the capture thread is active."""
        return self._running

    @property
    def backend(self) -> str:
        """Name of the active capture backend (``'bettercam'``, ``'mss'``, or ``'none'``)."""
        return self._backend_name

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_effective_region(self) -> Optional[tuple[int, int, int, int]]:
        """Return the capture region to use, falling back to auto-detect."""
        if self._requested_region is not None:
            return self._requested_region
        return self.get_game_window_region()

    # ----- BetterCam backend ------------------------------------------

    def _init_bettercam(
        self, region: Optional[tuple[int, int, int, int]]
    ) -> bool:
        """Try to initialise the BetterCam (Desktop Duplication) backend.

        Returns ``True`` on success.
        """
        try:
            import bettercam
        except ImportError:
            logger.debug("bettercam not installed")
            return False

        try:
            if region is not None:
                x, y, w, h = region
                self._bettercam = bettercam.create(
                    output_idx=0,
                    region=(x, y, x + w, y + h),
                    output_color="BGR",
                )
            else:
                # Full-screen capture; region will be cropped later
                self._bettercam = bettercam.create(
                    output_idx=0,
                    output_color="BGR",
                )
            self._backend_name = "bettercam"
            return True
        except Exception as exc:
            logger.warning("BetterCam init failed: %s", exc)
            self._bettercam = None
            return False

    # ----- MSS backend ------------------------------------------------

    def _init_mss(self, region: Optional[tuple[int, int, int, int]]) -> bool:
        """Try to initialise the MSS (cross-platform) backend.

        Returns ``True`` on success.
        """
        try:
            import mss
        except ImportError:
            logger.debug("mss not installed")
            return False

        try:
            self._mss = mss.mss()
            if region is not None:
                x, y, w, h = region
                self._mss_monitor = {
                    "left": x,
                    "top": y,
                    "width": w,
                    "height": h,
                }
            else:
                self._mss_monitor = self._mss.monitors[0]  # primary monitor
            self._backend_name = "mss"
            return True
        except Exception as exc:
            logger.warning("MSS init failed: %s", exc)
            self._mss = None
            return False

    # ----- Resource cleanup -------------------------------------------

    def _release_backends(self) -> None:
        """Release any active capture backend resources."""
        if self._bettercam is not None:
            try:
                self._bettercam.stop()
            except Exception as exc:
                logger.debug("Error stopping BetterCam: %s", exc)
            self._bettercam = None

        if self._mss is not None:
            try:
                self._mss.close()
            except Exception as exc:
                logger.debug("Error closing MSS: %s", exc)
            self._mss = None

        self._backend_name = "none"

    # ----- Capture loop -----------------------------------------------

    def _capture_loop(self) -> None:
        """Background thread: continuously grab frames and store the latest."""
        interval = 1.0 / self.target_fps
        frame_count = 0
        error_count = 0
        last_log_time = time.monotonic()

        while not self._stop_event.is_set():
            loop_start = time.monotonic()

            try:
                frame = self._grab_frame()
            except Exception as exc:
                error_count += 1
                if error_count <= 5 or error_count % 50 == 0:
                    logger.warning("Frame grab error (#%d): %s", error_count, exc)
                frame = None

            if frame is not None:
                with self._lock:
                    self._latest_frame = frame
                frame_count += 1
                error_count = 0

            # Periodic stats logging
            now = time.monotonic()
            if now - last_log_time >= 60.0:
                elapsed = now - last_log_time
                actual_fps = frame_count / elapsed if elapsed > 0 else 0
                logger.info(
                    "Capture stats — frames=%d actual_fps=%.1f errors=%d",
                    frame_count,
                    actual_fps,
                    error_count,
                )
                frame_count = 0
                error_count = 0
                last_log_time = now

            # Adaptive sleep to maintain target FPS
            sleep_time = interval - (time.monotonic() - loop_start)
            if sleep_time > 0:
                time.sleep(sleep_time)

    def _grab_frame(self) -> Optional[np.ndarray]:
        """Grab a single frame from the active backend.

        Returns a BGR ``uint8`` numpy array, or ``None`` on failure.
        """
        # --- BetterCam path ---
        if self._bettercam is not None:
            try:
                arr: np.ndarray = self._bettercam.grab()
                if arr is None or arr.size == 0:
                    return None
                # Ensure contiguous BGR uint8 array
                if arr.dtype != np.uint8:
                    arr = arr.astype(np.uint8)
                if len(arr.shape) == 2:
                    # Grayscale — expand to 3 channels
                    arr = np.stack([arr] * 3, axis=-1)
                elif arr.shape[2] == 4:
                    # Drop alpha if present
                    arr = arr[:, :, :3]
                return np.ascontiguousarray(arr)
            except Exception as exc:
                logger.debug("BetterCam grab failed: %s", exc)
                return None

        # --- MSS path ---
        if self._mss is not None and self._mss_monitor is not None:
            try:
                import mss.tools
                sct_img = self._mss.grab(self._mss_monitor)
                if sct_img is None:
                    return None
                # MSS returns BGRA; convert to BGR
                arr = np.frombuffer(sct_img.bgra, dtype=np.uint8)
                arr = arr.reshape((sct_img.height, sct_img.width, 4))
                return arr[:, :, :3].copy()  # strip alpha
            except Exception as exc:
                logger.debug("MSS grab failed: %s", exc)
                return None

        # No backend available
        return None

    # ------------------------------------------------------------------
    # Context manager support
    # ------------------------------------------------------------------

    def __enter__(self) -> "ScreenCapture":
        self.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.stop()
