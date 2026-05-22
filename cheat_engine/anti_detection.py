"""
anti_detection.py — Anti-cheat evasion and integrity check bypass for Dragon Universe.

Provides the :class:`AntiDetection` and :class:`IntegrityScanner` classes for
bypassing client-side integrity checks, debugger detection, timing-based
cheat detection, and memory checksum verification.

These techniques help the cheat engine avoid detection by game anti-cheat
systems that scan for known cheat signatures.

Example::
    scanner = ProcessScanner()
    scanner.auto_attach("dreamseeker.exe")

    ad = AntiDetection(scanner)
    ad.find_integrity_checks()       # catalog all checks
    count = ad.nop_integrity_checks()  # patch them out
    ad.bypass_debugger_check()       # hide from IsDebuggerPresent
    ad.bypass_timing_check()         # defeat timing analysis
"""

from __future__ import annotations

import ctypes
import logging
import struct
import sys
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

# ---------------------------------------------------------------------------
# Known integrity check signatures
# ---------------------------------------------------------------------------

# Signatures for common anti-cheat / integrity check patterns
_INTEGRITY_SIGNATURES: list[tuple[str, str, str, int, str]] = [
    # ---- Checksum / CRC routines ----
    (
        "crc32_loop",
        "8B ? ? 81 ? ? ? ? ? 33 ? 81 ? ? ? ? ?",
        "dreamseeker.exe",
        15,
        "CRC32 checksum loop",
    ),
    (
        "memory_cmp",
        "48 8B ? 48 3B ? 75 ? 48 8B ? 48 3B ? 74 ?",
        "dreamseeker.exe",
        14,
        "Memory comparison integrity check",
    ),
    (
        "hash_verify",
        "48 89 ? ? 48 89 ? ? 48 8B ? ? E8 ? ? ? ? 85 ? 75 ?",
        "byondcore.dll",
        16,
        "Hash verification call",
    ),
    # ---- Debugger detection ----
    (
        "isdebuggerpresent",
        "FF 15 ? ? ? ? 85 ? 74 ? ? ? ?",
        "dreamseeker.exe",
        8,
        "IsDebuggerPresent call",
    ),
    (
        "checkremoteDebugger",
        "48 8D ? ? ? ? ? FF 15 ? ? ? ? 85 ? 75 ?",
        "byondcore.dll",
        12,
        "CheckRemoteDebuggerPresent call",
    ),
    (
        "int3_trap",
        "CC ? ? ? ? ? ? ? ? ? ? ?",
        "dreamseeker.exe",
        1,
        "INT3 debug breakpoint trap",
    ),
    # ---- Timing checks ----
    (
        "rdtsc_check",
        "0F 31 48 C1 ? 20 48 ? ? 0F 31",
        "dreamseeker.exe",
        12,
        "RDTSC timing check (rdtsc instruction)",
    ),
    (
        "qpc_delta_check",
        "48 8B ? ? ? ? ? 48 2B ? ? 48 3B ? ? ? ? ? 7C ?",
        "dreamseeker.exe",
        16,
        "QueryPerformanceCounter delta check",
    ),
    (
        "tickcount_delta",
        "FF 15 ? ? ? ? 8B ? 2B ? 3B ? ? ? ? ? 7C ?",
        "dreamseeker.exe",
        14,
        "GetTickCount delta check",
    ),
    # ---- Process enumeration evasion ----
    (
        "enumprocesses",
        "FF 15 ? ? ? ? 85 ? 74 ? 48 8B ? ? 48 8B",
        "byondcore.dll",
        12,
        "EnumProcesses / process enumeration",
    ),
]


# ---------------------------------------------------------------------------
# IntegrityCheck dataclass
# ---------------------------------------------------------------------------


@dataclass
class _IntegrityCheck:
    """Internal: metadata about a found integrity check."""

    name: str
    address: int
    module: str
    check_type: str  # "checksum", "debugger", "timing", "enum"
    original_bytes: bytes
    nop_length: int
    description: str
    patched: bool = False


