"""
Auto-Calibration module for Dragon Universe UI detection.

Detects DU UI elements automatically using computer vision heuristics —
NO template images required. Uses colour-based detection, contour analysis,
text density analysis, edge detection, and domain knowledge about DU's
consistent UI layout.

Example::

    calibrator = AutoCalibrator()
    calibration = calibrator.calibrate(frame)
    print(f"Health bar at: {calibration.health_bar_rect}")
    print(f"Chat box at: {calibration.chat_box_rect}")
"""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# UICalibration dataclass
# ---------------------------------------------------------------------------


@dataclass
class UICalibration:
    """Detected positions and metadata for all DU UI elements.

    Attributes:
        health_bar_rect: (x, y, w, h) of the health bar, or None.
        energy_bar_rect: (x, y, w, h) of the energy/ki bar, or None.
        chat_box_rect: (x, y, w, h) of the chat box region, or None.
        minimap_rect: (x, y, w, h) of the minimap, or None.
        player_position: (x, y) of player sprite on minimap, or None.
        menu_button_rect: (x, y, w, h) of the menu button, or None.
        enemy_indicators: List of (x, y, w, h) enemy indicator rects.
        score_display_rect: (x, y, w, h) of score/BP display, or None.
        screen_size: (width, height) of the captured frame.
        confidence: Dict mapping element name to detection confidence 0.0-1.0.
        timestamp: Unix time when calibration was performed.
    """

    health_bar_rect: Optional[Tuple[int, int, int, int]] = None
    energy_bar_rect: Optional[Tuple[int, int, int, int]] = None
    chat_box_rect: Optional[Tuple[int, int, int, int]] = None
    minimap_rect: Optional[Tuple[int, int, int, int]] = None
    player_position: Optional[Tuple[int, int]] = None
    menu_button_rect: Optional[Tuple[int, int, int, int]] = None
    enemy_indicators: List[Tuple[int, int, int, int]] = field(default_factory=list)
    score_display_rect: Optional[Tuple[int, int, int, int]] = None
    screen_size: Tuple[int, int] = (0, 0)
    confidence: Dict[str, float] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a dictionary for JSON logging."""
        return {
            "health_bar_rect": self.health_bar_rect,
            "energy_bar_rect": self.energy_bar_rect,
            "chat_box_rect": self.chat_box_rect,
            "minimap_rect": self.minimap_rect,
            "player_position": self.player_position,
            "menu_button_rect": self.menu_button_rect,
            "enemy_indicators": self.enemy_indicators,
            "score_display_rect": self.score_display_rect,
            "screen_size": self.screen_size,
            "confidence": self.confidence,
            "timestamp": self.timestamp,
        }

    @property
    def is_fully_calibrated(self) -> bool:
        """Return True if all critical UI elements were detected."""
        critical = [
            self.health_bar_rect,
            self.energy_bar_rect,
        ]
        return all(c is not None for c in critical)

    @property
    def overall_confidence(self) -> float:
        """Average confidence across all detected elements."""
        if not self.confidence:
            return 0.0
        return sum(self.confidence.values()) / len(self.confidence)


# ---------------------------------------------------------------------------
# AutoCalibrator
# ---------------------------------------------------------------------------


class AutoCalibrator:
    """Auto-detect DU UI elements using heuristics and domain knowledge.

    This class analyses a screenshot and locates all relevant UI elements
    without requiring any template images. It uses a combination of:

    - **Colour-based detection**: Health bars are red, energy bars are blue/cyan,
      Ki bars are yellow/gold.
    - **Contour analysis**: Detects rectangular bar shapes and UI panel boundaries.
    - **Text density analysis**: Chat boxes contain lots of small text in the
      bottom-left area.
    - **Edge detection**: Finds UI panel boundaries and separators.
    - **Domain knowledge**: DU's UI layout is consistent — bars top-left,
      chat bottom-left, minimap top-right, score top-center.

    The calibrator maintains a temporal filter so results are stable across
    multiple frames.

    Example::

        calibrator = AutoCalibrator(stability_frames=5)
        calibration = calibrator.calibrate(frame)
        if calibration.is_fully_calibrated:
            print("All critical UI elements detected!")
    """

    # Colour ranges in HSV for DU UI elements (tuned for DU's palette)
    # Format: (lower_bound, upper_bound) in HSV
    COLOR_RANGES: Dict[str, Tuple[Tuple[int, int, int], Tuple[int, int, int]]] = {
        "health_red": ((0, 100, 100), (10, 255, 255)),
        "health_red_alt": ((170, 100, 100), (180, 255, 255)),  # Wrap-around hue
        "energy_blue": ((90, 80, 80), (130, 255, 255)),
        "energy_cyan": ((80, 60, 150), (100, 255, 255)),
        "ki_yellow": ((20, 100, 100), (35, 255, 255)),
        "ki_gold": ((15, 120, 120), (30, 255, 255)),
        "text_white": ((0, 0, 180), (180, 30, 255)),
        "ui_grey": ((0, 0, 40), (180, 30, 120)),
    }

    # Minimum and maximum bar dimensions (in pixels, for 1920x1080)
    MIN_BAR_WIDTH: int = 60
    MAX_BAR_WIDTH: int = 500
    MIN_BAR_HEIGHT: int = 6
    MAX_BAR_HEIGHT: int = 40

    def __init__(self, stability_frames: int = 5) -> None:
        """Initialise the auto-calibrator.

        Args:
            stability_frames: Number of consecutive frames to require for
                a detection to be considered stable. Higher = more robust
                but slower to adapt to UI changes.
        """
        self._stability_frames = max(1, stability_frames)

        # Temporal filter: element name -> deque of recent rects
        self._history: Dict[str, Deque[Optional[Tuple[int, ...]]]] = {}

        # Cached calibration result (stable across frames)
        self._cached_calibration: Optional[UICalibration] = None
        self._cache_timestamp: float = 0.0
        self._cache_ttl: float = 0.5  # Recalibrate every 0.5 seconds

        logger.info(
            "AutoCalibrator initialised (stability_frames=%d)", stability_frames
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def calibrate(self, frame: np.ndarray) -> UICalibration:
        """Analyse a screenshot and locate all UI elements.

        This is the main entry point. It runs all detection heuristics and
        returns a :class:`UICalibration` with detected positions. Results are
        temporally filtered for stability.

        Args:
            frame: BGR screenshot from the game (numpy array).

        Returns:
            UICalibration with all detected element positions and confidences.
        """
        if frame is None or frame.size == 0:
            logger.warning("Empty frame passed to calibrate()")
            return UICalibration()

        h, w = frame.shape[:2]

        # Return cached result if fresh enough
        now = time.time()
        if (
            self._cached_calibration is not None
            and (now - self._cache_timestamp) < self._cache_ttl
        ):
            # Update screen size in case frame changed
            cal = self._cached_calibration
            cal.screen_size = (w, h)
            return cal

        # Run all detection heuristics
        calibration = UICalibration(screen_size=(w, h))

        # 1. Health bar (red, horizontal, top-left)
        health_rect, health_conf = self._find_health_bar(frame)
        calibration.health_bar_rect = self._temporal_filter("health", health_rect)
        calibration.confidence["health_bar"] = health_conf

        # 2. Energy bar (blue/cyan, near health bar)
        energy_rect, energy_conf = self._find_energy_bar(frame, calibration.health_bar_rect)
        calibration.energy_bar_rect = self._temporal_filter("energy", energy_rect)
        calibration.confidence["energy_bar"] = energy_conf

        # 3. Ki bar (yellow/gold, near energy bar)
        ki_rect, ki_conf = self._find_ki_bar(frame, calibration.energy_bar_rect)
        if ki_rect is not None:
            calibration.confidence["ki_bar"] = ki_conf
            # If Ki bar is separate, store it; some DU versions merge it with energy

        # 4. Chat box (text-heavy, bottom-left)
        chat_rect, chat_conf = self._find_chat_box(frame)
        calibration.chat_box_rect = self._temporal_filter("chat", chat_rect)
        calibration.confidence["chat_box"] = chat_conf

        # 5. Minimap (small square, top-right corner)
        minimap_rect, minimap_conf = self._find_minimap(frame)
        calibration.minimap_rect = self._temporal_filter("minimap", minimap_rect)
        calibration.confidence["minimap"] = minimap_conf

        # 6. Menu button (small rect, typically top or corner)
        menu_rect, menu_conf = self._find_menu_button(frame)
        calibration.menu_button_rect = self._temporal_filter("menu", menu_rect)
        calibration.confidence["menu_button"] = menu_conf

        # 7. Enemy indicators (red triangles/arrow markers)
        enemies, enemy_conf = self._find_enemy_indicators(frame)
        calibration.enemy_indicators = enemies
        calibration.confidence["enemy_indicators"] = enemy_conf

        # 8. Score/BP display (text region, top-center)
        score_rect, score_conf = self._find_score_display(frame)
        calibration.score_display_rect = self._temporal_filter("score", score_rect)
        calibration.confidence["score_display"] = score_conf

        # 9. Player position on minimap
        if calibration.minimap_rect is not None:
            player_pos = self.find_player_position(frame, calibration.minimap_rect)
            calibration.player_position = player_pos
            calibration.confidence["player_position"] = (
                0.8 if player_pos is not None else 0.0
            )

        # Update cache
        self._cached_calibration = calibration
        self._cache_timestamp = now

        logger.debug(
            "Auto-calibration complete: health=%s energy=%s chat=%s minimap=%s "
            "confidence=%.2f",
            calibration.health_bar_rect,
            calibration.energy_bar_rect,
            calibration.chat_box_rect,
            calibration.minimap_rect,
            calibration.overall_confidence,
        )

        return calibration

    def reset(self) -> None:
        """Clear all cached calibration data and temporal filters."""
        self._history.clear()
        self._cached_calibration = None
        self._cache_timestamp = 0.0
        logger.info("AutoCalibrator reset")

    # ------------------------------------------------------------------
    # Detection heuristics
    # ------------------------------------------------------------------

    def _find_health_bar(
        self, frame: np.ndarray
    ) -> Tuple[Optional[Tuple[int, int, int, int]], float]:
        """Detect the health bar using red colour masking + contour detection.

        Health bars in DU are bright red horizontal bars in the top-left area.
        Strategy:
            1. Mask for red hues in the top-left quadrant.
            2. Find horizontal contours with bar-like aspect ratio.
            3. Select the largest/most confident match.

        Args:
            frame: BGR screenshot.

        Returns:
            (rect, confidence) tuple. rect is (x, y, w, h) or None.
        """
        h, w = frame.shape[:2]
        # Health bar is in the top-left region
        roi = frame[0 : h // 4, 0 : w // 3]
        if roi.size == 0:
            return None, 0.0

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)

        # Red has two hue ranges in HSV
        lower1, upper1 = self.COLOR_RANGES["health_red"]
        lower2, upper2 = self.COLOR_RANGES["health_red_alt"]

        mask1 = cv2.inRange(hsv, np.array(lower1), np.array(upper1))
        mask2 = cv2.inRange(hsv, np.array(lower2), np.array(upper2))
        red_mask = cv2.bitwise_or(mask1, mask2)

        # Morphological cleanup: close gaps, remove noise
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 3))
        red_mask = cv2.morphologyEx(red_mask, cv2.MORPH_CLOSE, kernel)
        red_mask = cv2.morphologyEx(red_mask, cv2.MORPH_OPEN, kernel)

        contours, _ = cv2.findContours(
            red_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        best_rect: Optional[Tuple[int, int, int, int]] = None
        best_score = 0.0

        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            area = bw * bh

            # Filter by bar-like dimensions
            if not (
                self.MIN_BAR_WIDTH <= bw <= self.MAX_BAR_WIDTH
                and self.MIN_BAR_HEIGHT <= bh <= self.MAX_BAR_HEIGHT
            ):
                continue

            # Bar should be wider than tall
            if bw < bh * 2:
                continue

            # Score: area * fill density
            fill_density = area / (bw * bh) if bw * bh > 0 else 0
            score = area * fill_density

            if score > best_score:
                best_score = score
                best_rect = (x, y, bw, bh)

        if best_rect is None:
            return None, 0.0

        # Adjust coordinates back to full-frame
        x, y, bw, bh = best_rect
        confidence = min(1.0, best_score / 5000.0)
        return (x, y, bw, bh), confidence

    def _find_energy_bar(
        self,
        frame: np.ndarray,
        health_bar_rect: Optional[Tuple[int, int, int, int]],
    ) -> Tuple[Optional[Tuple[int, int, int, int]], float]:
        """Detect the energy/ki bar using blue/cyan colour masking.

        Energy bars are typically directly below the health bar.

        Args:
            frame: BGR screenshot.
            health_bar_rect: Already-detected health bar rect, or None.

        Returns:
            (rect, confidence) tuple.
        """
        h, w = frame.shape[:2]

        # Search region: near health bar, or top-left if health unknown
        if health_bar_rect is not None:
            hx, hy, hw, hh = health_bar_rect
            search_y1 = hy + hh - 5
            search_y2 = min(h, hy + hh + 60)
            search_x1 = max(0, hx - 20)
            search_x2 = min(w, hx + hw + 20)
        else:
            search_y1, search_y2 = 0, h // 4
            search_x1, search_x2 = 0, w // 3

        roi = frame[search_y1:search_y2, search_x1:search_x2]
        if roi.size == 0:
            return None, 0.0

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)

        # Try blue and cyan ranges
        lower_b, upper_b = self.COLOR_RANGES["energy_blue"]
        lower_c, upper_c = self.COLOR_RANGES["energy_cyan"]

        mask_blue = cv2.inRange(hsv, np.array(lower_b), np.array(upper_b))
        mask_cyan = cv2.inRange(hsv, np.array(lower_c), np.array(upper_c))
        energy_mask = cv2.bitwise_or(mask_blue, mask_cyan)

        # Also detect white energy bars (some DU versions)
        lower_w, upper_w = self.COLOR_RANGES["text_white"]
        mask_white = cv2.inRange(hsv, np.array(lower_w), np.array(upper_w))
        energy_mask = cv2.bitwise_or(energy_mask, mask_white)

        # Morphological cleanup
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 3))
        energy_mask = cv2.morphologyEx(energy_mask, cv2.MORPH_CLOSE, kernel)

        contours, _ = cv2.findContours(
            energy_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        best_rect = None
        best_score = 0.0

        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            area = bw * bh

            if not (
                self.MIN_BAR_WIDTH <= bw <= self.MAX_BAR_WIDTH
                and self.MIN_BAR_HEIGHT <= bh <= self.MAX_BAR_HEIGHT
                and bw >= bh * 2
            ):
                continue

            score = area
            if score > best_score:
                best_score = score
                # Adjust back to full-frame coordinates
                best_rect = (search_x1 + x, search_y1 + y, bw, bh)

        if best_rect is None:
            return None, 0.0

        confidence = min(1.0, best_score / 3000.0)
        return best_rect, confidence

    def _find_ki_bar(
        self,
        frame: np.ndarray,
        energy_bar_rect: Optional[Tuple[int, int, int, int]],
    ) -> Tuple[Optional[Tuple[int, int, int, int]], float]:
        """Detect the Ki bar (yellow/gold) if it's a separate element.

        Some DU versions show Ki as a separate yellow bar below energy.

        Args:
            frame: BGR screenshot.
            energy_bar_rect: Already-detected energy bar rect, or None.

        Returns:
            (rect, confidence) tuple.
        """
        h, w = frame.shape[:2]

        if energy_bar_rect is not None:
            ex, ey, ew, eh = energy_bar_rect
            search_y1 = ey + eh - 5
            search_y2 = min(h, ey + eh + 50)
            search_x1 = max(0, ex - 10)
            search_x2 = min(w, ex + ew + 10)
        else:
            search_y1, search_y2 = 0, h // 4
            search_x1, search_x2 = 0, w // 3

        roi = frame[search_y1:search_y2, search_x1:search_x2]
        if roi.size == 0:
            return None, 0.0

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        lower_y, upper_y = self.COLOR_RANGES["ki_yellow"]
        lower_g, upper_g = self.COLOR_RANGES["ki_gold"]

        mask_yellow = cv2.inRange(hsv, np.array(lower_y), np.array(upper_y))
        mask_gold = cv2.inRange(hsv, np.array(lower_g), np.array(upper_g))
        ki_mask = cv2.bitwise_or(mask_yellow, mask_gold)

        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 3))
        ki_mask = cv2.morphologyEx(ki_mask, cv2.MORPH_CLOSE, kernel)

        contours, _ = cv2.findContours(
            ki_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        best_rect = None
        best_score = 0.0

        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            area = bw * bh
            if not (
                self.MIN_BAR_WIDTH <= bw <= self.MAX_BAR_WIDTH
                and self.MIN_BAR_HEIGHT <= bh <= self.MAX_BAR_HEIGHT
                and bw >= bh * 2
            ):
                continue
            if area > best_score:
                best_score = area
                best_rect = (search_x1 + x, search_y1 + y, bw, bh)

        if best_rect is None:
            return None, 0.0

        return best_rect, min(1.0, best_score / 2000.0)

    def _find_chat_box(
        self, frame: np.ndarray
    ) -> Tuple[Optional[Tuple[int, int, int, int]], float]:
        """Detect the chat box using text density analysis.

        The chat box is in the bottom-left and contains lots of small white
        text lines. Strategy:
            1. Look at bottom-left quadrant.
            2. Detect text-like white pixels.
            3. Find regions with high horizontal text line density.
            4. Use edge detection to find the panel boundary.

        Args:
            frame: BGR screenshot.

        Returns:
            (rect, confidence) tuple.
        """
        h, w = frame.shape[:2]

        # Chat is in bottom-left
        roi = frame[h * 2 // 3 :, : w // 2]
        if roi.size == 0:
            return None, 0.0

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        lower_w, upper_w = self.COLOR_RANGES["text_white"]
        text_mask = cv2.inRange(hsv, np.array(lower_w), np.array(upper_w))

        # Also detect light grey text
        lower_g, upper_g = self.COLOR_RANGES["ui_grey"]
        grey_mask = cv2.inRange(hsv, np.array(lower_g), np.array(upper_g))
        text_mask = cv2.bitwise_or(text_mask, grey_mask)

        # Morphological: dilate horizontally to connect text on same line
        kernel_h = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 1))
        text_lines = cv2.dilate(text_mask, kernel_h, iterations=2)

        # Count horizontal text pixels per row
        row_sums = np.sum(text_lines > 0, axis=1)

        # Find consecutive regions with high text density
        text_threshold = w // 8  # At least 1/8 of width has text
        text_rows = np.where(row_sums > text_threshold)[0]

        if len(text_rows) < 5:
            return None, 0.0

        # Find the largest contiguous chunk of text rows
        chunks: List[Tuple[int, int]] = []
        start = text_rows[0]
        prev = text_rows[0]
        for row in text_rows[1:]:
            if row > prev + 5:  # Gap > 5 pixels
                chunks.append((start, prev))
                start = row
            prev = row
        chunks.append((start, prev))

        # Pick the largest chunk
        best_chunk = max(chunks, key=lambda c: c[1] - c[0], default=(0, 0))
        chunk_height = best_chunk[1] - best_chunk[0]

        if chunk_height < 20:
            return None, 0.0

        # Find horizontal extent of text in this chunk
        y1, y2 = best_chunk
        chunk_mask = text_lines[y1:y2, :]
        col_sums = np.sum(chunk_mask > 0, axis=0)
        text_cols = np.where(col_sums > 0)[0]

        if len(text_cols) < 10:
            return None, 0.0

        x1, x2 = text_cols[0], text_cols[-1]

        # Adjust to full-frame coordinates
        rect = (int(x1), int(h * 2 // 3 + y1), int(x2 - x1 + 1), int(chunk_height + 1))

        # Confidence based on text density
        density = chunk_height / max(h // 3, 1)
        confidence = min(1.0, density * 3 + 0.3)

        return rect, confidence

    def _find_minimap(
        self, frame: np.ndarray
    ) -> Tuple[Optional[Tuple[int, int, int, int]], float]:
        """Detect the minimap — a small square/rectangular region in the top-right.

        Strategy:
            1. Look in the top-right corner.
            2. Find square-ish regions with distinct border/background.
            3. The minimap typically has a dark background with bright dots
               representing players/NPCs.

        Args:
            frame: BGR screenshot.

        Returns:
            (rect, confidence) tuple.
        """
        h, w = frame.shape[:2]

        # Minimap is in top-right
        roi = frame[0 : h // 3, w * 2 // 3 :]
        if roi.size == 0:
            return None, 0.0

        roi_h, roi_w = roi.shape[:2]

        # Edge detection to find the minimap border
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 50, 150)

        # Dilate to connect border edges
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        edges = cv2.dilate(edges, kernel, iterations=1)

        contours, _ = cv2.findContours(
            edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        best_rect = None
        best_score = 0.0

        for cnt in contours:
            x, y, cw, ch = cv2.boundingRect(cnt)

            # Minimap is roughly square, 80-200px per side
            if not (60 <= cw <= 250 and 60 <= ch <= 250):
                continue

            # Should be roughly square (aspect ratio 0.6 - 1.4)
            aspect = cw / ch if ch > 0 else 0
            if not (0.6 <= aspect <= 1.4):
                continue

            # Score: prefer centred-in-region, larger area, square-ish
            area = cw * ch
            squareness = 1.0 - abs(1.0 - aspect)
            centre_dist = 1.0 - (
                abs(x + cw / 2 - roi_w / 2) / roi_w
                + abs(y + ch / 2 - roi_h / 2) / roi_h
            ) / 2.0

            score = area * squareness * centre_dist

            if score > best_score:
                best_score = score
                best_rect = (w * 2 // 3 + x, y, cw, ch)

        if best_rect is None:
            return None, 0.0

        confidence = min(1.0, best_score / 20000.0)
        return best_rect, confidence

    def _find_menu_button(
        self, frame: np.ndarray
    ) -> Tuple[Optional[Tuple[int, int, int, int]], float]:
        """Detect the menu/settings button.

        Typically a small rectangular button near the top edge or corner.

        Args:
            frame: BGR screenshot.

        Returns:
            (rect, confidence) tuple.
        """
        h, w = frame.shape[:2]

        # Search top edge
        roi = frame[0 : h // 6, :]
        if roi.size == 0:
            return None, 0.0

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 80, 200)

        contours, _ = cv2.findContours(
            edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        best_rect = None
        best_score = 0.0

        for cnt in contours:
            x, y, cw, ch = cv2.boundingRect(cnt)
            # Menu button is small, roughly 20-60px square
            if not (15 <= cw <= 80 and 15 <= ch <= 60):
                continue
            aspect = max(cw, ch) / min(cw, ch) if min(cw, ch) > 0 else 1
            if aspect > 2.0:
                continue

            area = cw * ch
            if area > best_score:
                best_score = area
                best_rect = (x, y, cw, ch)

        if best_rect is None:
            return None, 0.0

        return best_rect, min(1.0, best_score / 2000.0)

    def _find_enemy_indicators(
        self, frame: np.ndarray
    ) -> Tuple[List[Tuple[int, int, int, int]], float]:
        """Detect enemy indicator markers (red arrows/triangles pointing to off-screen enemies).

        Args:
            frame: BGR screenshot.

        Returns:
            (list_of_rects, confidence) tuple.
        """
        h, w = frame.shape[:2]

        # Enemy indicators are red triangles, often near screen edges
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        lower1, upper1 = self.COLOR_RANGES["health_red"]
        lower2, upper2 = self.COLOR_RANGES["health_red_alt"]

        mask1 = cv2.inRange(hsv, np.array(lower1), np.array(upper1))
        mask2 = cv2.inRange(hsv, np.array(lower2), np.array(upper2))
        red_mask = cv2.bitwise_or(mask1, mask2)

        # Focus on edge regions
        edge_margin = min(w, h) // 10
        edge_mask = np.zeros_like(red_mask)
        edge_mask[:edge_margin, :] = 255  # Top
        edge_mask[-edge_margin:, :] = 255  # Bottom
        edge_mask[:, :edge_margin] = 255  # Left
        edge_mask[:, -edge_margin:] = 255  # Right

        red_mask = cv2.bitwise_and(red_mask, edge_mask)

        contours, _ = cv2.findContours(
            red_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        indicators: List[Tuple[int, int, int, int]] = []
        for cnt in contours:
            x, y, cw, ch = cv2.boundingRect(cnt)
            # Small triangle indicators
            if 8 <= cw <= 40 and 8 <= ch <= 40:
                indicators.append((x, y, cw, ch))

        confidence = min(1.0, len(indicators) * 0.3) if indicators else 0.0
        return indicators, confidence

    def _find_score_display(
        self, frame: np.ndarray
    ) -> Tuple[Optional[Tuple[int, int, int, int]], float]:
        """Detect the score/BP display region (top-center).

        Args:
            frame: BGR screenshot.

        Returns:
            (rect, confidence) tuple.
        """
        h, w = frame.shape[:2]

        # Top-center region
        roi = frame[0 : h // 8, w // 4 : w * 3 // 4]
        if roi.size == 0:
            return None, 0.0

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        lower_w, upper_w = self.COLOR_RANGES["text_white"]
        text_mask = cv2.inRange(hsv, np.array(lower_w), np.array(upper_w))

        # Look for concentrated text (BP numbers are large)
        row_sums = np.sum(text_mask > 0, axis=1)
        col_sums = np.sum(text_mask > 0, axis=0)

        text_rows = np.where(row_sums > w // 20)[0]
        text_cols = np.where(col_sums > 5)[0]

        if len(text_rows) < 3 or len(text_cols) < 10:
            return None, 0.0

        y1, y2 = text_rows[0], text_rows[-1]
        x1, x2 = text_cols[0], text_cols[-1]

        rect = (w // 4 + x1, y1, x2 - x1 + 1, y2 - y1 + 1)
        confidence = min(1.0, (y2 - y1) / 30.0)

        return rect, confidence

    def find_player_position(
        self,
        frame: np.ndarray,
        minimap_rect: Optional[Tuple[int, int, int, int]] = None,
    ) -> Optional[Tuple[int, int]]:
        """Track the player sprite position on the minimap.

        The player is typically represented as a bright dot (white/yellow) or
        arrow in the centre of the minimap.

        Args:
            frame: BGR screenshot.
            minimap_rect: Detected minimap rectangle, or None to auto-detect.

        Returns:
            (x, y) screen coordinates of the player dot on the minimap,
            or None if not found.
        """
        if minimap_rect is None:
            minimap_rect, _ = self._find_minimap(frame)
            if minimap_rect is None:
                return None

        mx, my, mw, mh = minimap_rect
        roi = frame[my : my + mh, mx : mx + mw]
        if roi.size == 0:
            return None

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)

        # Player dot is typically white or bright yellow
        lower_w, upper_w = self.COLOR_RANGES["text_white"]
        lower_y, upper_y = self.COLOR_RANGES["ki_yellow"]

        mask_white = cv2.inRange(hsv, np.array(lower_w), np.array(upper_w))
        mask_yellow = cv2.inRange(hsv, np.array(lower_y), np.array(upper_y))
        player_mask = cv2.bitwise_or(mask_white, mask_yellow)

        # Remove the minimap border (dilate inward)
        border = 5
        player_mask[:border, :] = 0
        player_mask[-border:, :] = 0
        player_mask[:, :border] = 0
        player_mask[:, -border:] = 0

        contours, _ = cv2.findContours(
            player_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        best_pos = None
        best_score = 0.0

        for cnt in contours:
            # Small dot, 2-8 pixels
            area = cv2.contourArea(cnt)
            if not (3 <= area <= 80):
                continue

            cx, cy = cv2.moments(cnt)
            if cx["m00"] > 0:
                px = int(cx["m10"] / cx["m00"]) + mx
                py = int(cx["m01"] / cx["m00"]) + my
                if area > best_score:
                    best_score = area
                    best_pos = (px, py)

        return best_pos

    # ------------------------------------------------------------------
    # Temporal filtering
    # ------------------------------------------------------------------

    def _temporal_filter(
        self,
        name: str,
        rect: Optional[Tuple[int, ...]],
    ) -> Optional[Tuple[int, int, int, int]]:
        """Apply temporal stability filter to a detection.

        A detection is only returned after it has been consistently detected
        for ``stability_frames`` consecutive frames.

        Args:
            name: Element name for tracking history.
            rect: Current frame's detected rect, or None.

        Returns:
            The stable rect if enough consecutive detections, else None.
        """
        if name not in self._history:
            self._history[name] = deque(maxlen=self._stability_frames)

        history = self._history[name]
        history.append(rect)

        # Require all recent frames to agree (within tolerance)
        if len(history) < self._stability_frames:
            return None

        # Count non-None detections
        valid = [r for r in history if r is not None]
        if len(valid) < self._stability_frames:
            return None

        # Check that all valid rects are similar (within 10px)
        first = valid[0]
        for other in valid[1:]:
            if any(abs(a - b) > 10 for a, b in zip(first, other)):
                return None

        # Return the median rect
        median = tuple(
            int(sorted(v)[len(v) // 2]) for v in zip(*valid)
        )
        return median  # type: ignore[return-value]

    def __repr__(self) -> str:
        return (
            f"AutoCalibrator(stability_frames={self._stability_frames}, "
            f"cached={self._cached_calibration is not None})"
        )
