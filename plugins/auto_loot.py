"""
Plugin: Auto Loot — Automatic loot collection for Dragon Universe.

Automatically detects and collects dropped items after combat.
Tracks loot history and provides statistics on items collected.

Hooks:
    - on_combat_end: Scan for nearby loot drops after combat finishes.
    - on_tick: Periodically check for loot while idle.
"""

from __future__ import annotations

import logging
import random
import time
from typing import Any, Dict, List, Optional

from core.plugin_system import Plugin

logger = logging.getLogger(__name__)


class AutoLootPlugin(Plugin):
    """Automatically collect loot drops after combat.

    Scans for item indicators on screen after enemies are defeated
    and sends movement commands to collect them.

    Attributes:
        loot_range_px: Maximum pixel distance to consider loot "nearby".
        collection_delay_s: Random delay before moving to loot (human-like).
        enabled: Whether auto-loot is active.
    """

    def __init__(self) -> None:
        self._enabled = True
        self.loot_range_px: int = 200
        self.collection_delay_s: float = 0.5
        self._loot_history: List[Dict[str, Any]] = []
        self._last_combat_end: float = 0.0
        self._loot_count: int = 0
        self._items_collected: Dict[str, int] = {}

    @property
    def name(self) -> str:
        return "auto_loot"

    @property
    def description(self) -> str:
        return "Automatically collect loot drops after combat"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def author(self) -> str:
        return "DU Bot Team"

    @property
    def hooks(self) -> list[str]:
        return ["on_combat_end", "on_tick", "on_shutdown"]

    # -- hook implementations -------------------------------------------------

    def on_combat_end(self, game_state: Any) -> None:
        """Trigger loot scan after combat ends."""
        self._last_combat_end = time.time()
        self.log("info", "Combat ended — scanning for loot drops")
        self._scan_for_loot(game_state)

    def on_tick(self, game_state: Any) -> None:
        """Periodically scan for loot while idle near combat zones."""
        # Only scan shortly after combat
        if time.time() - self._last_combat_end > 30.0:
            return

        # Don't scan every frame — throttle
        if random.random() < 0.1:  # 10% chance per frame
            self._scan_for_loot(game_state)

    def on_shutdown(self) -> None:
        """Log loot collection summary."""
        self.log(
            "info",
            "Shutdown summary: %d items collected (%s)",
            self._loot_count,
            self._items_collected,
        )

    # -- internal methods -----------------------------------------------------

    def _scan_for_loot(self, game_state: Any) -> None:
        """Scan the game state for nearby loot drops.

        In a full implementation, this would use computer vision to detect
        item indicators on screen. For now, it works with entity data.
        """
        if not hasattr(game_state, "nearby_entities"):
            return

        loot_entities = [
            e for e in game_state.nearby_entities
            if getattr(e, "type_", "") == "item"
            or getattr(e, "name", "").lower() in ("drop", "loot", "item")
        ]

        for entity in loot_entities:
            distance = getattr(entity, "distance", 999)
            if distance <= self.loot_range_px:
                self._collect_loot(entity, game_state)

    def _collect_loot(self, entity: Any, game_state: Any) -> None:
        """Send commands to collect a loot item."""
        # Human-like delay
        delay = self.collection_delay_s * (0.8 + random.random() * 0.4)
        time.sleep(delay)

        item_name = getattr(entity, "name", "unknown")
        self._loot_count += 1
        self._items_collected[item_name] = (
            self._items_collected.get(item_name, 0) + 1
        )

        self._loot_history.append({
            "item": item_name,
            "time": time.time(),
            "location": getattr(game_state, "location", "unknown"),
        })

        self.log("info", "Collected loot: %s (total: %d)", item_name, self._loot_count)

    @property
    def loot_stats(self) -> Dict[str, Any]:
        """Return loot collection statistics."""
        return {
            "total_collected": self._loot_count,
            "by_item": dict(self._items_collected),
            "recent_history": self._loot_history[-20:],
        }