# ---------------------------------------------------------------------------
# AntiDetection
# ---------------------------------------------------------------------------


class AntiDetection:
    """Bypass client-side integrity checks and anti-cheat detection.

    Provides methods for finding and neutralizing common anti-cheat
    mechanisms: checksum routines, debugger detection, timing checks,
    and process enumeration.

    On non-Windows platforms all methods log a warning and return ``False``/0.

    Attributes:
        process: The attached :class:`ProcessScanner`.
        checks_found: List of discovered integrity checks.
        checks_patched: Count of checks that have been NOP'd.
    """

    def __init__(self, process: ProcessScanner) -> None:
        self.process: ProcessScanner = process
        self.checks_found: list[_IntegrityCheck] = []
        self.checks_patched: int = 0
        self._original_peb_being_debugged: int | None = None
        logger.info("AntiDetection initialized")

    # ── Discovery ──

    def find_integrity_checks(self) -> list[int]:
        """Scan for common integrity check patterns in the target process.

        Searches for checksum routines, debugger detection, timing checks,
        and process enumeration patterns.

        Returns:
            List of memory addresses where integrity checks were found.
        """
        if not _WINDOWS:
            return []

        addresses: list[int] = []

        for name, pattern, module, nop_len, description in _INTEGRITY_SIGNATURES:
            try:
                from memory.signature_scanner import Signature, SignatureScanner

                sig = Signature(
                    name=f"integrity_{name}",
                    pattern=pattern,
                    module=module,
                )
                scanner = SignatureScanner(self.process)
                found_addrs = scanner.scan(pattern, module=module, max_results=3)

                for addr in found_addrs:
                    original = self.process.read_memory(addr, nop_len) or b""

                    # Classify check type
                    check_type = self._classify_check(name)

                    check = _IntegrityCheck(
                        name=name,
                        address=addr,
                        module=module,
                        check_type=check_type,
                        original_bytes=original,
                        nop_length=nop_len,
                        description=description,
                    )
                    self.checks_found.append(check)
                    addresses.append(addr)

                    logger.info(
                        "Found %s check '%s' at 0x%X in %s (%s)",
                        check_type,
                        name,
                        addr,
                        module,
                        description,
                    )

            except Exception as exc:
                logger.debug("find_integrity_checks: '%s' error: %s", name, exc)

        logger.info(
            "Integrity scan complete: %d checks found", len(addresses)
        )
        return addresses

    # ── Bypass methods ──

    def nop_integrity_checks(self) -> int:
        """NOP out all found integrity checks.

        Iterates over :attr:`checks_found` and replaces each check's
        instructions with NOPs.

        Returns:
            Number of checks successfully patched.
        """
        if not _WINDOWS:
            return 0

        if not self.checks_found:
            logger.info("No integrity checks found — running discovery first")
            self.find_integrity_checks()

        patched = 0
        for check in self.checks_found:
            if check.patched:
                continue

            try:
                from cheat_engine.memory_writer import MemoryWriter

                writer = MemoryWriter(self.process)
                if writer.nop_instruction(check.address, check.nop_length):
                    check.patched = True
                    patched += 1
                    self.checks_patched += 1
                    logger.info(
                        "NOP'd %s check '%s' (%d bytes at 0x%X)",
                        check.check_type,
                        check.name,
                        check.nop_length,
                        check.address,
                    )
            except Exception as exc:
                logger.error(
                    "Failed to patch '%s' at 0x%X: %s",
                    check.name,
                    check.address,
                    exc,
                )

        logger.info("nop_integrity_checks: %d/%d patched", patched, len(self.checks_found))
        return patched

    def bypass_debugger_check(self) -> bool:
        """Bypass ``IsDebuggerPresent`` and similar debugger detection.

        Uses two techniques:
        1. Patch ``IsDebuggerPresent`` to always return 0.
        2. Patch the PEB ``BeingDebugged`` flag to 0.

        Returns:
            ``True`` if at least one bypass was applied.
        """
        if not _WINDOWS:
            return False

        results: list[bool] = []

        # Technique 1: Find and patch IsDebuggerPresent
        try:
            from memory.signature_scanner import Signature, SignatureScanner

            sig = Signature(
                name="IsDebuggerPresent",
                pattern="FF 15 ? ? ? ? 85 ? 74 ?",
                module="kernel32.dll",
            )
            scanner = SignatureScanner(self.process)
            addr = scanner.scan_unique(sig.pattern, module=sig.module)

            if addr:
                from cheat_engine.memory_writer import MemoryWriter

                writer = MemoryWriter(self.process)
                # Replace with: xor eax, eax; nop...
                # xor eax, eax = 31 C0 (2 bytes)
                # Then NOP the rest
                patch = b"\x31\xC0"  # xor eax, eax
                # Add NOPs to fill remaining bytes
                remaining = 8 - 2  # signature is ~8 bytes
                patch += b"\x90" * remaining

                if writer.write_bytes(addr, patch):
                    logger.info("Patched IsDebuggerPresent at 0x%X", addr)
                    results.append(True)
        except Exception as exc:
            logger.debug("bypass_debugger_check (patch): %s", exc)

        # Technique 2: Patch PEB BeingDebugged flag
        try:
            if self._patch_peb_being_debugged():
                results.append(True)
        except Exception as exc:
            logger.debug("bypass_debugger_check (PEB): %s", exc)

        # Technique 3: Patch CheckRemoteDebuggerPresent
        try:
            from memory.signature_scanner import Signature, SignatureScanner

            sig = Signature(
                name="CheckRemoteDebuggerPresent",
                pattern="48 8D ? ? ? ? ? FF 15 ? ? ? ? 85 ? 75 ?",
                module="kernel32.dll",
            )
            scanner = SignatureScanner(self.process)
            addr = scanner.scan_unique(sig.pattern, module=sig.module)

            if addr:
                from cheat_engine.memory_writer import MemoryWriter

                writer = MemoryWriter(self.process)
                if writer.nop_instruction(addr, 12):
                    logger.info("NOP'd CheckRemoteDebuggerPresent at 0x%X", addr)
                    results.append(True)
        except Exception as exc:
            logger.debug("bypass_debugger_check (remote): %s", exc)

        return any(results)

    def bypass_timing_check(self) -> bool:
        """Bypass timing-based cheat detection.

        Timing checks use ``rdtsc`` or ``QueryPerformanceCounter`` deltas
        to detect abnormal execution speed (e.g. from debuggers or speed
        hacks).  This method NOPs out the delta comparison instructions.

        Returns:
            ``True`` if any timing check was bypassed.
        """
        if not _WINDOWS:
            return False

        timing_checks = [c for c in self.checks_found if c.check_type == "timing"]
        if not timing_checks:
            # Run discovery if we haven't found any yet
            self.find_integrity_checks()
            timing_checks = [c for c in self.checks_found if c.check_type == "timing"]

        patched = 0
        for check in timing_checks:
            try:
                from cheat_engine.memory_writer import MemoryWriter

                writer = MemoryWriter(self.process)
                if writer.nop_instruction(check.address, check.nop_length):
                    check.patched = True
                    self.checks_patched += 1
                    patched += 1
                    logger.info(
                        "Bypassed timing check '%s' at 0x%X", check.name, check.address
                    )
            except Exception as exc:
                logger.error("Failed to bypass timing check '%s': %s", check.name, exc)

        # Also patch rdtsc to return constant values if found
        try:
            rdtsc_addrs = self._find_rdtsc_calls()
            for addr in rdtsc_addrs:
                from cheat_engine.memory_writer import MemoryWriter

                writer = MemoryWriter(self.process)
                # Replace rdtsc (0F 31) with mov rax, constant
                # mov rax, imm64 = 48 B8 XX XX XX XX XX XX XX XX (10 bytes)
                # But rdtsc is only 2 bytes, so use:
                # xor eax, eax; xor edx, edx = 31 C0 31 D2 (4 bytes)
                # Then NOP remaining if in a larger block
                if writer.patch_bytes(addr, b"\x0F\x31", b"\x31\xC0\x31\xD2"):
                    logger.info("Neutralized rdtsc at 0x%X", addr)
                    patched += 1
        except Exception as exc:
            logger.debug("bypass_timing_check (rdtsc): %s", exc)

        return patched > 0

    def hide_from_enum(self) -> bool:
        """Hide from process enumeration.

        Attempts to NOP out ``EnumProcesses`` / ``CreateToolhelp32Snapshot``
        calls that anti-cheat might use to scan for known cheat processes.

        Returns:
            ``True`` if any enumeration patch was applied.
        """
        if not _WINDOWS:
            return False

        enum_checks = [c for c in self.checks_found if c.check_type == "enum"]
        if not enum_checks:
            self.find_integrity_checks()
            enum_checks = [c for c in self.checks_found if c.check_type == "enum"]

        patched = 0
        for check in enum_checks:
            try:
                from cheat_engine.memory_writer import MemoryWriter

                writer = MemoryWriter(self.process)
                if writer.nop_instruction(check.address, check.nop_length):
                    check.patched = True
                    self.checks_patched += 1
                    patched += 1
                    logger.info(
                        "Hidden from enum '%s' at 0x%X", check.name, check.address
                    )
            except Exception as exc:
                logger.error("hide_from_enum '%s' failed: %s", check.name, exc)

        return patched > 0

    def spoof_memory_checksum(self, address: int, size: int) -> bool:
        """Spoof a memory checksum to match its expected value.

        Reads the current bytes at *address*, computes a simple checksum,
        and writes the expected checksum value if a corresponding
        checksum storage location is known.

        Args:
            address: Base address of the region being checksummed.
            size: Size of the region in bytes.

        Returns:
            ``True`` if the checksum was successfully spoofed.
        """
        if not _WINDOWS:
            return False

        # Read current region bytes
        current = self.process.read_memory(address, size)
        if current is None:
            logger.error("Cannot read region at 0x%X for checksum", address)
            return False

        # Compute simple XOR checksum (common in game anti-cheat)
        computed_xor = 0
        for b in current:
            computed_xor ^= b

        # Compute CRC32-like checksum
        computed_crc = self._simple_crc32(current)

        logger.debug(
            "Checksum for 0x%X (%d bytes): XOR=0x%04X, CRC=0x%08X",
            address,
            size,
            computed_xor & 0xFFFF,
            computed_crc,
        )

        # Try to find and update the stored checksum value
        # Look for the CRC32 value as int32 nearby
        crc_bytes = struct.pack("<I", computed_crc)
        try:
            from memory.signature_scanner import SignatureScanner

            scanner = SignatureScanner(self.process)
            results = scanner.scan_near(address, 0x10000, crc_bytes)

            for result_addr in results:
                from cheat_engine.memory_writer import MemoryWriter

                writer = MemoryWriter(self.process)
                if writer.write_uint32(result_addr, computed_crc):
                    logger.info(
                        "Spoofed checksum at 0x%X -> 0x%X", result_addr, computed_crc
                    )
                    return True
        except Exception as exc:
            logger.debug("spoof_memory_checksum scan: %s", exc)

        logger.warning("Could not find checksum storage location for 0x%X", address)
        return False

    # ── Status ──

    def get_status(self) -> dict[str, Any]:
        """Return anti-detection status.

        Returns:
            Dict with ``checks_found``, ``checks_patched``, ``by_type``.
        """
        by_type: dict[str, dict[str, int]] = {}
        for check in self.checks_found:
            t = check.check_type
            if t not in by_type:
                by_type[t] = {"found": 0, "patched": 0}
            by_type[t]["found"] += 1
            if check.patched:
                by_type[t]["patched"] += 1

        return {
            "checks_found": len(self.checks_found),
            "checks_patched": self.checks_patched,
            "by_type": by_type,
            "peb_patched": self._original_peb_being_debugged is not None,
        }

    # ── Internal helpers ──

    @staticmethod
    def _classify_check(name: str) -> str:
        """Classify a check by its name prefix.

        Args:
            name: The check signature name.

        Returns:
            One of ``"checksum"``, ``"debugger"``, ``"timing"``, ``"enum"``.
        """
        if any(kw in name for kw in ("crc", "hash", "cmp")):
            return "checksum"
        if any(kw in name for kw in ("debug", "int3")):
            return "debugger"
        if any(kw in name for kw in ("rdtsc", "qpc", "tickcount", "timing")):
            return "timing"
        if any(kw in name for kw in ("enum", "processes")):
            return "enum"
        return "unknown"

    def _patch_peb_being_debugged(self) -> bool:
        """Patch the PEB BeingDebugged flag in the target process.

        The PEB (Process Environment Block) at offset 0x2 has a byte
        ``BeingDebugged`` that is set to 1 when a debugger is attached.
        We patch it to 0.

        Returns:
            ``True`` if the patch was applied.
        """
        if not _WINDOWS or _kernel32 is None:
            return False

        try:
            # Read PEB address via NtQueryInformationProcess
            # ProcessBasicInformation = 0
            class PROCESS_BASIC_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("Reserved1", ctypes.c_void_p),
                    ("PebBaseAddress", ctypes.c_void_p),
                    ("Reserved2", ctypes.c_void_p * 2),
                    ("UniqueProcessId", ctypes.c_void_p),
                    ("Reserved3", ctypes.c_void_p),
                ]

            pbi = PROCESS_BASIC_INFORMATION()
            return_len = ctypes.c_ulong(0)

            ntdll = ctypes.windll.ntdll
            status = ntdll.NtQueryInformationProcess(
                self.process.process_handle,
                0,  # ProcessBasicInformation
                ctypes.byref(pbi),
                ctypes.sizeof(pbi),
                ctypes.byref(return_len),
            )

            if status != 0:
                logger.debug("NtQueryInformationProcess failed: 0x%X", status)
                return False

            peb_addr = pbi.PebBaseAddress
            if not peb_addr:
                return False

            # BeingDebugged is at PEB + 0x2
            being_debugged_addr = peb_addr + 0x2

            # Read current value
            current = self.process.read_memory(being_debugged_addr, 1)
            if current:
                self._original_peb_being_debugged = current[0]

            # Write 0
            from cheat_engine.memory_writer import MemoryWriter

            writer = MemoryWriter(self.process)
            if writer.write_uint8(being_debugged_addr, 0):
                logger.info("Patched PEB.BeingDebugged at 0x%X", being_debugged_addr)
                return True

        except Exception as exc:
            logger.debug("_patch_peb_being_debugged: %s", exc)

        return False

    def _find_rdtsc_calls(self) -> list[int]:
        """Find all rdtsc instruction locations in the target process.

        Returns:
            List of addresses containing the 0x0F31 (rdtsc) instruction.
        """
        if not _WINDOWS:
            return []

        try:
            from memory.signature_scanner import SignatureScanner

            scanner = SignatureScanner(self.process)
            return scanner.scan("0F 31", module="dreamseeker.exe", max_results=20)
        except Exception as exc:
            logger.debug("_find_rdtsc_calls: %s", exc)
            return []

    @staticmethod
    def _simple_crc32(data: bytes) -> int:
        """Compute a simple CRC32 checksum.

        Args:
            data: Bytes to checksum.

        Returns:
            32-bit CRC value.
        """
        crc = 0xFFFFFFFF
        for byte in data:
            crc ^= byte
            for _ in range(8):
                if crc & 1:
                    crc = (crc >> 1) ^ 0xEDB88320
                else:
                    crc >>= 1
        return crc ^ 0xFFFFFFFF

    def restore_all(self) -> None:
        """Restore all patched integrity checks.

        Writes the original bytes back for every check that was patched.
        """
        from cheat_engine.memory_writer import MemoryWriter

        writer = MemoryWriter(self.process)
        restored = 0

        for check in self.checks_found:
            if not check.patched:
                continue
            try:
                if writer.write_bytes(check.address, check.original_bytes):
                    check.patched = False
                    restored += 1
                    logger.debug("Restored '%s' at 0x%X", check.name, check.address)
            except Exception as exc:
                logger.error("Restore failed for '%s': %s", check.name, exc)

        self.checks_patched -= restored
        logger.info("AntiDetection: restored %d checks", restored)

    def __repr__(self) -> str:
        return (
            f"AntiDetection(found={len(self.checks_found)}, "
            f"patched={self.checks_patched})"
        )


