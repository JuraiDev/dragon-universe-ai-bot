"""
signature_scanner.py — AOB (Array of Bytes) signature scanning for DU AI Bot V3.

BYOND/Dream Seeker loads at different base addresses each restart, so hardcoded
addresses break.  Instead we scan for *byte patterns* (signatures) that are
stable across restarts.  A pattern like ``"48 8B 05 ? ? ? ? 89"`` uses ``?`` as
wildcards for bytes that change at runtime (e.g. pointers, displacements).

Example::
    sig = Signature("player_health_ptr", "48 8B 05 ? ? ? ? 8B 88", module="dreamseeker.exe")
    scanner = SignatureScanner(process)
    addr = scanner.find_signature(sig)
"""

from __future__ import annotations

import logging
import struct
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from memory.process_scanner import ProcessScanner

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_pattern(pattern: str | bytes) -> list[int | None]:
    """Parse a hex string pattern into a list of byte values / wildcards.

    Supports formats::
        "48 8B ? ? ? ? 89"       # spaces + ? wildcards
        "48 8B ?? ?? ?? ?? 89"   # no-space ? wildcards
        b"\x48\x8b\x00\x89"       # raw bytes (no wildcards)

    Returns:
        List where each element is an ``int`` (0-255) or ``None`` (wildcard).
    """
    if isinstance(pattern, bytes):
        return [b if isinstance(b, int) else ord(b) for b in pattern]

    # Normalize: strip, upper, collapse spaces
    cleaned = pattern.strip().upper()
    if not cleaned:
        return []

    # Detect format: spaced hex vs compact
    tokens: list[str] = []
    if " " in cleaned:
        tokens = cleaned.split()
    else:
        # Compact: "488B??????89" — split into pairs
        for i in range(0, len(cleaned), 2):
            chunk = cleaned[i : i + 2]
            if chunk == "?" or chunk == "??":
                tokens.append("?")
            elif len(chunk) == 2:
                tokens.append(chunk)
            elif chunk == "?" and len(cleaned) % 2 == 1 and i == len(cleaned) - 1:
                tokens.append("?")

    result: list[int | None] = []
    for tok in tokens:
        if tok in ("?", "??", "*"):
            result.append(None)
        else:
            try:
                result.append(int(tok, 16))
            except ValueError as exc:
                raise ValueError(f"Invalid hex token '{tok}' in pattern '{pattern}'") from exc
    return result


def _pattern_to_mask(pattern: str | bytes) -> tuple[bytes, bytes]:
    """Convert a pattern into (needle_bytes, mask_bytes) for fast searching.

    mask bytes are 0xFF for fixed bytes, 0x00 for wildcards.
    """
    parsed = _parse_pattern(pattern)
    needle = bytearray()
    mask = bytearray()
    for b in parsed:
        if b is None:
            needle.append(0)
            mask.append(0)
        else:
            needle.append(b)
            mask.append(0xFF)
    return bytes(needle), bytes(mask)


def _boyer_moore_horspool(
    haystack: bytearray, needle: bytes, mask: bytes
) -> list[int]:
    """Boyer-Moore-Horspool scan with byte mask support.

    Args:
        haystack: Mutable view of memory region.
        needle: Expected byte sequence (wildcards zeroed).
        mask: 0xFF where needle byte must match, 0x00 where wildcard.

    Returns:
        List of offset indices where the pattern matches.
    """
    n = len(needle)
    if n == 0:
        return []

    # Build skip table from fixed (non-wildcard) bytes only
    skip: dict[int, int] = {}
    for i in range(n - 1):
        if mask[i] == 0xFF:
            skip[needle[i]] = n - 1 - i

    matches: list[int] = []
    i = 0
    hlen = len(haystack)
    while i <= hlen - n:
        j = n - 1
        while j >= 0:
            actual = haystack[i + j]
            expected = needle[j]
            m = mask[j]
            if m == 0xFF and actual != expected:
                break
            j -= 1
        if j < 0:
            matches.append(i)
            i += 1
            continue

        # Skip
        bad_byte = haystack[i + n - 1]
        i += skip.get(bad_byte, n)

    return matches


