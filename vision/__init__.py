"""
Vision module for the Dragon Universe AI Automation System.

Captures the game screen, matches UI templates, and reads text via OCR
to provide structured game-state information to the brain module.

Modules
-------
capture
    :class:`ScreenCapture` — high-performance screen capture (BetterCam / MSS).
matcher
    :class:`TemplateMatcher` + :class:`MatchResult` — OpenCV template matching.
ocr_reader
    :class:`OCRReader` — PaddleOCR text extraction from game UI.

Example
-------
>>> from vision import ScreenCapture, TemplateMatcher, OCRReader
>>>
>>> cap = ScreenCapture(target_fps=30)
>>> cap.start()
>>> frame = cap.get_latest_frame()
>>>
>>> matcher = TemplateMatcher("assets/templates")
>>> matcher.load_default_templates()
>>> results = matcher.find("health_bar", frame, threshold=0.8)
>>>
>>> ocr = OCRReader(use_gpu=True)
>>> health = ocr.read_health(frame)
>>> print(health)  # (current, max) or None
"""

from __future__ import annotations

from vision.auto_calibrate import AutoCalibrator, UICalibration
from vision.capture import ScreenCapture
from vision.matcher import MatchResult, TemplateMatcher
from vision.ocr_reader import OCRReader

__all__ = [
    "AutoCalibrator",
    "MatchResult",
    "OCRReader",
    "ScreenCapture",
    "TemplateMatcher",
    "UICalibration",
]