# ---------------------------------------------------------------------------
# IntegrityScanner
# ---------------------------------------------------------------------------


class IntegrityScanner:
    """Scan for and catalog integrity check routines.

    Provides detailed analysis of anti-cheat mechanisms found in the
    target process, including checksum algorithms, debugger traps, and
    timing analysis routines.

    Attributes:
        process: The attached :class:`ProcessScanner`.
    """

    def __init__(self, process: ProcessScanner) -> None:
        self.process: ProcessScanner = process
        logger.info("IntegrityScanner initialized")

    def scan_for_checksums(self) -> list[dict[str, Any]]:
        """Find memory checksum/CRC routines.

        Scans for common checksum algorithm patterns: CRC32 loops,
        XOR checksums, additive checksums, and comparison routines.

        Returns:
            List of dicts with ``name``, ``address``, ``module``, ``type``.
        """
        if not _WINDOWS:
            return []

        results: list[dict[str, Any]] = []

        # CRC32 polynomial (0xEDB88320) reference patterns
        crc_patterns: list[tuple[str, str, str]] = [
            ("crc32_ref", "81 ? ? ? ? ? 33", "dreamseeker.exe"),
            ("crc32_table", "48 8D ? ? ? ? ? 8B ? ? 48 8B", "byondcore.dll"),
            ("xor_checksum", "33 ? 48 83 ? 01 75", "dreamseeker.exe"),
            ("add_checksum", "48 03 ? 48 83 ? 01 75", "dreamseeker.exe"),
        ]

        for name, pattern, module in crc_patterns:
            try:
                from memory.signature_scanner import Signature, SignatureScanner

                sig = Signature(name=name, pattern=pattern, module=module)
                scanner = SignatureScanner(self.process)
                addrs = scanner.scan(pattern, module=module, max_results=3)

                for addr in addrs:
                    results.append(
                        {
                            "name": name,
                            "address": addr,
                            "module": module,
                            "type": "crc32" if "crc" in name else "xor" if "xor" in name else "additive",
                        }
                    )
            except Exception as exc:
                logger.debug("scan_for_checksums '%s': %s", name, exc)

        logger.info("Found %d checksum routines", len(results))
        return results

    def scan_for_debugger_checks(self) -> list[int]:
        """Find ``IsDebuggerPresent`` calls, ``int3`` traps, etc.

        Returns:
            List of addresses of debugger detection routines.
        """
        if not _WINDOWS:
            return []

        found: list[int] = []

        debugger_patterns: list[tuple[str, str, str]] = [
            ("isdebuggerpresent", "FF 15 ? ? ? ? 85 ? 74 ?", "kernel32.dll"),
            ("int3", "CC", "dreamseeker.exe"),
            ("int1", "F1", "dreamseeker.exe"),
            ("icebp", "F1", "dreamseeker.exe"),
            ("debugregister_check", "0F 20 ? 48 85", "dreamseeker.exe"),
        ]

        for name, pattern, module in debugger_patterns:
            try:
                from memory.signature_scanner import SignatureScanner

                scanner = SignatureScanner(self.process)
                addrs = scanner.scan(pattern, module=module, max_results=5)
                found.extend(addrs)
            except Exception as exc:
                logger.debug("scan_for_debugger_checks '%s': %s", name, exc)

        # Remove duplicates while preserving order
        seen = set()
        unique = []
        for addr in found:
            if addr not in seen:
                seen.add(addr)
                unique.append(addr)

        logger.info("Found %d debugger check locations", len(unique))
        return unique

    def scan_for_timing_checks(self) -> list[dict[str, Any]]:
        """Find ``rdtsc``, ``QueryPerformanceCounter`` based checks.

        Returns:
            List of dicts with ``name``, ``address``, ``module``, ``mechanism``.
        """
        if not _WINDOWS:
            return []

        results: list[dict[str, Any]] = []

        timing_patterns: list[tuple[str, str, str, str]] = [
            ("rdtsc_direct", "0F 31", "dreamseeker.exe", "rdtsc"),
            ("rdtscp", "0F 01 F9", "dreamseeker.exe", "rdtscp"),
            ("qpc_call", "FF 15 ? ? ? ? 48 8B ? ? ? 48 2B", "kernel32.dll", "QueryPerformanceCounter"),
            ("tickcount_call", "FF 15 ? ? ? ? 8B ? 2B", "kernel32.dll", "GetTickCount"),
            ("timegettime_call", "FF 15 ? ? ? ? 8B ? 2B", "winmm.dll", "timeGetTime"),
            ("rdtsc_diff", "0F 31 48 C1 ? 20 48 ? ? 0F 31 48 C1", "dreamseeker.exe", "rdtsc_diff"),
        ]

        for name, pattern, module, mechanism in timing_patterns:
            try:
                from memory.signature_scanner import SignatureScanner

                scanner = SignatureScanner(self.process)
                addrs = scanner.scan(pattern, module=module, max_results=5)

                for addr in addrs:
                    results.append(
                        {
                            "name": name,
                            "address": addr,
                            "module": module,
                            "mechanism": mechanism,
                        }
                    )
            except Exception as exc:
                logger.debug("scan_for_timing_checks '%s': %s", name, exc)

        logger.info("Found %d timing check locations", len(results))
        return results

    def analyze_checksum_algorithm(self, address: int) -> dict[str, Any] | None:
        """Attempt to identify the checksum algorithm at *address*.

        Reads bytes around the address and attempts to identify whether
        it's a CRC32, simple XOR, additive, or other checksum type.

        Args:
            address: Address of the checksum routine.

        Returns:
            Dict with ``algorithm``, ``confidence``, ``context_bytes``,
            or ``None`` if analysis failed.
        """
        if not _WINDOWS:
            return None

        context = self.process.read_memory(address - 16, 48)
        if context is None:
            return None

        # Heuristic analysis
        algorithm = "unknown"
        confidence = 0.0

        ctx_hex = context.hex()

        # Check for CRC32 polynomial reference
        if "20b883ed" in ctx_hex or "edb88320" in ctx_hex:
            algorithm = "CRC32"
            confidence = 0.9
        # Check for XOR patterns
        elif b"\x33" in context:
            algorithm = "XOR"
            confidence = 0.6
        # Check for additive patterns
        elif b"\x03" in context:
            algorithm = "additive"
            confidence = 0.5

        return {
            "algorithm": algorithm,
            "confidence": confidence,
            "address": address,
            "context_bytes": context.hex(" "),
        }

    def get_full_report(self) -> dict[str, Any]:
        """Generate a comprehensive integrity check report.

        Returns:
            Dict with all scan results and analysis.
        """
        return {
            "timestamp": time.time(),
            "checksum_routines": self.scan_for_checksums(),
            "debugger_checks": self.scan_for_debugger_checks(),
            "timing_checks": self.scan_for_timing_checks(),
        }

    def __repr__(self) -> str:
        return f"IntegrityScanner(process={self.process!r})"