def _naive_scan(
    haystack: bytearray, needle: bytes, mask: bytes
) -> list[int]:
    """Simple O(n*m) scan — used as fallback for tiny regions."""
    n = len(needle)
    hlen = len(haystack)
    matches: list[int] = []
    for i in range(hlen - n + 1):
        matched = True
        for j in range(n):
            if mask[j] == 0xFF and haystack[i + j] != needle[j]:
                matched = False
                break
        if matched:
            matches.append(i)
    return matches


# ---------------------------------------------------------------------------
# Signature dataclass
# ---------------------------------------------------------------------------


@dataclass
class Signature:
    """A named byte-pattern signature for scanning process memory.

    Attributes:
        name: Human-readable identifier.
        pattern: Hex string pattern (e.g. ``"48 8B ? ? ? ? 89"``).
        module: Optional module name to restrict scan to (e.g.
            ``"dreamseeker.exe"`` or ``"byondcore.dll"``).
        offset: Additional offset added to every match address.
        rip_relative: If ``True``, resolve RIP-relative addressing from the
            match address (x86_64 common pattern).
        rip_instruction_size: Total instruction size for RIP-relative calc.
        description: Human-readable description of what this signature finds.
    """

    name: str
    pattern: str
    module: str | None = None
    offset: int = 0
    rip_relative: bool = False
    rip_instruction_size: int = 7
    description: str = ""

    def __post_init__(self) -> None:
        # Validate pattern can be parsed
        _parse_pattern(self.pattern)

    @property
    def pattern_bytes(self) -> list[int | None]:
        """Parsed pattern as list of int/None."""
        return _parse_pattern(self.pattern)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "pattern": self.pattern,
            "module": self.module,
            "offset": self.offset,
            "rip_relative": self.rip_relative,
            "rip_instruction_size": self.rip_instruction_size,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Signature:
        known = {f.name for f in cls.__dataclass_fields__.values()}
        kwargs = {k: v for k, v in data.items() if k in known}
        return cls(**kwargs)

    def __repr__(self) -> str:
        mod = f", module={self.module!r}" if self.module else ""
        return f"Signature({self.name!r}, {self.pattern[:30]!r}{mod})"


# ---------------------------------------------------------------------------
# SignatureScanner
# ---------------------------------------------------------------------------


