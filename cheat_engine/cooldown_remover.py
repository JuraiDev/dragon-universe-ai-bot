"""
cooldown_remover.py — Cooldown removal and freezing for Dragon Universe.

Provides the :class:`CooldownRemover` and :class:`CooldownFreezer` classes
for eliminating or reducing ability cooldowns, teleport delays, transformation
cooldowns, and attack/skill cooldowns.

The two approaches:
1. **Patching**: NOP out the cooldown check instructions (permanent until restore).
2. **Freezing**: Continuously write 0 to cooldown timer addresses (needs a
   background thread).

Example::
    scanner = ProcessScanner()
    scanner.auto_attach("dreamseeker.exe")

    remover = CooldownRemover(scanner, patcher)
    remover.remove_all_cooldowns()       # patch all cooldown checks
    remover.reduce_cooldowns(0.1)        # reduce to 10% of normal

    freezer = CooldownFreezer(scanner)
    freezer.add_address(0x7FFF12340000)  # known cooldown timer address
    freezer.start_freezing()             # background thread zeros it
    # ... play ...
    freezer.stop_freezing()
"""

from __future__ import annotations

import ctypes
import logging
import struct
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from memory.process_scanner import ProcessScanner
    from cheat_engine.memory_writer import MemoryPatcher, MemoryWriter

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Platform guard
# ---------------------------------------------------------------------------
_WINDOWS: bool = sys.platform == "win32"

if _WINDOWS:
    _kernel32 = ctypes.windll.kernel32
else:
    _kernel32 = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# Cooldown type signatures
# ---------------------------------------------------------------------------

# Common instruction patterns for cooldown checks in BYOND/Dream Seeker
# Each entry: (name, pattern, module, nop_length, description)
_COOLDOWN_SIGNATURES: list[tuple[str, str, str, int, str]] = [
    # Conditional jump short — most common cooldown skip pattern
    (
        "cooldown_jnz_short",
        "75 ? 48 8B ? ? ? ? ? E8 ? ? ? ? 48 85",
        "dreamseeker.exe",
        2,
        "Short jnz cooldown skip",
    ),
    # Conditional jump near — larger cooldown windows
    (
        "cooldown_jnz_near",
        "0F 85 ? ? ? ? 48 8D ? ? ? ? ? E8 ? ? ? ?",
        "dreamseeker.exe",
        6,
        "Near jnz cooldown skip",
    ),
    # Less-than-or-equal check — timer <= 0
    (
        "cooldown_jle_short",
        "7E ? 48 8B ? ? ? ? ? E8 ? ? ? ? 48 89",
        "byondcore.dll",
        2,
        "Short jle cooldown check",
    ),
    # Greater-than check — timer > 0
    (
        "cooldown_jg_near",
        "0F 8F ? ? ? ? 48 8D ? ? ? ? ? 48 89",
        "byondcore.dll",
        6,
        "Near jg cooldown check",
    ),
    # Compare + jump equal — cooldown == 0 check
    (
        "cooldown_cmp_je",
        "83 ? ? 00 74 ? 48 8B ? ? ? ? ? E8 ? ? ? ?",
        "dreamseeker.exe",
        6,
        "Compare + je cooldown check",
    ),
    # Floating-point compare — fractional cooldowns
    (
        "cooldown_fcom",
        "F3 0F 10 ? ? F3 0F 10 ? ? ? ? ? 0F 2F ? 77 ?",
        "dreamseeker.exe",
        6,
        "Float compare cooldown check",
    ),
]


# ---------------------------------------------------------------------------
# CooldownRemover
# ---------------------------------------------------------------------------


