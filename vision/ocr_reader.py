"""
OCR reading module for the Dragon Universe AI Automation System.

Provides text extraction from game UI regions using PaddleOCR_.  Images are
pre-processed (grayscale, adaptive thresholding) before recognition to improve
accuracy on low-contrast game text.

The PaddleOCR model is loaded **lazily** on first use so that importing this
module is fast and does not require GPU resources until OCR is actually needed.

.. _PaddleOCR: https://github.com/PaddlePaddle/PaddleOCR
"""

from __future__ import annotations

import logging
import re
from typing import Any, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)


class OCRReader:
    """Text reader for game UI elements using PaddleOCR.

    Parameters
    ----------
    use_gpu:
        Whether to request GPU acceleration from PaddleOCR.  Falls back to
        CPU automatically when CUDA is unavailable.
    lang:
        Recognition language (default ``en`` for English game text).
    """

    # Regex patterns for parsing numeric values from game UI
    _HEALTH_RE = re.compile(
        r"[Hh]ealth[:\s]*(?P<current>[\d,]+)\s*/\s*(?P<max>[\d,]+)",
    )
    _ENERGY_RE = re.compile(
        r"(?:[Ee]nergy|[Kk]i|[Cc]hakra)[:\s]*(?P<current>[\d,]+)\s*/\s*(?P<max>[\d,]+)",
    )

    # Default screen regions (relative / approximate — override per resolution)
    _DEFAULT_HEALTH_REGION: Tuple[int, int, int, int] = (20, 20, 250, 40)
    _DEFAULT_ENERGY_REGION: Tuple[int, int, int, int] = (20, 65, 250, 40)
    _DEFAULT_CHAT_REGION: Tuple[int, int, int, int] = (20, 600, 500, 160)
    _DEFAULT_NEARBY_REGION: Tuple[int, int, int, int] = (1100, 50, 200, 500)

    def __init__(
        self,
        use_gpu: bool = True,
        lang: str = "en",
    ) -> None:
        self._use_gpu = use_gpu
        self._lang = lang
        self._ocr: Optional[Any] = None  # PaddleOCR instance (lazy)

    # ------------------------------------------------------------------
    # Lazy initialisation
    # ------------------------------------------------------------------

    def _ensure_ocr(self) -> bool:
        """Initialise the PaddleOCR engine on first use.

        Returns ``True`` if the engine is ready, ``False`` on failure.
        """
        if self._ocr is not None:
            return True

        try:
            from paddleocr import PaddleOCR
        except ImportError:
            logger.error(
                "paddleocr is not installed.  "
                "Install it with:  pip install paddleocr>=2.7.0"
            )
            return False

        logger.info(
            "Initialising PaddleOCR (use_gpu=%s, lang=%s) …", self._use_gpu, self._lang
        )
        try:
            self._ocr = PaddleOCR(
                use_angle_cls=True,
                lang=self._lang,
                use_gpu=self._use_gpu,
                show_log=False,
                # Lower-level Paddle settings for speed / accuracy balance
                # (recognition batch size)
                rec_batch_num=6,
            )
            logger.info("PaddleOCR initialised successfully")
            return True
        except Exception as exc:
            logger.warning("PaddleOCR init with GPU failed (%s) — retrying on CPU", exc)
            try:
                self._ocr = PaddleOCR(
                    use_angle_cls=True,
                    lang=self._lang,
                    use_gpu=False,
                    show_log=False,
                    rec_batch_num=6,
                )
                logger.info("PaddleOCR initialised on CPU")
                return True
            except Exception as exc2:
                logger.error("PaddleOCR initialisation failed: %s", exc2)
                self._ocr = None
                return False

    # ------------------------------------------------------------------
    # Core OCR
    # ------------------------------------------------------------------

    def read_region(
        self,
        frame: np.ndarray,
        x: int,
        y: int,
        w: int,
        h: int,
    ) -> str:
        """Run OCR on a specific rectangular region of *frame*.

        The region is pre-processed (grayscale, adaptive threshold) before
        being passed to PaddleOCR.

        Parameters
        ----------
        frame:
            Full-frame BGR image.
        x, y:
            Top-left corner of the region.
        w, h:
            Width and height of the region.

        Returns
        -------
        str
            Concatenated recognised text (lines joined with newlines).  Empty
            string if OCR fails or no text is found.
        """
        if frame is None or frame.size == 0:
            return ""

        if not self._ensure_ocr():
            return ""

        # Crop and preprocess
        h_full, w_full = frame.shape[:2]
        x1 = max(0, min(x, w_full))
        y1 = max(0, min(y, h_full))
        x2 = max(0, min(x + w, w_full))
        y2 = max(0, min(y + h, h_full))

        if x2 <= x1 or y2 <= y1:
            logger.debug("Invalid crop region (%d,%d,%d,%d)", x, y, w, h)
            return ""

        cropped = frame[y1:y2, x1:x2]
        processed = self._preprocess(cropped)

        try:
            # PaddleOCR.ocr returns list of line results per image
            results = self._ocr.ocr(processed, cls=True)
        except Exception as exc:
            logger.debug("OCR call failed: %s", exc)
            return ""

        return self._extract_text(results)

    def read_health(
        self,
        frame: np.ndarray,
        region: Optional[Tuple[int, int, int, int]] = None,
    ) -> Optional[Tuple[int, int]]:
        """Read the player's current and maximum health.

        Parameters
        ----------
        frame:
            Full-frame BGR image.
        region:
            Override the default health bar region ``(x, y, w, h)``.

        Returns
        -------
        tuple[int, int] or None
            ``(current_health, max_health)`` if a pattern like
            ``"Health: 850/1000"`` is found, otherwise ``None``.
        """
        x, y, w, h = region or self._DEFAULT_HEALTH_REGION
        text = self.read_region(frame, x, y, w, h)
        return self._parse_numeric_pair(text, self._HEALTH_RE, "health")

    def read_energy(
        self,
        frame: np.ndarray,
        region: Optional[Tuple[int, int, int, int]] = None,
    ) -> Optional[Tuple[int, int]]:
        """Read the player's current and maximum energy / ki / chakra.

        Parameters
        ----------
        region:
            Override the default energy bar region ``(x, y, w, h)``.

        Returns
        -------
        tuple[int, int] or None
            ``(current_energy, max_energy)`` if a value pattern is found.
        """
        x, y, w, h = region or self._DEFAULT_ENERGY_REGION
        text = self.read_region(frame, x, y, w, h)
        return self._parse_numeric_pair(text, self._ENERGY_RE, "energy")

    def read_chat(
        self,
        frame: np.ndarray,
        region: Optional[Tuple[int, int, int, int]] = None,
    ) -> List[str]:
        """Read recent chat messages from the chat box.

        Parameters
        ----------
            Override the default chat region ``(x, y, w, h)``.

        Returns
        -------
        list[str]
            Individual chat lines, most recent first.  Empty if OCR fails.
        """
        x, y, w, h = region or self._DEFAULT_CHAT_REGION
        text = self.read_region(frame, x, y, w, h)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return lines

    def read_nearby_names(
        self,
        frame: np.ndarray,
        region: Optional[Tuple[int, int, int, int]] = None,
    ) -> List[str]:
        """Read names of nearby players / NPCs from the on-screen list.

        Parameters
        ----------
        region:
            Override the default nearby-list region ``(x, y, w, h)``.

        Returns
        -------
        list[str]
            Detected entity names.  Empty if OCR fails.
        """
        x, y, w, h = region or self._DEFAULT_NEARBY_REGION
        text = self.read_region(frame, x, y, w, h)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        # Filter out non-name artefacts (very short strings, pure numbers, etc.)
        names = [ln for ln in lines if len(ln) > 1 and not ln.replace(" ", "").isdigit()]
        return names

    # ------------------------------------------------------------------
    # Pre-processing
    # ------------------------------------------------------------------

    @staticmethod
    def _preprocess(image: np.ndarray) -> np.ndarray:
        """Pre-process an image region for OCR.

        Steps:
        1. Convert to grayscale if colour.
        2. Apply Gaussian blur to reduce noise.
        3. Apply adaptive thresholding for binarisation.
        4. Mild dilation to thicken thin text strokes.

        Parameters
        ----------
        image:
            Input image (BGR or grayscale).

        Returns
        -------
        np.ndarray
            Pre-processed grayscale image ready for OCR.
        """
        try:
            if len(image.shape) == 3:
                gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            else:
                gray = image.copy()

            # Resize very small regions upward to improve OCR accuracy
            h, w = gray.shape[:2]
            min_dim = 32
            if h < min_dim or w < min_dim:
                scale = max(min_dim / h, min_dim / w)
                gray = cv2.resize(
                    gray,
                    None,
                    fx=scale,
                    fy=scale,
                    interpolation=cv2.INTER_CUBIC,
                )

            # Gaussian blur to reduce noise
            blurred = cv2.GaussianBlur(gray, (3, 3), 0)

            # Adaptive threshold — produces a clean binary image
            binary = cv2.adaptiveThreshold(
                blurred,
                255,
                cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY,
                11,
                2,
            )

            # Mild dilation to make thin strokes more visible
            kernel = np.ones((2, 2), np.uint8)
            processed = cv2.dilate(binary, kernel, iterations=1)

            return processed
        except Exception as exc:
            logger.debug("Preprocessing failed: %s — returning original", exc)
            return image

    # ------------------------------------------------------------------
    # Result parsing helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_text(ocr_results: Any) -> str:
        """Extract plain text from the PaddleOCR result structure.

        PaddleOCR returns ``[[[bbox], (text, confidence)], ...]`` per image.
        This flattens it into a single newline-separated string.
        """
        if ocr_results is None:
            return ""

        # paddleocr may return [None] or None for empty images
        if isinstance(ocr_results, list) and len(ocr_results) == 1:
            if ocr_results[0] is None:
                return ""
            page_results = ocr_results[0]
        elif isinstance(ocr_results, list):
            page_results = ocr_results
        else:
            return ""

        lines: List[str] = []
        if isinstance(page_results, list):
            for line_data in page_results:
                if line_data is None:
                    continue
                try:
                    # line_data = [[bbox_pts], (text, confidence)]
                    if isinstance(line_data, (list, tuple)) and len(line_data) >= 2:
                        text_info = line_data[1]
                        if isinstance(text_info, (list, tuple)) and len(text_info) >= 1:
                            text = str(text_info[0])
                            if text:
                                lines.append(text)
                except Exception:
                    continue
        return "\n".join(lines)

    @staticmethod
    def _parse_numeric_pair(
        text: str,
        pattern: re.Pattern,
        label: str,
    ) -> Optional[Tuple[int, int]]:
        """Search *text* for *pattern* and return ``(current, max)`` integers.

        Returns ``None`` when no match is found or parsing fails.
        """
        if not text:
            return None
        match = pattern.search(text)
        if match is None:
            logger.debug("No %s pattern found in: %r", label, text)
            return None
        try:
            current_str = match.group("current").replace(",", "")
            max_str = match.group("max").replace(",", "")
            return (int(current_str), int(max_str))
        except (ValueError, IndexError, AttributeError) as exc:
            logger.debug("Failed to parse %s values from %r: %s", label, text, exc)
            return None

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    def is_ready(self) -> bool:
        """Return ``True`` if the underlying OCR engine has been initialised."""
        return self._ocr is not None