class SignatureScanner:
    """Scan process memory for byte-pattern signatures.

    Wraps a :class:`ProcessScanner` and provides efficient AOB scanning
    across readable memory regions.  Supports both full-process scans and
    targeted module / region scans.
    """

    def __init__(self, process: ProcessScanner) -> None:
        self.process = process
        self._region_cache: list[dict[str, Any]] | None = None
        self._cache_timestamp: int = 0
        logger.info("SignatureScanner initialized (process=%s)", process)

    # ── Core scan methods ──

    def scan(
        self,
        pattern: str | bytes,
        module: str | None = None,
        max_results: int = 0,
    ) -> list[int]:
        """Scan readable memory for *pattern*.

        Args:
            pattern: Hex string (``"48 8B ? ? ? ? 89"``) or raw ``bytes``.
            module: If given, restrict scan to this module's memory region.
            max_results: Stop after finding this many results (0 = unlimited).

        Returns:
            List of absolute memory addresses where the pattern matched.
        """
        needle, mask = _pattern_to_mask(pattern)
        if not needle:
            logger.warning("scan: empty pattern")
            return []

        # Determine scan range
        if module:
            module_base = self.process.get_module_base(module)
            if module_base is None:
                logger.error("scan: module '%s' not found", module)
                return []
            module_info = None
            for mod in self.process.list_modules():
                if mod["name"].lower() == module.lower():
                    module_info = mod
                    break
            if module_info is None:
                logger.error("scan: module '%s' info unavailable", module)
                return []
            regions = [
                {
                    "base": module_info["base"],
                    "size": module_info["size"],
                    "protect": PAGE_EXECUTE_READWRITE,
                }
            ]
        else:
            regions = self._get_regions()

        results: list[int] = []
        for region in regions:
            base = region["base"]
            size = region["size"]
            if size == 0:
                continue

            haystack = self.process.read_region_to_buffer(base, size)
            if haystack is None:
                continue

            # Choose scan strategy based on size
            if len(haystack) < 4096 or len(needle) < 4:
                offsets = _naive_scan(haystack, needle, mask)
            else:
                offsets = _boyer_moore_horspool(haystack, needle, mask)

            for off in offsets:
                results.append(base + off)
                if max_results > 0 and len(results) >= max_results:
                    return results

        logger.debug(
            "scan('%s...'): found %d matches in %d regions",
            str(pattern)[:30],
            len(results),
            len(regions),
        )
        return results

    def scan_unique(
        self, pattern: str | bytes, module: str | None = None
    ) -> int | None:
        """Scan and expect exactly **one** match.

        Returns:
            The single matching address, or ``None`` if zero or multiple.
        """
        results = self.scan(pattern, module=module, max_results=2)
        if len(results) == 1:
            return results[0]
        if len(results) == 0:
            logger.warning("scan_unique: no match for pattern '%s...'", str(pattern)[:30])
        else:
            logger.warning(
                "scan_unique: expected 1 match, got %d for pattern '%s...'",
                len(results),
                str(pattern)[:30],
            )
        return None

    def scan_region(
        self, start: int, size: int, pattern: str | bytes
    ) -> list[int]:
        """Scan a specific memory region [start, start+size).

        Args:
            start: Region base address.
            size: Region size in bytes.
            pattern: Hex string or raw bytes.

        Returns:
            List of absolute matching addresses.
        """
        needle, mask = _pattern_to_mask(pattern)
        if not needle:
            return []

        haystack = self.process.read_region_to_buffer(start, size)
        if haystack is None:
            return []

        if len(haystack) < 4096 or len(needle) < 4:
            offsets = _naive_scan(haystack, needle, mask)
        else:
            offsets = _boyer_moore_horspool(haystack, needle, mask)

        return [start + off for off in offsets]

    def find_signature(self, sig: Signature) -> int | None:
        """Find a single address using a :class:`Signature` definition.

        Handles module restriction, offset addition, and RIP-relative
        resolution automatically.
        """
        addr = self.scan_unique(sig.pattern, module=sig.module)
        if addr is None:
            return None

        addr = addr + sig.offset

        if sig.rip_relative:
            addr = self.resolve_rip_relative(addr, sig.rip_instruction_size)

        logger.info(
            "Signature '%s' resolved to 0x%X (RIP=%s)",
            sig.name,
            addr,
            sig.rip_relative,
        )
        return addr

    def find_signatures(self, signatures: list[Signature]) -> dict[str, int | None]:
        """Resolve multiple signatures.

        Returns:
            Dict mapping signature name -> address (or ``None``).
        """
        return {sig.name: self.find_signature(sig) for sig in signatures}

    # ── RIP-relative resolution (x86_64) ──

    def resolve_rip_relative(self, address: int, instruction_size: int = 7) -> int | None:
        """Resolve RIP-relative addressing.

        Common x86_64 pattern::
            48 8B 05 XX XX XX XX    mov rax, [rip+0xXXXXXXXX]

        The displacement is encoded in the instruction bytes.  This method
        reads the displacement and computes::
            final = address + instruction_size + displacement

        Args:
            address: Address of the **first byte** of the instruction.
            instruction_size: Total bytes of the instruction (default 7 for
                the common ``mov reg, [rip+disp32]`` pattern).

        Returns:
            The resolved absolute address, or ``None`` on failure.
        """
        # For the standard pattern, displacement starts at byte 3
        return self.resolve_displacement(address, offset_pos=3, instruction_size=instruction_size)

    def resolve_displacement(
        self, address: int, offset_pos: int, instruction_size: int
    ) -> int | None:
        """Resolve a displacement from instruction bytes.

        Reads a 32-bit signed displacement at ``address + offset_pos`` and
        computes::
            final = address + instruction_size + displacement

        Args:
            address: Instruction start address.
            offset_pos: Byte offset within the instruction where disp32 starts.
            instruction_size: Total instruction length in bytes.

        Returns:
            Resolved absolute target address, or ``None``.
        """
        disp_addr = address + offset_pos
        raw = self.process.read_memory(disp_addr, 4)
        if raw is None or len(raw) < 4:
            logger.debug(
                "resolve_displacement: failed to read 4 bytes at 0x%X", disp_addr
            )
            return None

        displacement = struct.unpack("<i", raw)[0]
        final = address + instruction_size + displacement
        logger.debug(
            "RIP relative: 0x%X + %d + %d = 0x%X",
            address,
            instruction_size,
            displacement,
            final,
        )
        return final

    # ── Pattern validation / info ──

    @staticmethod
    def validate_pattern(pattern: str | bytes) -> tuple[int, int]:
        """Validate a pattern and return (total_bytes, wildcard_count).

        Raises:
            ValueError: If the pattern is malformed.
        """
        parsed = _parse_pattern(pattern)
        total = len(parsed)
        wildcards = sum(1 for p in parsed if p is None)
        if total == 0:
            raise ValueError("Pattern is empty")
        if wildcards == total:
            raise ValueError("Pattern is all wildcards")
        return total, wildcards

    def get_pattern_info(self, pattern: str | bytes) -> dict[str, Any]:
        """Return metadata about a pattern."""
        parsed = _parse_pattern(pattern)
        fixed = [p for p in parsed if p is not None]
        return {
            "length": len(parsed),
            "fixed_bytes": len(fixed),
            "wildcards": len(parsed) - len(fixed),
            "fixed_ratio": len(fixed) / len(parsed) if parsed else 0,
            "hex_preview": " ".join(f"{p:02X}" if p is not None else "??" for p in parsed[:16]),
        }

    # ── Internal ──

    def _get_regions(self) -> list[dict[str, Any]]:
        """Get (cached) readable memory regions."""
        if self._region_cache is None:
            self._region_cache = self.process.get_memory_regions(only_readable=True)
        return self._region_cache

    def invalidate_cache(self) -> None:
        """Clear the memory region cache.  Call after process layout changes."""
        self._region_cache = None
        logger.debug("SignatureScanner region cache invalidated")

    # ── Batch / convenience ──

    def scan_all_modules(
        self, pattern: str | bytes
    ) -> dict[str, list[int]]:
        """Scan every loaded module individually and report per-module hits.

        Returns:
            Dict mapping module name -> list of matching addresses.
        """
        results: dict[str, list[int]] = {}
        for mod in self.process.list_modules():
            hits = self.scan_region(mod["base"], mod["size"], pattern)
            if hits:
                results[mod["name"]] = hits
        return results

    def scan_near(
        self, center: int, radius: int, pattern: str | bytes
    ) -> list[int]:
        """Scan memory near a known address (center +/- radius).

        Useful for finding related values once one is known.
        """
        start = max(0, center - radius)
        size = radius * 2
        return self.scan_region(start, size, pattern)

    def dump_matches(
        self,
        pattern: str | bytes,
        module: str | None = None,
        context: int = 16,
    ) -> list[dict[str, Any]]:
        """Find matches and return context bytes around each hit.

        Returns:
            List of dicts with ``address``, ``bytes``, ``ascii`` keys.
        """
        addrs = self.scan(pattern, module=module)
        results: list[dict[str, Any]] = []
        for addr in addrs:
            raw = self.process.read_memory(addr - context, context * 2 + len(_parse_pattern(pattern)))
            if raw is None:
                continue
            results.append(
                {
                    "address": addr,
                    "bytes": raw.hex(" "),
                    "ascii": "".join(chr(b) if 32 <= b < 127 else "." for b in raw),
                }
            )
        return results

    def __repr__(self) -> str:
        return f"SignatureScanner(process={self.process!r})"


