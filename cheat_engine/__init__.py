"""
Cheat Engine Module — Client-Side Memory Writing for Dragon Universe AI Bot.

This module builds on top of the ``memory/`` reading infrastructure to provide
full read+write capabilities for game memory manipulation.  It includes:

- :class:`MemoryWriter`: Low-level memory writes with automatic backup and
  page protection management.
- :class:`MemoryPatcher`: High-level patches for Dragon Universe stats,
  health, ki, BP, teleport, god mode, etc.
- :class:`SpeedHack`: Game speed manipulation via timing function patching.
- :class:`TickRateModifier`: Modify the BYOND tick rate.
- :class:`CooldownRemover`: Remove or reduce ability cooldowns via NOP-ing
  and timer freezing.
- :class:`CooldownFreezer`: Background thread that continuously zeros
  cooldown timer values.
- :class:`CheatMenu`: Interactive terminal UI for toggling cheats on/off.
- :class:`Cheat`: Data class representing a single cheat.
- :class:`AntiDetection`: Bypass client-side integrity checks and anti-cheat.
- :class:`IntegrityScanner`: Detailed analysis of anti-cheat mechanisms.

Usage::
    from memory import ProcessScanner, StateExtractor
    from cheat_engine import MemoryWriter, MemoryPatcher, CheatMenu

    scanner = ProcessScanner()
    scanner.auto_attach("dreamseeker.exe")

    extractor = StateExtractor(scanner)
    extractor.calibrate()

    writer = MemoryWriter(scanner)
    patcher = MemoryPatcher(writer, extractor)
    patcher.god_mode()           # become invincible
    patcher.set_bp(99_999_999)   # max battle power
    patcher.set_location(100, 200)  # teleport

    writer.restore_all()         # undo everything
"""

from __future__ import annotations

from typing import TYPE_CHECKING

# Platform-safe: these modules gracefully degrade on non-Windows
from cheat_engine.anti_detection import AntiDetection, IntegrityScanner
from cheat_engine.cheat_menu import Cheat, CheatMenu
from cheat_engine.cooldown_remover import CooldownFreezer, CooldownRemover
from cheat_engine.memory_writer import MemoryPatcher, MemoryWriter
from cheat_engine.speed_hack import SpeedHack, TickRateModifier

if TYPE_CHECKING:
    pass

__all__ = [
    # Core memory writing
    "MemoryWriter",
    "MemoryPatcher",
    # Speed manipulation
    "SpeedHack",
    "TickRateModifier",
    # Cooldown management
    "CooldownRemover",
    "CooldownFreezer",
    # Cheat menu / UI
    "CheatMenu",
    "Cheat",
    # Anti-detection
    "AntiDetection",
    "IntegrityScanner",
]