class CooldownRemover:
    """Remove or reduce cooldowns on abilities and actions.

    Uses a combination of instruction NOP-ing and value freezing to
    eliminate delays between actions.

    Attributes:
        process: The attached :class:`ProcessScanner`.
        patcher: The :class:`MemoryPatcher` for high-level writes.
        _patches_applied: List of (address, description) for applied patches.
    """

    def __init__(self, process: ProcessScanner, patcher: MemoryPatcher) -> None:
        self.process: ProcessScanner = process
        self.patcher: MemoryPatcher = patcher
        self._patches_applied: list[tuple[int, str]] = []
        self._cooldown_addrs: list[int] = []
        self._reduction_factor: float = 1.0
        logger.info("CooldownRemover initialized")

    # ── Bulk removal ──

    def remove_all_cooldowns(self) -> bool:
        """Remove all cooldowns by NOP-ing check instructions and freezing timers.

        This is the "nuclear option" — it applies every available cooldown
        removal technique simultaneously.

        Returns:
            ``True`` if any patch or freeze was applied.
        """
        results: list[bool] = []

        # Remove specific cooldown types
        results.append(self.remove_teleport_cooldown())
        results.append(self.remove_transformation_cooldown())
        results.append(self.remove_attack_cooldown())
        results.append(self.remove_skill_cooldown())

        # Find and freeze any remaining cooldown timer addresses
        cooldown_addrs = self.find_cooldown_addresses()
        if cooldown_addrs:
            freezer = CooldownFreezer(self.process)
            for addr in cooldown_addrs[:10]:  # limit to first 10
                freezer.add_address(addr)
            freezer.start_freezing()
            results.append(True)
            logger.info("Started freezing %d cooldown timer addresses", len(cooldown_addrs[:10]))

        success = any(results)
        logger.info(
            "remove_all_cooldowns: %d/%d methods applied",
            sum(results),
            len(results),
        )
        return success

    # ── Specific cooldown removals ──

    def remove_teleport_cooldown(self) -> bool:
        """Remove teleport cooldown.

        NOPs out the cooldown check in the teleport handler and sets
        any teleport timer values to 0.

        Returns:
            ``True`` if any patch was applied.
        """
        return self._nop_by_pattern("teleport", "75 ? 48 8B ? ? ? ? ? E8 ? ? ? ? 48 8B")

    def remove_transformation_cooldown(self) -> bool:
        """Remove transformation cooldown.

        NOPs out the cooldown check in the transformation handler.

        Returns:
            ``True`` if any patch was applied.
        """
        return self._nop_by_pattern("transformation", "74 ? 48 8B ? ? ? ? ? 48 8D ? ? ? ? ? E8")

    def remove_attack_cooldown(self) -> bool:
        """Remove attack cooldown.

        NOPs out the cooldown check in the attack handler.

        Returns:
            ``True`` if any patch was applied.
        """
        return self._nop_by_pattern("attack", "75 ? 48 8B ? ? ? ? ? E8 ? ? ? ? 83 ? ? 01")

    def remove_skill_cooldown(self, skill_name: str | None = None) -> bool:
        """Remove skill cooldown(s).

        If *skill_name* is ``None``, removes all skill cooldowns.
        Otherwise, attempts to remove the cooldown for the named skill.

        Args:
            skill_name: Specific skill name, or ``None`` for all skills.

        Returns:
            ``True`` if any patch was applied.
        """
        if skill_name is None:
            # Remove all skill cooldowns
            return self._nop_by_pattern("all_skills", "75 ? 48 8B ? ? ? ? ? E8 ? ? ? ? 48 85")
        else:
            # Try to find skill-specific cooldown
            logger.info("Removing cooldown for skill '%s'", skill_name)
            # Skill-specific patterns would require game-specific RE
            return self._nop_by_pattern(
                f"skill_{skill_name}",
                "75 ? 48 8B ? ? ? ? ? E8 ? ? ? ? 48 89",
            )

    # ── Reduction (not full removal) ──

    def reduce_cooldowns(self, factor: float = 0.1) -> bool:
        """Reduce all cooldowns by a factor.

        Finds cooldown timer addresses and multiplies their values by
        *factor*, making cooldowns shorter but not instant.

        Args:
            factor: Reduction factor (0.1 = 10% of normal cooldown,
                0.5 = half cooldown).  Must be in (0.0, 1.0].

        Returns:
            ``True`` if any cooldown was reduced.
        """
        if factor <= 0.0 or factor > 1.0:
            logger.error("Invalid reduction factor: %f (must be in (0, 1])", factor)
            return False

        self._reduction_factor = factor
        addrs = self.find_cooldown_addresses()
        if not addrs:
            logger.warning("No cooldown addresses found to reduce")
            return False

        modified = 0
        for addr in addrs:
            current = self.process.read_int32(addr)
            if current is not None and current > 0:
                new_val = max(1, int(current * factor))
                if self._write_int32(addr, new_val):
                    modified += 1

        logger.info(
            "Reduced %d cooldown timers by factor %.2f", modified, factor
        )
        return modified > 0

    # ── Cooldown discovery ──

    def find_cooldown_addresses(self) -> list[int]:
        """Scan memory for values that look like cooldown timers.

        Cooldown timers are typically:
        - Positive integers counting down to 0
        - Found near other timer-related values
        - In the range 1-300000 (ms) during active cooldowns

        Returns:
            List of memory addresses that likely contain cooldown timers.
        """
        if not _WINDOWS:
            return []

        if self._cooldown_addrs:
            return self._cooldown_addrs

        found: list[int] = []

        try:
            regions = self.process.get_memory_regions(only_readable=True)

            for region in regions:
                base = region["base"]
                size = region["size"]

                # Skip tiny regions
                if size < 64:
                    continue

                # Read region in chunks to avoid large allocations
                chunk_size = 65536
                for offset in range(0, size, chunk_size):
                    to_read = min(chunk_size, size - offset)
                    raw = self.process.read_memory(base + offset, to_read)
                    if raw is None or len(raw) < 4:
                        continue

                    # Scan for int32 values that look like cooldown timers
                    # Typical cooldown range: 1 to 300000 (milliseconds)
                    for i in range(0, len(raw) - 3, 4):
                        val = struct.unpack("<i", raw[i : i + 4])[0]
                        if 1 <= val <= 300000:
                            addr = base + offset + i
                            found.append(addr)

                    # Stop after finding enough candidates
                    if len(found) >= 100:
                        break

                if len(found) >= 100:
                    break

        except Exception as exc:
            logger.error("find_cooldown_addresses failed: %s", exc)

        self._cooldown_addrs = found
        logger.info("Found %d potential cooldown timer addresses", len(found))
        return found

    # ── Single-address freeze ──

    def freeze_cooldown(self, address: int) -> bool:
        """Continuously write 0 to a cooldown address.

        This is a blocking call that zeros the cooldown timer in a loop.
        For non-blocking operation, use :class:`CooldownFreezer` instead.

        Args:
            address: Memory address of the cooldown timer.

        Returns:
            ``True`` (returns when interrupted).
        """
        logger.info("Freezing cooldown at 0x%X (press Ctrl+C to stop)", address)
        try:
            while True:
                self._write_int32(address, 0)
                time.sleep(0.01)  # 100 Hz
        except KeyboardInterrupt:
            logger.info("Cooldown freeze stopped")
        return True

    # ── Status ──

    def get_applied_patches(self) -> list[dict[str, Any]]:
        """Return a list of all applied cooldown patches.

        Returns:
            List of dicts with ``address``, ``description`` keys.
        """
        return [
            {"address": addr, "description": desc}
            for addr, desc in self._patches_applied
        ]

    # ── Internal helpers ──

    def _nop_by_pattern(self, name: str, pattern: str, module: str = "dreamseeker.exe") -> bool:
        """Find a byte pattern and NOP it out.

        Args:
            name: Descriptive name for the patch (used for logging).
            pattern: Byte pattern to search for.
            module: Module to search within.

        Returns:
            ``True`` if any patch was applied.
        """
        if not _WINDOWS:
            return False

        try:
            from memory.signature_scanner import Signature, SignatureScanner

            sig = Signature(
                name=f"cd_{name}",
                pattern=pattern,
                module=module,
            )
            scanner = SignatureScanner(self.process)
            addrs = scanner.scan(pattern, module=module, max_results=3)

            if not addrs:
                logger.debug("Cooldown pattern '%s' not found", name)
                return False

            from cheat_engine.memory_writer import MemoryWriter

            writer = MemoryWriter(self.process)
            patched = False

            for addr in addrs:
                # Read the instruction to determine NOP length
                instr_bytes = self.process.read_memory(addr, 6)
                if instr_bytes is None:
                    continue

                # Determine NOP length based on instruction type
                nop_len = self._determine_nop_length(instr_bytes)
                if nop_len <= 0:
                    nop_len = 2  # default short NOP

                if writer.nop_instruction(addr, nop_len):
                    desc = f"Cooldown '{name}' at 0x{addr:X}"
                    self._patches_applied.append((addr, desc))
                    logger.info("NOP'd %s (%d bytes at 0x%X)", name, nop_len, addr)
                    patched = True

            return patched

        except Exception as exc:
            logger.debug("_nop_by_pattern('%s'): %s", name, exc)
            return False

    def _determine_nop_length(self, instr: bytes) -> int:
        """Determine how many bytes to NOP based on the instruction bytes.

        Args:
            instr: First few bytes of the instruction.

        Returns:
            Number of bytes to replace with NOPs.
        """
        if len(instr) == 0:
            return 0

        # Short conditional jump: 2 bytes (e.g. 75 XX, 74 XX, 7E XX)
        if instr[0] in (0x74, 0x75, 0x7E, 0x7F, 0x76, 0x77, 0x78, 0x79, 0x7A, 0x7B, 0x7C, 0x7D):
            return 2

        # Long conditional jump: 6 bytes (0F 80-8F XX XX XX XX)
        if len(instr) >= 2 and instr[0] == 0x0F and 0x80 <= instr[1] <= 0x8F:
            return 6

        # Near call/jmp: 5 bytes (E8/E9 XX XX XX XX)
        if instr[0] in (0xE8, 0xE9):
            return 5

        # Short jmp: 2 bytes (EB XX)
        if instr[0] == 0xEB:
            return 2

        # Default: try 2 bytes for short jumps, 6 for everything else
        return 6

    def _write_int32(self, address: int, value: int) -> bool:
        """Write int32 using MemoryWriter (internal helper to avoid circular import issues)."""
        try:
            from cheat_engine.memory_writer import MemoryWriter

            writer = MemoryWriter(self.process)
            return writer.write_int32(address, value)
        except Exception as exc:
            logger.debug("_write_int32(0x%X, %d) failed: %s", address, value, exc)
            return False

    def __repr__(self) -> str:
        return f"CooldownRemover(patches={len(self._patches_applied)}, factor={self._reduction_factor})"