# ---------------------------------------------------------------------------
# Pre-defined Dragon Universe signatures
# ---------------------------------------------------------------------------
#
# These are ESTIMATED patterns.  Real patterns must be extracted via reverse
# engineering of the dreamseeker.exe / byondcore.dll binaries.  Use the
# find_offsets.py tool to discover them dynamically.
# ---------------------------------------------------------------------------

# Common BYOND runtime signatures — these point to internal globals that
# reference player state structures.

BYOND_SIGNATURES: list[Signature] = [
    # mov rax, [rip+disp32] referencing the client / mob list
    Signature(
        name="client_list_ptr",
        pattern="48 8B 05 ? ? ? ? 48 8B 0C C0",
        module="byondcore.dll",
        rip_relative=True,
        rip_instruction_size=7,
        description="Pointer to the connected client list",
    ),
    # mov rcx, [rip+disp32] referencing the global world / mob controller
    Signature(
        name="world_controller_ptr",
        pattern="48 8B 0D ? ? ? ? E8 ? ? ? ? 48 8B D8",
        module="byondcore.dll",
        offset=0,
        rip_relative=True,
        rip_instruction_size=7,
        description="BYOND world controller structure",
    ),
    # Health value access pattern — often an integer compare or load
    Signature(
        name="health_access",
        pattern="8B 88 ? ? ? ? 3B ? ? ? ? ? 7C ?",
        module="dreamseeker.exe",
        offset=0,
        description="Health value load/compare instruction",
    ),
    # Ki/Energy value access pattern
    Signature(
        name="ki_access",
        pattern="8B 90 ? ? ? ? 2B ? ? ? ? ? 89",
        module="dreamseeker.exe",
        offset=0,
        description="Ki/Energy value load instruction",
    ),
    # Battle Power — 64-bit value load
    Signature(
        name="bp_access",
        pattern="48 8B 88 ? ? ? ? 48 89",
        module="dreamseeker.exe",
        offset=0,
        description="Battle Power 64-bit load instruction",
    ),
    # String reference pattern — often used for race names, area names
    Signature(
        name="string_table_access",
        pattern="48 8D 05 ? ? ? ? 48 89 44 24",
        module="byondcore.dll",
        rip_relative=True,
        rip_instruction_size=7,
        description="String table / constant pool access",
    ),
    # Floating-point stat access (training multiplier, distance)
    Signature(
        name="float_stat_access",
        pattern="F3 0F 10 88 ? ? ? ? F3 0F",
        module="dreamseeker.exe",
        offset=0,
        description="Floating-point stat load (SSE instruction)",
    ),
    # Flying / state flag check
    Signature(
        name="flying_flag_check",
        pattern="0F B6 88 ? ? ? ? 84 C9 74",
        module="dreamseeker.exe",
        offset=0,
        description="Flying boolean flag check",
    ),
    # Mob / player structure base — common constructor or vtable reference
    Signature(
        name="player_mob_vtable",
        pattern="48 89 01 48 8D 05 ? ? ? ? 48 89 41",
        module="byondcore.dll",
        rip_relative=True,
        rip_instruction_size=7,
        description="Player mob vtable / typeinfo pointer",
    ),
]


def create_default_signatures() -> list[Signature]:
    """Return a fresh copy of all pre-defined BYOND/Dragon Universe signatures."""
    from copy import deepcopy

    return deepcopy(BYOND_SIGNATURES)


# Need these for type annotations / forward refs
PAGE_EXECUTE_READWRITE = 0x40
