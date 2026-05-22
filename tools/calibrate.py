#!/usr/bin/env python3
"""
DU AI Bot -- Template Calibration Tool

An interactive CLI tool that helps users capture UI templates from their
Dragon Universe game window WITHOUT manual cropping.

Uses OpenCV with mouse callbacks for click-and-drag ROI selection. The user
simply clicks and drags to select each UI element on a live screenshot.

Usage::

    python tools/calibrate.py [--output DIR] [--templates LIST]

Examples::

    python tools/calibrate.py
    python tools/calibrate.py --output assets/templates
    python tools/calibrate.py --templates health_bar,energy_bar,chat_box
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

# ---------------------------------------------------------------------------
# Default templates to calibrate
# ---------------------------------------------------------------------------
DEFAULT_TEMPLATES: List[Dict[str, Any]] = [
    {
        "name": "health_bar",
        "description": "HEALTH BAR",
        "help_text": "Select your health bar (the red/green bar showing HP)",
        "filename": "health_bar.png",
    },
    {
        "name": "energy_bar",
        "description": "ENERGY BAR",
        "help_text": "Select your energy/ki bar (the blue/yellow bar showing energy)",
        "filename": "energy_bar.png",
    },
    {
        "name": "chat_box",
        "description": "CHAT BOX area",
        "help_text": "Select the chat box region (where game messages appear)",
        "filename": "chat_box.png",
    },
    {
        "name": "enemy_indicator",
        "description": "ENEMY INDICATOR",
        "help_text": "Select the enemy indicator/icon (red marker above enemies)",
        "filename": "enemy_indicator.png",
    },
    {
        "name": "menu_button",
        "description": "MENU BUTTON",
        "help_text": "Select the menu/settings button",
        "filename": "menu_button.png",
    },
    {
        "name": "player_avatar",
        "description": "PLAYER AVATAR",
        "help_text": "Select your character avatar/portrait",
        "filename": "player_avatar.png",
    },
]

# ---------------------------------------------------------------------------
# Banner
# ---------------------------------------------------------------------------
BANNER: str = r"""
===============================================================
           DU AI Bot -- Template Calibration Tool
===============================================================
"""

INSTRUCTIONS: str = """
Instructions:
  1. Make sure Dragon Universe is visible on screen
  2. The tool will capture your screen
  3. For each template, click and drag to select the UI element
  4. Press 'r' to reset the selection
  5. Press 's' to save the selected region
  6. Press 'q' to skip the current template
  7. Press ESC to abort