# ---------------------------------------------------------------------------
# CooldownFreezer — background thread cooldown zeroing
# ---------------------------------------------------------------------------


class CooldownFreezer:
    """Continuously freeze cooldown values to 0 using a background thread.

    This is the most reliable method for cooldown removal — instead of
    patching instructions (which can be detected or fail after updates),
    it continuously overwrites cooldown timer values to 0 at 100 Hz.

    Attributes:
        process: The attached :class:`ProcessScanner`.
        addresses: List of cooldown timer addresses to freeze.
        running: ``True`` if the freeze loop is currently active.
        interval: Sleep interval between freeze passes (default 0.01 = 100 Hz).
    """

    def __init__(self, process: ProcessScanner) -> None:
        self.process: ProcessScanner = process
        self.addresses: list[int] = []
        self.running: bool = False
        self.interval: float = 0.01  # 100 Hz default
        self._thread: threading.Thread | None = None
        self._stop_event: threading.Event = threading.Event()
        self._lock: threading.Lock = threading.Lock()
        self._write_count: int = 0
        self._error_count: int = 0
        logger.info("CooldownFreezer initialized")

    # ── Address management ──

    def add_address(self, address: int) -> None:
        """Add a cooldown timer address to the freeze list.

        Args:
            address: Memory address of a cooldown timer (int32).
        """
        if address <= 0:
            logger.warning("Invalid cooldown address: 0x%X", address)
            return

        with self._lock:
            if address not in self.addresses:
                self.addresses.append(address)
                logger.debug("Added cooldown address 0x%X", address)

    def remove_address(self, address: int) -> None:
        """Remove an address from the freeze list.

        Args:
            address: Address to remove.
        """
        with self._lock:
            if address in self.addresses:
                self.addresses.remove(address)
                logger.debug("Removed cooldown address 0x%X", address)

    def clear_addresses(self) -> None:
        """Clear all addresses from the freeze list."""
        with self._lock:
            count = len(self.addresses)
            self.addresses.clear()
            logger.debug("Cleared %d cooldown addresses", count)

    def get_addresses(self) -> list[int]:
        """Return a copy of the current address list."""
        with self._lock:
            return list(self.addresses)

    # ── Lifecycle ──

    def start_freezing(self) -> None:
        """Start the background thread that continuously zeros cooldowns.

        The thread runs at 100 Hz (configurable via :attr:`interval`),
        writing 0 to every registered address on each pass.
        """
        if self.running:
            logger.warning("CooldownFreezer already running")
            return

        if not self.addresses:
            logger.warning("No cooldown addresses registered — freezer has no effect")
            return

        self.running = True
        self._stop_event.clear()
        self._write_count = 0
        self._error_count = 0

        self._thread = threading.Thread(
            target=self._freeze_loop,
            name="CooldownFreezer",
            daemon=True,
        )
        self._thread.start()

        logger.info(
            "CooldownFreezer started (%d addresses, %.0f Hz)",
            len(self.addresses),
            1.0 / self.interval,
        )

    def stop_freezing(self) -> None:
        """Stop the background freeze thread.

        Signals the thread to stop and waits up to 1 second for it to exit.
        """
        if not self.running:
            return

        self._stop_event.set()
        self.running = False

        if self._thread is not None:
            self._thread.join(timeout=1.0)
            if self._thread.is_alive():
                logger.warning("CooldownFreezer thread did not exit within 1 second")
            self._thread = None

        logger.info(
            "CooldownFreezer stopped (%d writes, %d errors)",
            self._write_count,
            self._error_count,
        )

    # ── Freeze loop ──

    def _freeze_loop(self) -> None:
        """Main freeze loop — runs in a background thread.

        Continuously writes 0 to all registered cooldown addresses until
        :meth:`stop_freezing` is called.
        """
        logger.debug("Freeze loop started")
        zero_bytes = struct.pack("<i", 0)

        while not self._stop_event.is_set():
            with self._lock:
                addrs = list(self.addresses)

            for addr in addrs:
                try:
                    # Fast path: skip if process handle is gone
                    if self.process.process_handle is None:
                        self._error_count += 1
                        continue

                    # Write 0 directly using WriteProcessMemory
                    if _WINDOWS and _kernel32 is not None:
                        buf = ctypes.create_string_buffer(zero_bytes)
                        written = ctypes.c_size_t(0)
                        success = _kernel32.WriteProcessMemory(
                            self.process.process_handle,
                            ctypes.c_void_p(addr),
                            buf,
                            4,
                            ctypes.byref(written),
                        )
                        if success:
                            self._write_count += 1
                        else:
                            self._error_count += 1
                    else:
                        self._error_count += 1

                except Exception:
                    self._error_count += 1

            # Sleep between passes
            self._stop_event.wait(self.interval)

        logger.debug("Freeze loop exited")

    # ── Status ──

    def get_stats(self) -> dict[str, Any]:
        """Return freeze statistics.

        Returns:
            Dict with ``running``, ``addresses``, ``write_count``,
            ``error_count``, ``interval``.
        """
        return {
            "running": self.running,
            "addresses": len(self.addresses),
            "write_count": self._write_count,
            "error_count": self._error_count,
            "interval_ms": int(self.interval * 1000),
            "rate_hz": int(1.0 / self.interval),
        }

    def is_running(self) -> bool:
        """Return ``True`` if the freeze loop is active."""
        return self.running

    def __enter__(self) -> CooldownFreezer:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.stop_freezing()

    def __repr__(self) -> str:
        return (
            f"CooldownFreezer(addrs={len(self.addresses)}, "
            f"running={self.running}, "
            f"writes={self._write_count})"
        )
