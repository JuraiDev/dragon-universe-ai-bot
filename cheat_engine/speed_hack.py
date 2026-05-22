"""
speed_hack.py — Game speed manipulation for Dragon Universe.

Provides the :class:`SpeedHack` and :class:`TickRateModifier` classes for
accelerating or decelerating game time.  Works by patching timing
functions (``QueryPerformanceCounter``, ``timeGetTime``, ``GetTickCount``)
to return modified values, causing the game loop to run faster or slower.

Also includes training/movement speedups and cooldown removal.

Example::
    scanner = ProcessScanner()
    scanner.auto_attach("dreamseeker.exe")

    speed = SpeedHack(scanner)
    speed.set_speed_multiplier(5.0)   # 5x game speed
    speed.speed_up_training(10.0)     # 10x training BP gain

    speed.reset_speed()               # restore normal speed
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
# Windows constants
# ---------------------------------------------------------------------------
PAGE_EXECUTE_READWRITE = 0x40

# Common timing function signatures in Windows executables
# These patterns locate the function entry points for hooking
_TIMING_SIGNATURES: dict[str, dict[str, Any]] = {
    "QueryPerformanceCounter": {
        # ntdll!NtQueryPerformanceCounter — typical x64 prologue
        "pattern": "48 89 5C 24 ? 48 89 74 24 ? 57 48 83 EC 20",
        "module": "ntdll.dll",
        "description": "High-resolution performance counter",
    },
    "timeGetTime": {
        # winmm!timeGetTime — short function
        "pattern": "48 FF 25 ? ? ? ?",  # jmp qword ptr [rip+...]
        "module": "winmm.dll",
        "description": "Multimedia timer",
    },
    "GetTickCount": {
        # kernel32!GetTickCount — typically reads from KUSER_SHARED_DATA
        "pattern": "48 C1 E1 1D 48 8B 05 ? ? ? ?",
        "module": "kernel32.dll",
        "description": "Milliseconds since system start",
    },
    "GetTickCount64": {
        # kernel32!GetTickCount64
        "pattern": "48 8B 05 ? ? ? ? 48 C1 E0 10",
        "module": "kernel32.dll",
        "description": "64-bit milliseconds since system start",
    },
    "QueryPerformanceFrequency": {
        # ntdll!NtQueryPerformanceFrequency
        "pattern": "B8 ? ? ? ? 0F 05 C3",
        "module": "ntdll.dll",
        "description": "QPC frequency (ticks per second)",
    },
}

# x64 shellcode templates for speed multiplier injection
# These are simplified examples — real-world use requires an injector DLL
# or a more sophisticated remote-code-allocation approach.
_SPEED_HOOK_STUB: bytes = (
    # push rbx
    b"\x53"
    # mov rbx, [original_function_ptr]
    b"\x48\xBB\x00\x00\x00\x00\x00\x00\x00\x00"
    # call rbx
    b"\xFF\xD3"
    # mov rcx, [multiplier_double]
    b"\x48\xB9\x00\x00\x00\x00\x00\x00\x00\x00"
    # cvtsi2sd xmm0, rax
    b"\xF2\x48\x0F\x2A\xC0"
    # mulsd xmm0, [rcx]
    b"\xF2\x0F\x59\x01"
    # cvttsd2si rax, xmm0
    b"\xF2\x48\x0F\x2C\xC0"
    # pop rbx
    b"\x5B"
    # ret
    b"\xC3"
)


# ---------------------------------------------------------------------------
# TimingFunction dataclass
# ---------------------------------------------------------------------------


@dataclass
class _TimingFunction:
    """Internal: metadata about a found timing function."""

    name: str
    address: int
    module: str
    original_bytes: bytes
    patched: bool = False


# ---------------------------------------------------------------------------
# SpeedHack
# ---------------------------------------------------------------------------


class SpeedHack:
    """Speed up or slow down game processes by patching timing functions.

    The core technique:
    1. Find timing functions (QueryPerformanceCounter, timeGetTime, etc.)
       in the target process.
    2. Patch them to multiply the returned time value by a factor.
    3. The game loop thinks time is passing faster/slower and adjusts
       simulation speed accordingly.

    A multiplier > 1.0 speeds the game up; < 1.0 slows it down.

    On non-Windows platforms all methods log a warning and return ``False``.

    Attributes:
        process: The attached :class:`ProcessScanner`.
        current_multiplier: The currently applied speed multiplier.
        timing_functions: Dict of found timing functions.
    """

    def __init__(self, process: ProcessScanner) -> None:
        self.process: ProcessScanner = process
        self.current_multiplier: float = 1.0
        self.timing_functions: dict[str, _TimingFunction] = {}
        self._original_speeds: dict[str, float] = {}
        self._lock: threading.RLock = threading.RLock()
        self._patch_cache: dict[str, bytes] = {}  # name -> original bytes
        self._tick_rate_addr: int | None = None
        self._tick_rate_original: int | None = None
        logger.info("SpeedHack initialized (process=%s)", process)

    # ── Core speed control ──

    def set_speed_multiplier(self, multiplier: float) -> bool:
        """Set the game speed multiplier.

        Patches ``QueryPerformanceCounter`` and ``timeGetTime`` to return
        time values scaled by *multiplier*.  A value of ``2.0`` makes the
        game run at 2x speed; ``0.5`` makes it run at half speed.

        Args:
            multiplier: Speed factor (1.0 = normal, 2.0 = 2x, 5.0 = 5x).
                Must be positive and <= 100.0.

        Returns:
            ``True`` if at least one timing function was patched.
        """
        if not _WINDOWS or _kernel32 is None:
            logger.warning("SpeedHack: not on Windows")
            return False

        if multiplier <= 0:
            logger.error("Speed multiplier must be > 0 (got %f)", multiplier)
            return False
        if multiplier > 100.0:
            logger.warning("Speed multiplier clamped from %f to 100.0", multiplier)
            multiplier = 100.0

        with self._lock:
            # Find timing functions if not already cached
            if not self.timing_functions:
                self.find_timing_functions()

            if not self.timing_functions:
                logger.error("No timing functions found — cannot apply speed hack")
                return False

            # Apply patch to each timing function
            patched_count = 0
            for name, tf in self.timing_functions.items():
                if self._patch_timing_function(name, multiplier):
                    patched_count += 1

            if patched_count > 0:
                self.current_multiplier = multiplier
                logger.info(
                    "Speed multiplier set to %.2fx (%d/%d functions patched)",
                    multiplier,
                    patched_count,
                    len(self.timing_functions),
                )
                return True
            else:
                logger.error("Failed to patch any timing function")
                return False

    def reset_speed(self) -> bool:
        """Restore normal game speed (multiplier = 1.0).

        Returns:
            ``True`` if all patches were restored.
        """
        if self.current_multiplier == 1.0 and not self._patch_cache:
            return True

        with self._lock:
            restored = 0
            failed = 0

            for name, tf in list(self.timing_functions.items()):
                if self._restore_timing_function(name):
                    restored += 1
                else:
                    failed += 1

            self.current_multiplier = 1.0
            self._patch_cache.clear()

            logger.info(
                "Speed reset: %d restored, %d failed", restored, failed
            )
            return failed == 0

    # ── Preset speed modes ──

    def speed_up_training(self, multiplier: float = 5.0) -> bool:
        """Speed up training for faster BP gain.

        Combines a global speed multiplier with training-specific
        acceleration by also patching the training multiplier chain.

        Args:
            multiplier: Speed factor for training (default 5.0).

        Returns:
            ``True`` if the speed patch was applied.
        """
        result = self.set_speed_multiplier(multiplier)
        if result:
            # Also try to boost the in-game training multiplier value
            try:
                chain = self._get_chain("training_multiplier")
                if chain:
                    addr = chain.resolve(self.process)
                    if addr:
                        from cheat_engine.memory_writer import MemoryWriter
                        writer = MemoryWriter(self.process)
                        writer.write_float(addr, float(multiplier))
                        logger.info("Training multiplier set to %.1fx", multiplier)
            except Exception as exc:
                logger.debug("Could not patch training multiplier value: %s", exc)
        return result

    def speed_up_movement(self, multiplier: float = 2.0) -> bool:
        """Speed up player movement.

        This applies the global speed multiplier.  For finer control,
        movement speed is usually governed by the ``speed`` stat — use
        :meth:`MemoryPatcher.set_stat` for that.

        Args:
            multiplier: Speed factor for movement (default 2.0).

        Returns:
            ``True`` if the speed patch was applied.
        """
        result = self.set_speed_multiplier(multiplier)
        if result:
            # Try to increase the speed stat as well
            try:
                chain = self._get_chain("speed")
                if chain:
                    addr = chain.resolve(self.process)
                    if addr:
                        from cheat_engine.memory_writer import MemoryWriter
                        writer = MemoryWriter(self.process)
                        writer.write_int32(addr, int(5000 * multiplier))
                        logger.info("Movement speed stat boosted to %d", int(5000 * multiplier))
            except Exception as exc:
                logger.debug("Could not patch movement speed: %s", exc)
        return result

    # ── Cooldown removal ──

    def remove_training_cooldown(self) -> bool:
        """Remove cooldown between training actions.

        Attempts to NOP out the cooldown check instructions in the
        training action handler.

        Returns:
            ``True`` if any patch was applied.
        """
        return self._nop_cooldown_check("training_cooldown")

    def remove_transform_cooldown(self) -> bool:
        """Remove transformation cooldown.

        Attempts to NOP out the cooldown check in the transformation handler.

        Returns:
            ``True`` if any patch was applied.
        """
        return self._nop_cooldown_check("transform_cooldown")

    def instant_actions(self) -> bool:
        """Remove all action delays by maximizing global speed.

        Sets the speed multiplier to a very high value (50x), effectively
        making all actions instantaneous from the game's perspective.

        Returns:
            ``True`` if the speed patch was applied.
        """
        logger.info("Enabling instant actions (50x speed)")
        return self.set_speed_multiplier(50.0)

    # ── Timing function discovery ──

    def find_timing_functions(self) -> list[dict[str, Any]]:
        """Scan for timing functions in the target process.

        Searches for ``QueryPerformanceCounter``, ``timeGetTime``,
        ``GetTickCount``, ``GetTickCount64``, and
        ``QueryPerformanceFrequency`` using byte-pattern signatures.

        Returns:
            List of dicts with ``name``, ``address``, ``module``, ``description``.
        """
        if not _WINDOWS:
            return []

        found: list[dict[str, Any]] = []

        for name, info in _TIMING_SIGNATURES.items():
            try:
                from memory.signature_scanner import Signature, SignatureScanner

                sig = Signature(
                    name=f"timing_{name}",
                    pattern=info["pattern"],
                    module=info["module"],
                    description=info["description"],
                )
                scanner = SignatureScanner(self.process)
                addr = scanner.find_signature(sig)

                if addr is not None:
                    # Read original bytes for backup
                    original = self.process.read_memory(addr, 16) or b""
                    tf = _TimingFunction(
                        name=name,
                        address=addr,
                        module=info["module"],
                        original_bytes=original,
                    )
                    self.timing_functions[name] = tf
                    found.append(
                        {
                            "name": name,
                            "address": addr,
                            "module": info["module"],
                            "description": info["description"],
                        }
                    )
                    logger.info(
                        "Found timing function '%s' at 0x%X in %s",
                        name,
                        addr,
                        info["module"],
                    )
            except Exception as exc:
                logger.debug("find_timing_functions: '%s' error: %s", name, exc)

        if not found:
            logger.warning("No timing functions found — speed hack unavailable")

        return found

    # ── Low-level patching ──

    def patch_timing_function(self, address: int, multiplier: float) -> bool:
        """Patch a specific timing function at *address*.

        This is a low-level method that patches the function prologue to
        jump to a multiplier stub.  The stub multiplies the return value.

        Args:
            address: Address of the timing function entry point.
            multiplier: Speed multiplier to apply.

        Returns:
            ``True`` on success.
        """
        if not _WINDOWS or _kernel32 is None:
            return False

        try:
            from cheat_engine.memory_writer import MemoryWriter

            writer = MemoryWriter(self.process)

            # Backup original bytes
            original = self.process.read_memory(address, 14)
            if original is None:
                logger.error("Cannot read timing function at 0x%X", address)
                return False

            # Store in cache for restoration
            cache_key = f"timing_0x{address:X}"
            self._patch_cache[cache_key] = original

            # Allocate memory for the multiplier stub + double value
            stub_size = 128
            alloc_addr = self._allocate_remote_memory(stub_size)
            if alloc_addr is None:
                logger.error("Failed to allocate remote memory for speed stub")
                return False

            # Write the multiplier double value
            multiplier_bytes = struct.pack("<d", float(multiplier))
            writer.write_bytes(alloc_addr + 64, multiplier_bytes)

            # Build a relative jump from the function to our stub
            # jmp rel32: E9 XX XX XX XX
            rel_jump = self._calc_relative_jump(address, alloc_addr, 5)
            jump_bytes = b"\xE9" + struct.pack("<i", rel_jump)

            # NOP pad the rest of the overwritten bytes
            nop_padding = b"\x90" * (14 - 5)
            patch = jump_bytes + nop_padding

            # Patch the function prologue
            result = writer.write_bytes(address, patch)
            if result:
                logger.debug(
                    "Patched timing function at 0x%X (stub=0x%X, mul=%.2f)",
                    address,
                    alloc_addr,
                    multiplier,
                )
            return result

        except Exception as exc:
            logger.error("patch_timing_function(0x%X) failed: %s", address, exc)
            return False

    def restore_timing(self) -> bool:
        """Restore all patched timing functions to their original bytes.

        Returns:
            ``True`` if all restorations succeeded.
        """
        return self.reset_speed()

    # ── Internal helpers ──

    def _patch_timing_function(self, name: str, multiplier: float) -> bool:
        """Patch a cached timing function by name."""
        tf = self.timing_functions.get(name)
        if tf is None or tf.address == 0:
            return False

        cache_key = f"timing_{name}"
        if cache_key not in self._patch_cache:
            original = self.process.read_memory(tf.address, 14)
            if original:
                self._patch_cache[cache_key] = original

        return self.patch_timing_function(tf.address, multiplier)

    def _restore_timing_function(self, name: str) -> bool:
        """Restore a single timing function from backup."""
        cache_key = f"timing_{name}"
        original = self._patch_cache.get(cache_key)
        if original is None:
            return False

        tf = self.timing_functions.get(name)
        if tf is None:
            return False

        try:
            from cheat_engine.memory_writer import MemoryWriter

            writer = MemoryWriter(self.process)
            result = writer.write_bytes(tf.address, original)
            if result:
                logger.debug("Restored timing function '%s' at 0x%X", name, tf.address)
                self._patch_cache.pop(cache_key, None)
            return result
        except Exception as exc:
            logger.error("Failed to restore '%s': %s", name, exc)
            return False

    def _nop_cooldown_check(self, cooldown_type: str) -> bool:
        """NOP out a cooldown check pattern.

        Scans for common cooldown check instruction sequences and NOPs
        them out.

        Args:
            cooldown_type: Identifies which cooldown to remove (used for logging).

        Returns:
            ``True`` if any patch was applied.
        """
        if not _WINDOWS:
            return False

        # Common cooldown check patterns:
        # These are jnz/jz instructions that skip the action if cooldown > 0
        cooldown_patterns: list[tuple[str, str, int]] = [
            # (pattern, module, nop_length)
            (
                "75 ? 48 8B ? ? ? ? ? E8 ? ? ? ?",
                "dreamseeker.exe",
                2,
            ),  # jnz short + following check
            (
                "0F 85 ? ? ? ? 48 8D ? ? ? ? ? E8",
                "dreamseeker.exe",
                6,
            ),  # jnz near
            (
                "7E ? 48 8B ? ? ? ? ? E8 ? ? ? ?",
                "byondcore.dll",
                2,
            ),  # jle short
        ]

        patched_any = False
        for pattern, module, nop_len in cooldown_patterns:
            try:
                from memory.signature_scanner import Signature, SignatureScanner

                sig = Signature(
                    name=f"cooldown_{cooldown_type}",
                    pattern=pattern,
                    module=module,
                )
                scanner = SignatureScanner(self.process)
                addrs = scanner.scan(sig.pattern, module=module, max_results=5)

                for addr in addrs:
                    from cheat_engine.memory_writer import MemoryWriter

                    writer = MemoryWriter(self.process)
                    if writer.nop_instruction(addr, nop_len):
                        logger.info(
                            "NOP'd %s check at 0x%X (%d bytes)",
                            cooldown_type,
                            addr,
                            nop_len,
                        )
                        patched_any = True
            except Exception as exc:
                logger.debug("_nop_cooldown_check(%s): %s", cooldown_type, exc)

        if not patched_any:
            logger.warning("Could not find %s cooldown pattern to NOP", cooldown_type)

        return patched_any

    def _get_chain(self, name: str) -> Any:
        """Get a PointerChain from the process resolver if available."""
        try:
            from memory.pointer_chain import ChainResolver

            resolver = ChainResolver(self.process)
            return resolver.get(name)
        except Exception:
            return None

    def _allocate_remote_memory(self, size: int) -> int | None:
        """Allocate executable memory in the target process.

        Args:
            size: Number of bytes to allocate.

        Returns:
            Base address of allocated memory, or ``None`` on failure.
        """
        if not _WINDOWS or _kernel32 is None or self.process.process_handle is None:
            return None

        MEM_COMMIT_RESERVE = 0x1000 | 0x2000
        alloc = _kernel32.VirtualAllocEx(
            self.process.process_handle,
            ctypes.c_void_p(0),  # let system choose address
            ctypes.c_size_t(size),
            ctypes.c_ulong(MEM_COMMIT_RESERVE),
            ctypes.c_ulong(PAGE_EXECUTE_READWRITE),
        )
        if not alloc:
            err = ctypes.get_last_error()
            logger.error("VirtualAllocEx(%d bytes) failed: error=%d", size, err)
            return None

        logger.debug("Allocated %d bytes at 0x%X in remote process", size, alloc)
        return alloc

    @staticmethod
    def _calc_relative_jump(src: int, dst: int, instruction_len: int) -> int:
        """Calculate a 32-bit relative displacement for jmp/call.

        Args:
            src: Address of the jump instruction.
            dst: Destination address.
            instruction_len: Total length of the jump instruction in bytes.

        Returns:
            Signed 32-bit relative offset.
        """
        return dst - (src + instruction_len)

    def get_status(self) -> dict[str, Any]:
        """Return current speed hack status.

        Returns:
            Dict with ``multiplier``, ``functions_found``, ``functions_patched``.
        """
        return {
            "multiplier": self.current_multiplier,
            "functions_found": list(self.timing_functions.keys()),
            "functions_patched": [
                name
                for name, tf in self.timing_functions.items()
                if tf.patched
            ],
            "patch_count": len(self._patch_cache),
        }

    def __repr__(self) -> str:
        return (
            f"SpeedHack(mul={self.current_multiplier:.1f}x, "
            f"functions={len(self.timing_functions)}, "
            f"patches={len(self._patch_cache)})"
        )


# ---------------------------------------------------------------------------
# TickRateModifier
# ---------------------------------------------------------------------------


class TickRateModifier:
    """Modify the game tick rate for faster processing.

    BYOND games typically run at a fixed tick rate (10-20 Hz).  This class
    attempts to locate and modify the tick rate variable in memory, causing
    the game loop to execute more frequently.

    This is more targeted than the global :class:`SpeedHack` — it only
    affects the game simulation tick, not animation or input timing.

    Attributes:
        process: The attached :class:`ProcessScanner`.
        current_hz: The currently set tick rate (``None`` if not modified).
    """

    # Common BYOND tick rate values (in Hz)
    DEFAULT_TICK_RATES: list[float] = [10.0, 20.0, 30.0, 40.0]

    def __init__(self, process: ProcessScanner) -> None:
        self.process: ProcessScanner = process
        self.current_hz: float | None = None
        self._tick_rate_addr: int | None = None
        self._tick_rate_backup: bytes | None = None
        logger.info("TickRateModifier initialized")

    def set_tick_rate(self, hz: float) -> bool:
        """Set the game tick rate.

        Attempts to find and modify the tick rate variable in the BYOND
        runtime.  Higher values = faster game simulation.

        Args:
            hz: New tick rate in Hz (e.g. 60.0 for 60 ticks per second).
                Typical range: 10-120.  Values > 100 may cause instability.

        Returns:
            ``True`` if the tick rate was successfully modified.
        """
        if not _WINDOWS or _kernel32 is None:
            logger.warning("TickRateModifier: not on Windows")
            return False

        if hz <= 0:
            logger.error("Tick rate must be positive (got %f)", hz)
            return False
        if hz > 200:
            logger.warning("Tick rate clamped from %f to 200", hz)
            hz = 200.0

        # If we haven't found the tick rate address yet, search for it
        if self._tick_rate_addr is None:
            self._tick_rate_addr = self._find_tick_rate_address()

        if self._tick_rate_addr is None:
            logger.error("Cannot find tick rate variable — modification unavailable")
            return False

        # Backup current value if not already done
        if self._tick_rate_backup is None:
            self._tick_rate_backup = self.process.read_memory(
                self._tick_rate_addr, 4
            )

        # Write new tick rate as a float
        try:
            from cheat_engine.memory_writer import MemoryWriter

            writer = MemoryWriter(self.process)

            # Try float first (most common), then int32
            if writer.write_float(self._tick_rate_addr, hz):
                self.current_hz = hz
                logger.info("Tick rate set to %.1f Hz (addr=0x%X)", hz, self._tick_rate_addr)
                return True

            # Fallback: write as integer (milliseconds per tick)
            ms_per_tick = int(1000.0 / hz)
            if writer.write_int32(self._tick_rate_addr, ms_per_tick):
                self.current_hz = hz
                logger.info(
                    "Tick rate set to %.1f Hz (%d ms/tick, addr=0x%X)",
                    hz,
                    ms_per_tick,
                    self._tick_rate_addr,
                )
                return True

        except Exception as exc:
            logger.error("set_tick_rate(%f) failed: %s", hz, exc)

        return False

    def reset_tick_rate(self) -> bool:
        """Restore the original tick rate.

        Returns:
            ``True`` if the original value was restored.
        """
        if self._tick_rate_addr is None or self._tick_rate_backup is None:
            return True  # Nothing to restore

        try:
            from cheat_engine.memory_writer import MemoryWriter

            writer = MemoryWriter(self.process)
            result = writer.write_bytes(self._tick_rate_addr, self._tick_rate_backup)
            if result:
                logger.info("Tick rate restored to original value")
                self.current_hz = None
            return result
        except Exception as exc:
            logger.error("reset_tick_rate failed: %s", exc)
            return False

    def _find_tick_rate_address(self) -> int | None:
        """Search for the tick rate variable in BYOND memory.

        Looks for common tick rate values (10.0, 20.0, 30.0) as floats
        or their millisecond equivalents as integers.

        Returns:
            Address of the tick rate variable, or ``None`` if not found.
        """
        if not _WINDOWS:
            return None

        # Search for float values 10.0, 20.0, 30.0, 40.0 in dreamseeker.exe
        for rate in self.DEFAULT_TICK_RATES:
            float_bytes = struct.pack("<f", rate)
            try:
                from memory.signature_scanner import SignatureScanner

                scanner = SignatureScanner(self.process)
                # Scan for the float pattern in .data / .rdata sections
                results = scanner.scan(float_bytes.hex(" "), module="dreamseeker.exe")
                for addr in results:
                    # Verify: read back and check
                    read_back = self.process.read_float(addr)
                    if read_back is not None and abs(read_back - rate) < 0.01:
                        logger.debug(
                            "Potential tick rate variable at 0x%X (value=%f)",
                            addr,
                            read_back,
                        )
                        # Return the first plausible match
                        return addr
            except Exception as exc:
                logger.debug("Tick rate scan for %f failed: %s", rate, exc)

        # Fallback: search for integer milliseconds (100 for 10Hz, 50 for 20Hz)
        for rate in self.DEFAULT_TICK_RATES:
            ms = int(1000.0 / rate)
            int_bytes = struct.pack("<i", ms)
            try:
                from memory.signature_scanner import SignatureScanner

                scanner = SignatureScanner(self.process)
                results = scanner.scan(int_bytes.hex(" "), module="dreamseeker.exe")
                for addr in results:
                    read_back = self.process.read_int32(addr)
                    if read_back == ms:
                        logger.debug(
                            "Potential tick rate (int) at 0x%X (value=%d ms)",
                            addr,
                            read_back,
                        )
                        return addr
            except Exception as exc:
                logger.debug("Tick rate int scan for %dms failed: %s", ms, exc)

        logger.warning("Tick rate variable not found in process memory")
        return None

    def __repr__(self) -> str:
        return f"TickRateModifier(hz={self.current_hz}, addr={self._tick_rate_addr})"