"""

# ---------------------------------------------------------------------------
# Global state for mouse callback
# ---------------------------------------------------------------------------
_roi_state: Dict[str, Any] = {
    "drawing": False,
    "start_x": -1,
    "start_y": -1,
    "end_x": -1,
    "end_y": -1,
    "confirmed": False,
    "reset": False,
    "skipped": False,
    "frame": None,
    "overlay": None,
}


# ---------------------------------------------------------------------------
# Mouse callback
# ---------------------------------------------------------------------------
def _mouse_callback(event: int, x: int, y: int, flags: int, param: Any) -> None:
    """Handle mouse events for ROI selection."""
    global _roi_state

    if event == cv2.EVENT_LBUTTONDOWN:
        _roi_state["drawing"] = True
        _roi_state["start_x"] = x
        _roi_state["start_y"] = y
        _roi_state["end_x"] = x
        _roi_state["end_y"] = y

    elif event == cv2.EVENT_MOUSEMOVE and _roi_state["drawing"]:
        _roi_state["end_x"] = x
        _roi_state["end_y"] = y

    elif event == cv2.EVENT_LBUTTONUP:
        _roi_state["drawing"] = False
        _roi_state["end_x"] = x
        _roi_state["end_y"] = y


# ---------------------------------------------------------------------------
# Screen capture
# ---------------------------------------------------------------------------
def capture_fullscreen() -> Optional[np.ndarray]:
    """Capture the entire primary monitor.

    Returns:
        BGR numpy array of the screenshot, or None on failure.
    """
    # Try bettercam first
    try:
        import bettercam
        camera = bettercam.create(output_idx=0, output_color="BGR")
        frame = camera.grab()
        if frame is not None and frame.size > 0:
            return frame
    except Exception:
        pass

    # Fallback to mss
    try:
        import mss
        with mss.mss() as sct:
            monitor = sct.monitors[0]
            screenshot = sct.grab(monitor)
            arr = np.frombuffer(screenshot.bgra, dtype=np.uint8)
            arr = arr.reshape((screenshot.height, screenshot.width, 4))
            return arr[:, :, :3].copy()  # BGR
    except Exception:
        pass

    # Last resort: OpenCV video capture
    try:
        cap = cv2.VideoCapture(0)
        if cap.isOpened():
            ret, frame = cap.read()
            cap.release()
            if ret:
                return frame
    except Exception:
        pass

    return None


def detect_byond_window() -> Optional[Tuple[int, int, int, int]]:
    """Detect the BYOND / Dragon Universe window on screen.

    Returns:
        Tuple of (left, top, width, height) if found, None otherwise.
    """
    if sys.platform.startswith("win"):
        try:
            import win32gui

            def enum_callback(hwnd: int, extra: Any) -> None:
                if not win32gui.IsWindowVisible(hwnd):
                    return
                title = win32gui.GetWindowText(hwnd)
                if "byond" in title.lower() or "dragon universe" in title.lower():
                    rect = win32gui.GetWindowRect(hwnd)
                    extra.append((hwnd, rect, title))

            found: List[Any] = []
            win32gui.EnumWindows(enum_callback, found)
            for hwnd, rect, title in found:
                left, top, right, bottom = rect
                w, h = right - left, bottom - top
                if w > 100 and h > 100:
                    print(f"  [Detected window: '{title}' at ({left}, {top}, {w}x{h})]")
                    return (left, top, w, h)
        except Exception:
            pass

    return None


# ---------------------------------------------------------------------------
# ROI selection UI
# ---------------------------------------------------------------------------
def select_roi(
    frame: np.ndarray,
    template_name: str,
    description: str,
    help_text: str,
    index: int,
    total: int,
) -> Optional[Tuple[int, int, int, int]]:
    """Open an interactive window for the user to select a ROI.

    Args:
        frame: Full screenshot to display.
        template_name: Internal name of the template.
        description: Human-readable description.
        help_text: Additional help text to display.
        index: Current template index (1-based).
        total: Total number of templates.

    Returns:
        Selected ROI as (x, y, w, h) or None if skipped.
    """
    global _roi_state

    # Reset state
    _roi_state = {
        "drawing": False,
        "start_x": -1,
        "start_y": -1,
        "end_x": -1,
        "end_y": -1,
        "confirmed": False,
        "reset": False,
        "skipped": False,
        "frame": frame.copy(),
        "overlay": frame.copy(),
    }

    window_name = f"DU Bot Calibration [{index}/{total}]"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(window_name, _mouse_callback)

    # Try to make window a reasonable size
    h, w = frame.shape[:2]
    display_w = min(1600, w)
    display_h = int(display_w * h / w)
    cv2.resizeWindow(window_name, display_w, display_h)

    selected_roi: Optional[Tuple[int, int, int, int]] = None

    while True:
        overlay = _roi_state["frame"].copy()

        # Draw title bar with instructions
        title_h = 80
        cv2.rectangle(overlay, (0, 0), (w, title_h), (30, 30, 30), -1)

        # Template info
        title_text = f"[{index}/{total}] Select: {description}"
        cv2.putText(
            overlay,
            title_text,
            (20, 35),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (0, 255, 255),
            2,
        )

        cv2.putText(
            overlay,
            help_text,
            (20, 65),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (200, 200, 200),
            1,
        )

        # Draw current ROI if being selected
        if _roi_state["start_x"] >= 0 and _roi_state["end_x"] >= 0:
            x1 = min(_roi_state["start_x"], _roi_state["end_x"])
            y1 = min(_roi_state["start_y"], _roi_state["end_y"])
            x2 = max(_roi_state["start_x"], _roi_state["end_x"])
            y2 = max(_roi_state["start_y"], _roi_state["end_y"])

            if x2 - x1 > 5 and y2 - y1 > 5:
                # Semi-transparent overlay
                roi_overlay = overlay.copy()
                cv2.rectangle(roi_overlay, (x1, y1), (x2, y2), (0, 255, 0), 2)
                cv2.rectangle(roi_overlay, (x1, y1), (x2, y2), (0, 255, 0), -1)
                overlay = cv2.addWeighted(overlay, 0.7, roi_overlay, 0.3, 0)

                # Draw dimensions
                roi_w, roi_h = x2 - x1, y2 - y1
                dim_text = f"{roi_w}x{roi_h}"
                cv2.putText(
                    overlay,
                    dim_text,
                    (x1 + 5, y1 - 10),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 255, 0),
                    2,
                )

        # Draw controls at the bottom
        ctrl_y = h - 40
        cv2.rectangle(overlay, (0, ctrl_y - 30), (w, h), (30, 30, 30), -1)
        controls = (
            "Controls: Click & drag = select  |  "
            "S = Save  |  R = Reset  |  Q = Skip  |  ESC = Abort"
        )
        cv2.putText(
            overlay,
            controls,
            (20, ctrl_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (180, 180, 180),
            1,
        )

        cv2.imshow(window_name, overlay)
        key = cv2.waitKey(15) & 0xFF

        if key == 27:  # ESC - abort
            cv2.destroyWindow(window_name)
            return None

        elif key == ord("s") or key == ord("S"):  # Save
            if _roi_state["start_x"] >= 0 and _roi_state["end_x"] >= 0:
                x1 = min(_roi_state["start_x"], _roi_state["end_x"])
                y1 = min(_roi_state["start_y"], _roi_state["end_y"])
                x2 = max(_roi_state["start_x"], _roi_state["end_x"])
                y2 = max(_roi_state["start_y"], _roi_state["end_y"])
                roi_w = x2 - x1
                roi_h = y2 - y1

                if roi_w > 5 and roi_h > 5:
                    selected_roi = (x1, y1, roi_w, roi_h)
                    cv2.destroyWindow(window_name)
                    return selected_roi

        elif key == ord("r") or key == ord("R"):  # Reset
            _roi_state["start_x"] = -1
            _roi_state["start_y"] = -1
            _roi_state["end_x"] = -1
            _roi_state["end_y"] = -1
            _roi_state["drawing"] = False

        elif key == ord("q") or key == ord("Q"):  # Skip
            cv2.destroyWindow(window_name)
            return None

    cv2.destroyWindow(window_name)
    return selected_roi


def preview_roi(frame: np.ndarray, roi: Tuple[int, int, int, int], template_name: str) -> bool:
    """Show a preview of the selected ROI and ask for confirmation.

    Args:
        frame: Full screenshot.
        roi: Selected ROI as (x, y, w, h).
        template_name: Name of the template being saved.

    Returns:
        True if the user confirms, False to re-select.
    """
    x, y, w, h = roi
    x = max(0, x)
    y = max(0, y)

    if y + h > frame.shape[0]:
        h = frame.shape[0] - y
    if x + w > frame.shape[1]:
        w = frame.shape[1] - x

    cropped = frame[y : y + h, x : x + w]

    # Scale up small previews
    preview = cropped.copy()
    min_dim = 200
    if h < min_dim or w < min_dim:
        scale = max(min_dim / w, min_dim / h)
        new_w = int(w * scale)
        new_h = int(h * scale)
        preview = cv2.resize(preview, (new_w, new_h), interpolation=cv2.INTER_NEAREST)

    # Add confirmation text
    ph, pw = preview.shape[:2]
    text_overlay = np.zeros((ph + 60, pw, 3), dtype=np.uint8)
    text_overlay[:ph, :pw] = preview
    cv2.rectangle(text_overlay, (0, ph), (pw, ph + 60), (40, 40, 40), -1)

    cv2.putText(
        text_overlay,
        f"Template: {template_name}",
        (10, ph + 25),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (0, 255, 255),
        2,
    )
    cv2.putText(
        text_overlay,
        "Press S to confirm | R to re-select",
        (10, ph + 48),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.5,
        (200, 200, 200),
        1,
    )

    window_name = "Preview - Confirm Selection"
    cv2.namedWindow(window_name, cv2.WINDOW_AUTOSIZE)
    cv2.imshow(window_name, text_overlay)

    result = False
    while True:
        key = cv2.waitKey(0) & 0xFF
        if key == ord("s") or key == ord("S"):
            result = True
            break
        elif key == ord("r") or key == ord("R"):
            result = False
            break
        elif key == 27:  # ESC = cancel
            result = False
            break

    cv2.destroyWindow(window_name)
    return result


# ---------------------------------------------------------------------------
# Main calibration flow
# ---------------------------------------------------------------------------
def run_calibration(
    output_dir: str,
    templates: Optional[List[Dict[str, Any]]] = None,
) -> int:
    """Run the full interactive calibration flow.

    Args:
        output_dir: Directory to save template PNG files.
        templates: Optional list of template definitions to override defaults.

    Returns:
        Number of templates successfully saved.
    """
    templates = templates or DEFAULT_TEMPLATES

    print(BANNER)

    # Check for BYOND window
    print("[*] Checking for Dragon Universe / BYOND window...")
    window_rect = detect_byond_window()
    if window_rect:
        left, top, w, h = window_rect
        print(f"    [OK] Game window detected at ({left}, {top}, {w}x{h})")
    else:
        print("    [!] Game window not detected -- capturing full screen")
        print("        Make sure Dragon Universe is visible!")

    print(INSTRUCTIONS)
    input("    Press ENTER to start capturing...")

    # Capture screen
    print("\n[*] Capturing screen...")
    frame = capture_fullscreen()
    if frame is None:
        print("[ERROR] Failed to capture screen!")
        print("  - Make sure you have a screen capture library installed:")
        print("    pip install bettercam mss opencv-python")
        return 0

    print(f"    [OK] Captured frame: {frame.shape[1]}x{frame.shape[0]}")

    # Ensure output directory exists
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    # Process each template
    saved_count = 0
    total = len(templates)

    print(f"\n[*] Starting calibration for {total} templates...")
    print("=" * 60)

    for i, tmpl in enumerate(templates, 1):
        name = tmpl["name"]
        description = tmpl["description"]
        filename = tmpl["filename"]
        help_text = tmpl.get("help_text", f"Select the {description}")

        print(f"\n[{i}/{total}] {description}")
        print(f"      {help_text}")

        # Check if template already exists
        existing_path = out_path / filename
        if existing_path.exists():
            print(f"      [!] Template already exists: {existing_path}")
            response = input("      Overwrite? (y/n/skip): ").strip().lower()
            if response == "skip" or response == "s":
                print(f"      [Skipped]")
                continue
            elif response != "y" and response != "yes":
                print(f"      [Skipped]")
                continue

        # ROI selection loop (allows re-selection)
        while True:
            roi = select_roi(
                frame=frame,
                template_name=name,
                description=description,
                help_text=help_text,
                index=i,
                total=total,
            )

            if roi is None:
                print(f"      [Skipped]")
                break

            # Preview and confirm
            confirmed = preview_roi(frame, roi, name)
            if confirmed:
                x, y, w, h = roi
                # Clamp to frame bounds
                x = max(0, min(x, frame.shape[1] - 1))
                y = max(0, min(y, frame.shape[0] - 1))
                w = min(w, frame.shape[1] - x)
                h = min(h, frame.shape[0] - y)

                cropped = frame[y : y + h, x : x + w]
                save_path = out_path / filename
                cv2.imwrite(str(save_path), cropped)
                print(f"      [Saved] {save_path} ({w}x{h})")
                saved_count += 1
                break
            else:
                print(f"      [Re-selecting...]")

    # Summary
    print("\n" + "=" * 60)
    print(f"Calibration complete! {saved_count}/{total} templates saved to {out_path}")
    if saved_count < total:
        missing = [
            t["name"] for t in templates
            if not (out_path / t["filename"]).exists()
        ]
        print(f"  Missing templates: {', '.join(missing)}")
        print(f"  Re-run: python tools/calibrate.py")
    else:
        print("  All templates captured successfully!")

    print(f"\n  Next step: Run the bot with 'python du_bot.py'")
    cv2.destroyAllWindows()
    return saved_count


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="calibrate",
        description="Interactive template calibration tool for DU AI Bot",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python tools/calibrate.py                    # Calibrate all default templates
  python tools/calibrate.py -o assets/templates  # Custom output directory
  python tools/calibrate.py -t health_bar,energy_bar  # Only calibrate specific ones
        """,
    )
    parser.add_argument(
        "--output",
        "-o",
        type=str,
        default="assets/templates",
        help="Output directory for template images (default: assets/templates)",
    )
    parser.add_argument(
        "--templates",
        "-t",
        type=str,
        default=None,
        help="Comma-separated list of template names to calibrate",
    )
    parser.add_argument(
        "--fullscreen",
        "-f",
        action="store_true",
        help="Capture fullscreen (ignore window detection)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Main entry point for the calibration tool."""
    args = _parse_args(argv)

    # Filter templates if requested
    templates = None
    if args.templates:
        names = [n.strip() for n in args.templates.split(",")]
        templates = [t for t in DEFAULT_TEMPLATES if t["name"] in names]
        if not templates:
            print(f"[ERROR] No matching templates found in: {names}")
            print(f"Available: {', '.join(t['name'] for t in DEFAULT_TEMPLATES)}")
            return 1

    try:
        saved = run_calibration(output_dir=args.output, templates=templates)
        return 0 if saved > 0 else 1
    except KeyboardInterrupt:
        print("\n\n[!] Calibration aborted by user")
        cv2.destroyAllWindows()
        return 130
    except Exception as exc:
        print(f"\n[ERROR] Calibration failed: {exc}")
        cv2.destroyAllWindows()
        return 1


if __name__ == "__main__":
    sys.exit(main())
