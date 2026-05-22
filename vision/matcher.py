"""
Template matching module for the Dragon Universe AI Automation System.

Uses OpenCV template matching (``cv2.matchTemplate`` with normalised cross-correlation)
to locate UI elements, buttons, status bars and indicators inside game frames.

Multi-scale matching is supported via :meth:`TemplateMatcher.find_scaled` for robustness
against resolution differences and minor UI scaling.
"""

from __future__ import annotations

import logging
import os
from collections import namedtuple
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)

#: Result of a successful template match.
#:
#: Attributes
#: ----------
#: x, y : int
#:     Top-left corner of the match in the source frame.
#: w, h : int
#:     Width and height of the matched template.
#: confidence : float
#:     Normalised correlation score in ``[0.0, 1.0]``.
#: center : tuple[int, int]
#:     ``(cx, cy)`` pixel coordinates of the match centre.
MatchResult = namedtuple(
    "MatchResult", ["x", "y", "w", "h", "confidence", "center"]
)


class TemplateMatcher:
    """OpenCV-based template matcher for game UI elements.

    Templates are loaded lazily from a directory and kept in memory as grayscale
    images.  All matching methods operate on **grayscale** frames for speed.

    Parameters
    ----------
    templates_dir:
        Path to the directory containing template ``.png`` images.  The path is
        resolved relative to the project root when it is relative.
    """

    # Default built-in template names referenced by the SPEC
    DEFAULT_TEMPLATES: Tuple[str, ...] = (
        "health_bar.png",
        "energy_bar.png",
        "chat_box.png",
        "menu_button.png",
        "enemy_indicator.png",
        "npc_indicator.png",
        "training_icon.png",
    )

    def __init__(self, templates_dir: str = "assets/templates") -> None:
        self._templates_dir = templates_dir
        self._templates: Dict[str, np.ndarray] = {}
        self._template_regions: Dict[str, Optional[Tuple[int, int, int, int]]] = {}

        # Attempt to resolve a relative path against the project root
        if not os.path.isabs(self._templates_dir):
            # Walk upward looking for the project root (heuristic)
            current = os.path.dirname(os.path.abspath(__file__))
            for _ in range(5):
                candidate = os.path.join(current, self._templates_dir)
                if os.path.isdir(candidate):
                    self._templates_dir = candidate
                    break
                parent = os.path.dirname(current)
                if parent == current:
                    break
                current = parent

        logger.info("TemplateMatcher — templates_dir=%s", self._templates_dir)

    # ------------------------------------------------------------------
    # Template loading
    # ------------------------------------------------------------------

    def load_template(
        self,
        name: str,
        path: Optional[str] = None,
        region: Optional[Tuple[int, int, int, int]] = None,
    ) -> bool:
        """Load a template image into memory.

        Parameters
        ----------
        name:
            Logical name used to refer to the template in ``find`` calls.
        path:
            Filesystem path to the ``.png`` file.  If *None*, the file is
            looked up inside *templates_dir* as ``<name>.png`` (or *name* itself
            if it already ends with ``.png``).
        region:
            Optional search-region constraint ``(x, y, w, h)``.  When set,
            :meth:`find` will only search within this sub-rectangle.

        Returns
        -------
        bool
            ``True`` if the template was loaded successfully.
        """
        if path is None:
            basename = name if name.endswith(".png") else f"{name}.png"
            path = os.path.join(self._templates_dir, basename)

        if not os.path.isfile(path):
            logger.warning("Template file not found: %s", path)
            return False

        try:
            image = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
            if image is None:
                logger.warning("cv2.imread returned None for %s", path)
                return False
            self._templates[name] = image
            self._template_regions[name] = region
            logger.debug(
                "Loaded template '%s' — shape=%s region=%s",
                name,
                image.shape,
                region,
            )
            return True
        except Exception as exc:
            logger.error("Failed to load template '%s' from %s: %s", name, path, exc)
            return False

    def load_default_templates(self) -> int:
        """Load all :attr:`DEFAULT_TEMPLATES` from the templates directory.

        Returns
        -------
        int
            Number of templates successfully loaded.
        """
        count = 0
        for filename in self.DEFAULT_TEMPLATES:
            name = filename[:-4] if filename.endswith(".png") else filename
            if self.load_template(name):
                count += 1
        logger.info("Loaded %d / %d default templates", count, len(self.DEFAULT_TEMPLATES))
        return count

    def has_template(self, name: str) -> bool:
        """Return ``True`` if *name* is a loaded template."""
        return name in self._templates

    @property
    def loaded_templates(self) -> List[str]:
        """List names of all currently loaded templates."""
        return list(self._templates.keys())

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------

    def find(
        self,
        template_name: str,
        frame: np.ndarray,
        threshold: float = 0.8,
    ) -> List[MatchResult]:
        """Find **all** occurrences of *template_name* in *frame*.

        Non-maximum suppression (NMS) is applied so overlapping detections are
        merged into the strongest match.

        Parameters
        ----------
        template_name:
            Name of a previously-loaded template.
        frame:
            Source image (BGR or grayscale).  The template is searched at its
            native scale only.
        threshold:
            Minimum confidence required for a detection (``0.0`` … ``1.0``).

        Returns
        -------
        list[MatchResult]
            Detected matches sorted by descending confidence.  Empty when the
            template is not loaded or nothing exceeds *threshold*.
        """
        if template_name not in self._templates:
            logger.warning("Template '%s' not loaded", template_name)
            return []

        gray = self._to_grayscale(frame)
        if gray is None:
            return []

        # Apply region-of-interest cropping if configured
        gray, offset = self._apply_region(template_name, gray)

        template = self._templates[template_name]
        h, w = template.shape[:2]

        if gray.shape[0] < h or gray.shape[1] < w:
            logger.debug("Frame smaller than template — skipping")
            return []

        result = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
        loc = np.where(result >= threshold)

        raw_boxes: List[Tuple[int, int, int, int, float]] = []
        for pt in zip(*loc[::-1]):  # (x, y)
            score = float(result[pt[1], pt[0]])
            raw_boxes.append((pt[0], pt[1], pt[0] + w, pt[1] + h, score))

        # Non-maximum suppression
        kept = self._nms(raw_boxes, overlap_thresh=0.3)

        matches: List[MatchResult] = []
        for x1, y1, x2, y2, conf in kept:
            ox, oy = offset
            fx, fy = x1 + ox, y1 + oy
            fw, fh = x2 - x1, y2 - y1
            cx, cy = fx + fw // 2, fy + fh // 2
            matches.append(MatchResult(fx, fy, fw, fh, round(conf, 4), (cx, cy)))

        matches.sort(key=lambda m: m.confidence, reverse=True)
        return matches

    def find_single(
        self,
        template_name: str,
        frame: np.ndarray,
        threshold: float = 0.8,
    ) -> Optional[MatchResult]:
        """Find the **best single** occurrence of *template_name* in *frame*.

        This is a convenience wrapper over :meth:`find` that returns the
        highest-confidence match, or ``None`` if nothing exceeds *threshold*.
        """
        matches = self.find(template_name, frame, threshold)
        return matches[0] if matches else None

    def find_scaled(
        self,
        template_name: str,
        frame: np.ndarray,
        scales: Tuple[float, ...] = (0.8, 0.9, 1.0, 1.1, 1.2),
        threshold: float = 0.8,
    ) -> List[MatchResult]:
        """Multi-scale template matching.

        The template is resized to each scale in *scales* and searched
        independently.  The returned results already account for the original
        template size, so callers do not need to adjust coordinates.

        Parameters
        ----------
        scales:
            Relative scale factors to try.  ``1.0`` is the native template size.

        Returns
        -------
        list[MatchResult]
            All detections across all scales, after NMS, sorted by descending
            confidence.
        """
        if template_name not in self._templates:
            logger.warning("Template '%s' not loaded", template_name)
            return []

        gray = self._to_grayscale(frame)
        if gray is None:
            return []

        gray, offset = self._apply_region(template_name, gray)
        template = self._templates[template_name]
        orig_h, orig_w = template.shape[:2]

        all_raw: List[Tuple[int, int, int, int, float]] = []

        for scale in scales:
            if scale <= 0:
                continue
            new_w = max(1, int(orig_w * scale))
            new_h = max(1, int(orig_h * scale))

            # Resize template; skip if larger than the frame
            if new_w > gray.shape[1] or new_h > gray.shape[0]:
                continue

            try:
                resized = cv2.resize(template, (new_w, new_h), interpolation=cv2.INTER_AREA)
            except Exception as exc:
                logger.debug("Resize error at scale %.2f: %s", scale, exc)
                continue

            result = cv2.matchTemplate(gray, resized, cv2.TM_CCOEFF_NORMED)
            loc = np.where(result >= threshold)

            for pt in zip(*loc[::-1]):
                score = float(result[pt[1], pt[0]])
                all_raw.append((pt[0], pt[1], pt[0] + new_w, pt[1] + new_h, score))

        # Non-maximum suppression across all scales
        kept = self._nms(all_raw, overlap_thresh=0.3)

        matches: List[MatchResult] = []
        for x1, y1, x2, y2, conf in kept:
            ox, oy = offset
            fx, fy = x1 + ox, y1 + oy
            fw, fh = x2 - x1, y2 - y1
            cx, cy = fx + fw // 2, fy + fh // 2
            matches.append(MatchResult(fx, fy, fw, fh, round(conf, 4), (cx, cy)))

        matches.sort(key=lambda m: m.confidence, reverse=True)
        return matches

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _to_grayscale(frame: np.ndarray) -> Optional[np.ndarray]:
        """Convert *frame* to a grayscale ``uint8`` image.

        Returns ``None`` if the conversion fails or the input is invalid.
        """
        if frame is None or frame.size == 0:
            return None
        try:
            if len(frame.shape) == 2:
                return frame
            if len(frame.shape) == 3 and frame.shape[2] in (3, 4):
                return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        except Exception as exc:
            logger.debug("Grayscale conversion failed: %s", exc)
        return None

    def _apply_region(
        self,
        template_name: str,
        gray: np.ndarray,
    ) -> Tuple[np.ndarray, Tuple[int, int]]:
        """Crop *gray* to the template's configured region, if any.

        Returns ``(cropped_or_original, (offset_x, offset_y))``.
        """
        region = self._template_regions.get(template_name)
        if region is None:
            return gray, (0, 0)

        x, y, w, h = region
        h_full, w_full = gray.shape[:2]

        # Clamp to image bounds
        x1 = max(0, min(x, w_full))
        y1 = max(0, min(y, h_full))
        x2 = max(0, min(x + w, w_full))
        y2 = max(0, min(y + h, h_full))

        if x2 <= x1 or y2 <= y1:
            return gray, (0, 0)

        return gray[y1:y2, x1:x2], (x1, y1)

    @staticmethod
    def _nms(
        boxes: List[Tuple[int, int, int, int, float]],
        overlap_thresh: float = 0.3,
    ) -> List[Tuple[int, int, int, int, float]]:
        """Greedy non-maximum suppression for axis-aligned boxes.

        Parameters
        ----------
        boxes:
            Each element is ``(x1, y1, x2, y2, score)``.
        overlap_thresh:
            IoU threshold above which weaker boxes are suppressed.

        Returns
        -------
        list
            Filtered boxes in descending score order.
        """
        if not boxes:
            return []

        # Sort by score descending
        sorted_boxes = sorted(boxes, key=lambda b: b[4], reverse=True)
        kept: List[Tuple[int, int, int, int, float]] = []

        while sorted_boxes:
            current = sorted_boxes.pop(0)
            kept.append(current)
            cx1, cy1, cx2, cy2, _ = current
            ca = (cx2 - cx1) * (cy2 - cy1)

            survivors = []
            for other in sorted_boxes:
                ox1, oy1, ox2, oy2, _ = other
                ix1 = max(cx1, ox1)
                iy1 = max(cy1, oy1)
                ix2 = min(cx2, ox2)
                iy2 = min(cy2, oy2)

                iw = max(0, ix2 - ix1)
                ih = max(0, iy2 - iy1)
                inter = iw * ih
                oa = (ox2 - ox1) * (oy2 - oy1)
                union = ca + oa - inter
                iou = inter / union if union > 0 else 0.0

                if iou < overlap_thresh:
                    survivors.append(other)
            sorted_boxes = survivors

        return kept
