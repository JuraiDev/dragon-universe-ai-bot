"""
Game state dataclasses for the Dragon Universe AI Automation System.

This module defines the unified representation of the current game state,
including entities, combat decisions, and actions. All other brain modules
operate on these data structures.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class Entity:
    """Represents a detected entity in the game world.

    Attributes:
        name: Display name of the entity.
        type_: Classification — one of "player", "npc", or "enemy".
        distance: Estimated distance in tiles/pixels.
        health_pct: Health percentage (0.0–1.0), if detectable.
        x: Screen X-coordinate of the entity.
        y: Screen Y-coordinate of the entity.
    """

    name: str
    type_: str  # player / npc / enemy
    distance: float
    health_pct: float | None = None
    x: int = 0
    y: int = 0

    def __post_init__(self) -> None:
        if self.type_ not in ("player", "npc", "enemy"):
            raise ValueError(f"Invalid entity type: {self.type_}")


@dataclass
class CombatDecision:
    """Decision produced by the combat evaluator.

    Attributes:
        action: Combat verb — "attack", "flee", "transform", "use_skill",
            "toggle_combo", "target_lock", "dodge".
        target: Name or identifier of the target entity.
        abilities: Ordered list of abilities/skills to use.
        priority: Urgency score 1–10 (higher = more urgent).
    """

    action: str = "idle"
    target: str = ""
    abilities: list[str] = field(default_factory=list)
    priority: int = 1


@dataclass
class Action:
    """A concrete action to be executed by the input module.

    Attributes:
        type_: Action category — "move", "combat", "train", "interact",
            "transform", "flee", "menu", "idle", "chat", "command".
        params: Keyword arguments consumed by the input controller.
        timestamp: Unix time when the action was generated.
    """

    type_: str
    params: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        valid_types = {
            "move",
            "combat",
            "train",
            "interact",
            "transform",
            "flee",
            "menu",
            "idle",
            "chat",
            "command",
        }
        if self.type_ not in valid_types:
            raise ValueError(f"Invalid action type: {self.type_}")


@dataclass
class GameState:
    """Unified snapshot of the game world from all sensors.

    This is the central data structure consumed by the state machine,
    LLM strategist, and strategy library.  Fields are populated by the
    vision module and kept fresh every frame.

    Attributes:
        timestamp: Unix time when this state snapshot was taken.
        screen: Latest BGR frame from the screen capture module.
        health: (current_hp, max_hp) tuple.
        energy: (current_energy, max_energy) tuple.
        location: Inferred location name (e.g. "Earth", "Time Chamber").
        nearby_entities: List of detected players, NPCs, and enemies.
        chat_messages: Recent chat lines (newest last).
        current_transform: Name of active transformation, or "".
        current_state: State-machine state name (e.g. "IDLE").
        tier: Current tier / level (1–50+).
        bp: Current battle power.
        race: Player race (e.g. "Saiyan", "Majin").
        combat_active: Whether the player is currently in combat.
        in_menu: Whether a menu/UI overlay is open.
        is_flying: Whether the player is flying.
    """

    timestamp: float = field(default_factory=time.time)
    screen: np.ndarray = field(default_factory=lambda: np.zeros((1, 1, 3), dtype=np.uint8))
    health: tuple[int, int] = (100, 100)
    energy: tuple[int, int] = (100, 100)
    location: str = "Unknown"
    nearby_entities: list[Entity] = field(default_factory=list)
    chat_messages: list[str] = field(default_factory=list)
    current_transform: str = ""
    current_state: str = "IDLE"
    tier: int = 1
    bp: int = 0
    race: str = "Unknown"
    combat_active: bool = False
    in_menu: bool = False
    is_flying: bool = False

    # -- convenience properties ------------------------------------------------

    @property
    def health_pct(self) -> float:
        """Return health as a fraction (0.0–1.0)."""
        cur, max_ = self.health
        if max_ <= 0:
            return 0.0
        return max(0.0, min(1.0, cur / max_))

    @property
    def energy_pct(self) -> float:
        """Return energy as a fraction (0.0–1.0)."""
        cur, max_ = self.energy
        if max_ <= 0:
            return 0.0
        return max(0.0, min(1.0, cur / max_))

    @property
    def strongest_nearby_enemy(self) -> Entity | None:
        """Return the highest-BP enemy within detection range, or None."""
        enemies = [e for e in self.nearby_entities if e.type_ == "enemy"]
        if not enemies:
            return None
        # Sort by distance ascending — closest enemy is the most immediate threat
        enemies.sort(key=lambda e: e.distance)
        return enemies[0]

    @property
    def is_alive(self) -> bool:
        """Return False when the player is dead or at zero determination."""
        return self.health[0] > 0

    # -- population helpers ----------------------------------------------------

    def update_from_vision(
        self,
        *,
        health: tuple[int, int] | None = None,
        energy: tuple[int, int] | None = None,
        location: str | None = None,
        entities: list[Entity] | None = None,
        chat: list[str] | None = None,
        transform: str | None = None,
        combat: bool | None = None,
        in_menu: bool | None = None,
        flying: bool | None = None,
        frame: np.ndarray | None = None,
    ) -> None:
        """Populate or update fields from computer-vision data.

        Call this every frame from the vision pipeline so the state machine
        and strategist work with fresh information.

        Args:
            health: OCR-read (current, max) health.
            energy: OCR-read (current, max) energy.
            location: Inferred location name.
            entities: Template-matched entities on screen.
            chat: OCR-read recent chat messages.
            transform: Detected active transformation.
            combat: Whether combat indicators are visible.
            in_menu: Whether menu UI is detected.
            flying: Whether the flying indicator is present.
            frame: Latest screen frame (BGR numpy array).
        """
        self.timestamp = time.time()

        if health is not None:
            self.health = health
        if energy is not None:
            self.energy = energy
        if location is not None:
            self.location = location
        if entities is not None:
            self.nearby_entities = entities
        if chat is not None:
            self.chat_messages = chat
        if transform is not None:
            self.current_transform = transform
        if combat is not None:
            self.combat_active = combat
        if in_menu is not None:
            self.in_menu = in_menu
        if flying is not None:
            self.is_flying = flying
        if frame is not None:
            self.screen = frame

        logger.debug(
            "GameState updated: hp=%s/%s en=%s/%s loc=%s entities=%d state=%s",
            self.health[0],
            self.health[1],
            self.energy[0],
            self.energy[1],
            self.location,
            len(self.nearby_entities),
            self.current_state,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a dict (frame excluded — too large for logs)."""
        return {
            "timestamp": self.timestamp,
            "health": self.health,
            "energy": self.energy,
            "health_pct": round(self.health_pct, 2),
            "energy_pct": round(self.energy_pct, 2),
            "location": self.location,
            "nearby_entities": [
                {
                    "name": e.name,
                    "type": e.type_,
                    "distance": e.distance,
                    "health_pct": e.health_pct,
                    "x": e.x,
                    "y": e.y,
                }
                for e in self.nearby_entities
            ],
            "chat_messages": self.chat_messages[-5:],  # last 5 only
            "current_transform": self.current_transform,
            "current_state": self.current_state,
            "tier": self.tier,
            "bp": self.bp,
            "race": self.race,
            "combat_active": self.combat_active,
            "in_menu": self.in_menu,
            "is_flying": self.is_flying,
        }
