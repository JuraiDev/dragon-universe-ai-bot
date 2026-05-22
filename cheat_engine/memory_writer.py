"""
memory_writer.py — Core memory writing functionality for Dragon Universe cheat engine.

Provides the :class:`MemoryWriter` and :class:`MemoryPatcher` classes for writing
typed values, raw bytes, NOP-ing instructions, and patching pointer chains in
BYOND Dream Seeker process memory.

All writes go through ``ctypes.windll.kernel32.WriteProcessMemory`` with
``VirtualProtectEx`` used to temporarily escalate page protection.  Every
modification is backed up so it can be restored later.

Example::
    scanner = ProcessScanner()
    scanner.auto_attach("dreamseeker.exe")

    writer = MemoryWriter(scanner)
    writer.write_int32(0x7FFF12340000, 9999)   # set health
    writer.nop_instruction(0x7FFF12345000, 5)  # bypass a check

    patcher = MemoryPatcher(writer, extractor)
    patcher.god_mode()          # max health + ki
    patcher.set_bp(9_999_999)   # set Battle Power

    writer.restore_all()        # undo everything
"""

from __future__ import annotations

import ctypes
import logging
import struct
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from memory.pointer_chain import PointerChain
    from memory.process_scanner import ProcessScanner
    from memory.state_extractor import StateExtractor

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Platform guard
# ---------------------------------------------------------------------------
_WINDOWS: bool = sys.platform == "win32"

if _WINDOWS:
    from ctypes import wintypes

    _kernel32 = ctypes.windll.kernel32
else:
    _kernel32 = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# Windows constants (mirrored from process_scanner for self-containment)
# ---------------------------------------------------------------------------
PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_WRITE = 0x0020

PAGE_NOACCESS = 0x01
PAGE_READONLY = 0x02
PAGE_READWRITE = 0x04
PAGE_WRITECOPY = 0x08
PAGE_EXECUTE = 0x10
PAGE_EXECUTE_READ = 0x20
PAGE_EXECUTE_READWRITE = 0x40
PAGE_EXECUTE_WRITECOPY = 0x80
PAGE_GUARD = 0x100

MEM_COMMIT = 0x1000

_WRITABLE_PROTECTIONS: frozenset[int] = frozenset(
    {
        PAGE_READWRITE,
        PAGE_EXECUTE_READWRITE,
        PAGE_WRITECOPY,
        PAGE_EXECUTE_WRITECOPY,
    }
)


# ---------------------------------------------------------------------------
# Backup entry dataclass
# ---------------------------------------------------------------------------


@dataclass
class _BackupEntry:
    """Internal: stores original bytes for a modified memory region.

    Attributes:
        address: Start address of the backed-up region.
        original: Original byte values before modification.
        old_protect: Original page protection flags.
        timestamp: When the backup was created (monotonic).
    """

    address: int
    original: bytes
    old_protect: int
    timestamp: float = field(default_factory=time.monotonic)


# ---------------------------------------------------------------------------
# MemoryWriter
# ---------------------------------------------------------------------------


class MemoryWriter:
    """Write values to game process memory.  The core cheating functionality.

    Wraps a :class:`ProcessScanner` and adds **write** capabilities on top of
    the existing read API.  Every write automatically:

    1. Backs up the original bytes (for restoration).
    2. Uses ``VirtualProtectEx`` to escalate protection to READWRITE if needed.
    3. Writes the new value via ``WriteProcessMemory``.
    4. Restores the original page protection.

    On non-Windows platforms all methods log a warning and return ``False``.

    Attributes:
        process: The attached :class:`ProcessScanner`.
        backup: Dict mapping address -> :class:`_BackupEntry` of original values.
    """

    def __init__(self, process: ProcessScanner) -> None:
        self.process: ProcessScanner = process
        self.backup: dict[int, _BackupEntry] = {}
        self._lock: threading.RLock = threading.RLock()
        logger.info("MemoryWriter initialized (process=%s)", process)

    # ── Internal helpers ──

    def _ensure_write_access(self) -> bool:
        """Check that the process handle has VM_WRITE + VM_OPERATION rights.

        The handle opened by ProcessScanner.open_process already requests
        PROCESS_VM_OPERATION, but we need to verify it is still valid.

        Returns:
            ``True`` if the handle is ready for writing.
        """
        if not _WINDOWS or _kernel32 is None:
            return False
        if self.process.process_handle is None:
            logger.warning("MemoryWriter: no process handle open")
            return False
        return True

    def _virtual_protect(
        self, address: int, size: int, new_protect: int
    ) -> int | None:
        """Change memory protection for a region.  Returns old protection or None.

        Args:
            address: Base address of the region.
            size: Size in bytes.
            new_protect: New protection flags (e.g. PAGE_EXECUTE_READWRITE).

        Returns:
            The old protection value, or ``None`` on failure.
        """
        if not self._ensure_write_access():
            return None

        old_protect = ctypes.c_ulong(0)
        success = _kernel32.VirtualProtectEx(  # type: ignore[union-attr]
            self.process.process_handle,
            ctypes.c_void_p(address),
            ctypes.c_size_t(size),
            ctypes.c_ulong(new_protect),
            ctypes.byref(old_protect),
        )
        if not success:
            err = ctypes.get_last_error()
            logger.error(
                "VirtualProtectEx(0x%X, %d, 0x%X) failed: error=%d",
                address,
                size,
                new_protect,
                err,
            )
            return None

        return old_protect.value

    def _write_raw(self, address: int, data: bytes) -> bool:
        """Low-level raw byte write (no backup, no protection change).

        Args:
            address: Destination address.
            data: Raw bytes to write.

        Returns:
            ``True`` on success.
        """
        if not self._ensure_write_access():
            return False
        if address == 0:
            logger.warning("_write_raw: refusing to write to NULL")
            return False

        size = len(data)
        buf = ctypes.create_string_buffer(data)
        bytes_written = ctypes.c_size_t(0)

        success = _kernel32.WriteProcessMemory(  # type: ignore[union-attr]
            self.process.process_handle,
            ctypes.c_void_p(address),
            buf,
            size,
            ctypes.byref(bytes_written),
        )
        if not success:
            err = ctypes.get_last_error()
            logger.error(
                "WriteProcessMemory(0x%X, %d bytes) failed: error=%d",
                address,
                size,
                err,
            )
            return False

        if bytes_written.value != size:
            logger.warning(
                "WriteProcessMemory partial write: %d/%d bytes at 0x%X",
                bytes_written.value,
                size,
                address,
            )
            return False

        return True

    def _backup_and_write(
        self, address: int, data: bytes, force_backup: bool = True
    ) -> bool:
        """Backup original bytes, escalate protection, write data, restore protection.

        This is the core write pipeline used by all public write methods.

        Args:
            address: Destination address.
            data: Raw bytes to write.
            force_backup: If ``True``, always read+backup before writing.
                If ``False``, skip backup if one already exists for this address.

        Returns:
            ``True`` on success (backup + write + protection restore).
        """
        if not _WINDOWS or _kernel32 is None:
            logger.warning("MemoryWriter: not on Windows, write skipped")
            return False

        with self._lock:
            size = len(data)

            # Step 1: Backup original bytes (if not already backed up)
            if force_backup or address not in self.backup:
                original = self.process.read_memory(address, size)
                if original is None:
                    logger.error(
                        "Cannot backup region at 0x%X (%d bytes) — unreadable",
                        address,
                        size,
                    )
                    # Attempt write anyway — the region might be executable
                    # but not readable (rare).  Caller accepts the risk.
                    original = b""

                # Store backup (overwrite any existing backup for this exact address)
                self.backup[address] = _BackupEntry(
                    address=address,
                    original=original,
                    old_protect=0,  # filled in after VirtualProtect
                )

            # Step 2: Escalate page protection to READWRITE
            old_protect = self._virtual_protect(
                address, size, PAGE_EXECUTE_READWRITE
            )
            if old_protect is None:
                logger.error(
                    "Cannot escalate protection at 0x%X — write aborted", address
                )
                return False

            # Update backup entry with the real old protection
            self.backup[address].old_protect = old_protect

            # Step 3: Write the data
            if not self._write_raw(address, data):
                # Attempt to restore protection even on write failure
                self._virtual_protect(address, size, old_protect)
                return False

            # Step 4: Restore original page protection
            restored = self._virtual_protect(address, size, old_protect)
            if restored is None:
                logger.warning(
                    "Failed to restore original protection at 0x%X", address
                )
                # The write succeeded — don't report overall failure

        logger.debug(
            "Wrote %d bytes to 0x%X (old_protect=0x%X)",
            size,
            address,
            old_protect,
        )
        return True

    # ── Public typed writes ──

    def write_int32(self, address: int, value: int) -> bool:
        """Write a 32-bit signed integer to *address*.

        Args:
            address: Destination memory address.
            value: Integer value to write (clamped to signed 32-bit range).

        Returns:
            ``True`` on success.
        """
        clamped = max(-0x8000_0000, min(0x7FFF_FFFF, int(value)))
        data = struct.pack("<i", clamped)
        return self._backup_and_write(address, data)

    def write_uint32(self, address: int, value: int) -> bool:
        """Write a 32-bit unsigned integer to *address*.

        Args:
            address: Destination memory address.
            value: Integer value to write (clamped to unsigned 32-bit range).

        Returns:
            ``True`` on success.
        """
        clamped = max(0, min(0xFFFF_FFFF, int(value)))
        data = struct.pack("<I", clamped)
        return self._backup_and_write(address, data)

    def write_int64(self, address: int, value: int) -> bool:
        """Write a 64-bit signed integer to *address*.

        Args:
            address: Destination memory address.
            value: Integer value to write.

        Returns:
            ``True`` on success.
        """
        data = struct.pack("<q", int(value))
        return self._backup_and_write(address, data)

    def write_uint64(self, address: int, value: int) -> bool:
        """Write a 64-bit unsigned integer to *address*.

        Args:
            address: Destination memory address.
            value: Integer value to write.

        Returns:
            ``True`` on success.
        """
        data = struct.pack("<Q", int(value))
        return self._backup_and_write(address, data)

    def write_float(self, address: int, value: float) -> bool:
        """Write a 32-bit IEEE-754 float to *address*.

        Args:
            address: Destination memory address.
            value: Float value to write.

        Returns:
            ``True`` on success.
        """
        data = struct.pack("<f", float(value))
        return self._backup_and_write(address, data)

    def write_double(self, address: int, value: float) -> bool:
        """Write a 64-bit IEEE-754 double to *address*.

        Args:
            address: Destination memory address.
            value: Double value to write.

        Returns:
            ``True`` on success.
        """
        data = struct.pack("<d", float(value))
        return self._backup_and_write(address, data)

    def write_int16(self, address: int, value: int) -> bool:
        """Write a 16-bit signed integer to *address*.

        Args:
            address: Destination memory address.
            value: Integer value (clamped to signed 16-bit range).

        Returns:
            ``True`` on success.
        """
        clamped = max(-0x8000, min(0x7FFF, int(value)))
        data = struct.pack("<h", clamped)
        return self._backup_and_write(address, data)

    def write_uint16(self, address: int, value: int) -> bool:
        """Write a 16-bit unsigned integer to *address*.

        Args:
            address: Destination memory address.
            value: Integer value (clamped to unsigned 16-bit range).

        Returns:
            ``True`` on success.
        """
        clamped = max(0, min(0xFFFF, int(value)))
        data = struct.pack("<H", clamped)
        return self._backup_and_write(address, data)

    def write_int8(self, address: int, value: int) -> bool:
        """Write an 8-bit signed integer to *address*.

        Args:
            address: Destination memory address.
            value: Integer value (clamped to signed 8-bit range).

        Returns:
            ``True`` on success.
        """
        clamped = max(-0x80, min(0x7F, int(value)))
        data = struct.pack("<b", clamped)
        return self._backup_and_write(address, data)

    def write_uint8(self, address: int, value: int) -> bool:
        """Write an 8-bit unsigned integer to *address*.

        Args:
            address: Destination memory address.
            value: Integer value (clamped to unsigned 8-bit range).

        Returns:
            ``True`` on success.
        """
        clamped = max(0, min(0xFF, int(value)))
        data = struct.pack("<B", clamped)
        return self._backup_and_write(address, data)

    def write_bool(self, address: int, value: bool) -> bool:
        """Write a single byte boolean to *address*.

        Args:
            address: Destination memory address.
            value: Boolean value to write.

        Returns:
            ``True`` on success.
        """
        data = b"\x01" if value else b"\x00"
        return self._backup_and_write(address, data)

    def write_bytes(self, address: int, data: bytes) -> bool:
        """Write raw bytes to *address*.

        Args:
            address: Destination memory address.
            data: Raw bytes to write.

        Returns:
            ``True`` on success.
        """
        return self._backup_and_write(address, data)

    def write_pointer(self, address: int, value: int) -> bool:
        """Write a pointer-sized integer (4 or 8 bytes) to *address*.

        Automatically selects the correct width based on the target process
        architecture detected at attach time.

        Args:
            address: Destination memory address.
            value: Pointer value to write.

        Returns:
            ``True`` on success.
        """
        if self.process.is_64bit:
            return self.write_uint64(address, value)
        return self.write_uint32(address, value)

    # ── Pointer chain writes ──

    def write_pointer_chain(self, chain: PointerChain, value: Any) -> bool:
        """Write *value* through a pointer chain.

        Resolves the chain to a final memory address, then writes the value
        using the chain's ``value_type`` to determine the write method.

        Args:
            chain: The :class:`PointerChain` defining the path to the value.
            value: The value to write (type must match chain.value_type).

        Returns:
            ``True`` on success.
        """
        final_addr = chain.resolve(self.process)
        if final_addr is None:
            logger.error(
                "write_pointer_chain: chain '%s' failed to resolve", chain.name
            )
            return False

        type_map: dict[str, Callable[[int, Any], bool]] = {
            "int32": self.write_int32,
            "uint32": self.write_uint32,
            "int64": self.write_int64,
            "uint64": self.write_uint64,
            "float": self.write_float,
            "double": self.write_double,
            "int16": self.write_int16,
            "uint16": self.write_uint16,
            "int8": self.write_int8,
            "uint8": self.write_uint8,
            "bool": self.write_bool,
        }

        writer = type_map.get(chain.value_type)
        if writer is None:
            logger.error(
                "write_pointer_chain: no writer for type '%s' (chain '%s')",
                chain.value_type,
                chain.name,
            )
            return False

        logger.info(
            "Writing %s=%r via chain '%s' (addr=0x%X)",
            chain.value_type,
            value,
            chain.name,
            final_addr,
        )
        return writer(final_addr, value)

    # ── Instruction patching ──

    def nop_instruction(self, address: int, length: int = 5) -> bool:
        """NOP out instructions at *address* (replace with 0x90 bytes).

        This is the classic cheat-engine technique for bypassing checks —
        replace conditional jumps, calls, or other instructions with NOPs
        so they have no effect.

        Args:
            address: Address of the first instruction byte to NOP.
            length: Number of bytes to replace with NOP (default 5, the
                size of a near ``call`` / ``jmp`` on x86/x64).

        Returns:
            ``True`` on success.
        """
        if length <= 0:
            logger.warning("nop_instruction: length must be > 0")
            return False

        nop_sled = b"\x90" * length
        result = self._backup_and_write(address, nop_sled)
        if result:
            logger.info("NOP'd %d bytes at 0x%X", length, address)
        return result

    def patch_bytes(
        self, address: int, original: bytes, patched: bytes
    ) -> bool:
        """Patch bytes at *address* only if *original* matches current memory.

        This is the **safe** way to patch — it verifies the expected bytes
        are still there (preventing patches to the wrong address after
        game updates).

        Args:
            address: Destination memory address.
            original: Expected original byte sequence.
            patched: New byte sequence to write (must be same length as *original*).

        Returns:
            ``True`` on success.  Returns ``False`` if the current bytes
            don't match *original* or if lengths mismatch.
        """
        if len(original) != len(patched):
            logger.error(
                "patch_bytes: length mismatch (original=%d, patched=%d)",
                len(original),
                len(patched),
            )
            return False

        current = self.process.read_memory(address, len(original))
        if current is None:
            logger.error("patch_bytes: cannot read at 0x%X for verification", address)
            return False

        if current != original:
            logger.error(
                "patch_bytes: byte mismatch at 0x%X\n  expected: %s\n  actual:   %s",
                address,
                original.hex(),
                current.hex(),
            )
            return False

        result = self._backup_and_write(address, patched)
        if result:
            logger.info(
                "Patched %d bytes at 0x%X: %s -> %s",
                len(patched),
                address,
                original.hex(),
                patched.hex(),
            )
        return result

    def patch_call_to_nop(self, address: int) -> bool:
        """Patch a 5-byte ``call rel32`` instruction to NOPs.

        Verifies the byte at *address* is 0xE8 (call rel32) before patching.

        Args:
            address: Address of the call instruction.

        Returns:
            ``True`` on success.
        """
        return self.patch_bytes(address, b"\xE8\x00\x00\x00\x00", b"\x90\x90\x90\x90\x90")

    def patch_jmp_to_nop(self, address: int) -> bool:
        """Patch a 5-byte ``jmp rel32`` instruction to NOPs.

        Verifies the byte at *address* is 0xE9 (jmp rel32) before patching.

        Args:
            address: Address of the jmp instruction.

        Returns:
            ``True`` on success.
        """
        return self.patch_bytes(address, b"\xE9\x00\x00\x00\x00", b"\x90\x90\x90\x90\x90")

    def patch_jz_to_nop(self, address: int) -> bool:
        """Patch a 6-byte ``jz rel32`` (0F 84) conditional jump to NOPs.

        Args:
            address: Address of the jz instruction.

        Returns:
            ``True`` on success.
        """
        return self.patch_bytes(
            address, b"\x0F\x84\x00\x00\x00\x00", b"\x90\x90\x90\x90\x90\x90"
        )

    def patch_jnz_to_nop(self, address: int) -> bool:
        """Patch a 6-byte ``jnz rel32`` (0F 85) conditional jump to NOPs.

        Args:
            address: Address of the jnz instruction.

        Returns:
            ``True`` on success.
        """
        return self.patch_bytes(
            address, b"\x0F\x85\x00\x00\x00\x00", b"\x90\x90\x90\x90\x90\x90"
        )

    # ── Backup / restore ──

    def backup_region(self, address: int, size: int) -> bytes:
        """Backup memory region before modification.

        Reads *size* bytes from *address* and stores them in the internal
        backup dictionary.  Returns the original bytes so callers can also
        keep their own copy.

        Args:
            address: Start address of the region.
            size: Number of bytes to backup.

        Returns:
            The original bytes read from memory, or ``b""`` if unreadable.
        """
        original = self.process.read_memory(address, size) or b""
        self.backup[address] = _BackupEntry(
            address=address,
            original=original,
            old_protect=0,
        )
        logger.debug("Backed up %d bytes at 0x%X", len(original), address)
        return original

    def restore_region(self, address: int) -> bool:
        """Restore a single memory region from backup.

        Args:
            address: The address key in the backup dictionary.

        Returns:
            ``True`` on success (including "nothing to restore").
        """
        entry = self.backup.get(address)
        if entry is None:
            logger.debug("restore_region: no backup for 0x%X", address)
            return False

        size = len(entry.original)
        if size == 0:
            self.backup.pop(address, None)
            return True

        # Temporarily escalate protection for restore
        old_protect = self._virtual_protect(address, size, PAGE_EXECUTE_READWRITE)
        if old_protect is None:
            logger.error("restore_region: cannot escalate protection at 0x%X", address)
            return False

        success = self._write_raw(address, entry.original)

        # Restore protection (use the backed-up original, not what VirtualProtect returned)
        self._virtual_protect(address, size, entry.old_protect or old_protect)

        if success:
            logger.info("Restored %d bytes at 0x%X", size, address)
            self.backup.pop(address, None)
        else:
            logger.error("Failed to restore region at 0x%X", address)

        return success

    def restore_all(self) -> None:
        """Restore **all** modified regions to their original values.

        Iterates over every entry in :attr:`backup` and restores it.
        Clears the backup dictionary on completion.
        """
        addresses = list(self.backup.keys())
        restored = 0
        failed = 0

        for addr in addresses:
            if self.restore_region(addr):
                restored += 1
            else:
                failed += 1

        logger.info(
            "restore_all: %d regions restored, %d failed, %d total",
            restored,
            failed,
            len(addresses),
        )

    def has_backup(self, address: int) -> bool:
        """Return ``True`` if *address* has a backup entry."""
        return address in self.backup

    def get_backup_info(self) -> dict[int, dict[str, Any]]:
        """Return a summary of all current backups.

        Returns:
            Dict mapping address -> dict with ``size``, ``old_protect``, ``age_sec``.
        """
        now = time.monotonic()
        info: dict[int, dict[str, Any]] = {}
        for addr, entry in self.backup.items():
            info[addr] = {
                "size": len(entry.original),
                "old_protect": entry.old_protect,
                "age_sec": round(now - entry.timestamp, 2),
            }
        return info

    def clear_backups(self) -> None:
        """Clear the backup dictionary without restoring.

        **Dangerous** — use only if you are sure you don't need to restore.
        """
        count = len(self.backup)
        self.backup.clear()
        logger.warning("Cleared %d backups without restoring", count)

    # ── Utility ──

    def get_write_method(self, value_type: str) -> Callable[..., bool] | None:
        """Return the write method for a given value type string.

        Args:
            value_type: One of ``int32``, ``uint32``, ``int64``, ``uint64``,
                ``float``, ``double``, ``int16``, ``uint16``, ``int8``,
                ``uint8``, ``bool``, ``pointer``.

        Returns:
            The bound write method, or ``None`` if the type is unknown.
        """
        method_map: dict[str, Callable[..., bool]] = {
            "int32": self.write_int32,
            "uint32": self.write_uint32,
            "int64": self.write_int64,
            "uint64": self.write_uint64,
            "float": self.write_float,
            "double": self.write_double,
            "int16": self.write_int16,
            "uint16": self.write_uint16,
            "int8": self.write_int8,
            "uint8": self.write_uint8,
            "bool": self.write_bool,
            "pointer": self.write_pointer,
        }
        return method_map.get(value_type)

    def __repr__(self) -> str:
        return (
            f"MemoryWriter(backups={len(self.backup)}, "
            f"process={self.process!r})"
        )


# ---------------------------------------------------------------------------
# MemoryPatcher — high-level Dragon Universe patches
# ---------------------------------------------------------------------------


class MemoryPatcher:
    """High-level memory patches for Dragon Universe.

    Provides convenient methods for common cheats: setting health, ki, BP,
    stats, teleporting, god mode, one-shot mode, etc.

    All methods return ``True`` on success, ``False`` on failure.

    Attributes:
        writer: The :class:`MemoryWriter` for low-level writes.
        extractor: The :class:`StateExtractor` for reading current state
            and resolving pointer chains.
    """

    # Stat name -> chain name mapping
    _STAT_CHAIN_MAP: dict[str, str] = {
        "str": "strength",
        "strength": "strength",
        "dur": "durability",
        "durability": "durability",
        "force": "force",
        "res": "resistance",
        "resistance": "resistance",
        "speed": "speed",
        "off": "offense",
        "offense": "offense",
        "def": "defense",
        "defense": "defense",
    }

    # Transformation name -> value mapping (estimated)
    _TRANSFORM_VALUES: dict[str, int] = {
        "base": 0,
        "ssj": 1,
        "ssj2": 2,
        "ssj3": 3,
        "ssj4": 4,
        "mystic": 5,
        "ultimate": 6,
        "kaioken": 7,
        "blue": 8,
        "ultra_instinct": 9,
        "ultra_ego": 10,
        "beast": 11,
    }

    def __init__(self, writer: MemoryWriter, extractor: StateExtractor) -> None:
        self.writer: MemoryWriter = writer
        self.extractor: StateExtractor = extractor

    # ── Health / Ki ──

    def set_health(self, value: int) -> bool:
        """Set current health to *value*.

        Args:
            value: New health value.

        Returns:
            ``True`` on success.
        """
        return self._write_chain("health_current", value)

    def set_max_health(self, value: int) -> bool:
        """Set maximum health to *value*.

        Args:
            value: New max health value.

        Returns:
            ``True`` on success.
        """
        return self._write_chain("health_max", value)

    def set_ki(self, value: int) -> bool:
        """Set current ki / energy to *value*.

        Args:
            value: New ki value.

        Returns:
            ``True`` on success.
        """
        return self._write_chain("ki_current", value)

    def set_max_ki(self, value: int) -> bool:
        """Set maximum ki to *value*.

        Args:
            value: New max ki value.

        Returns:
            ``True`` on success.
        """
        return self._write_chain("ki_max", value)

    def set_bp(self, value: int) -> bool:
        """Set Battle Power to *value*.

        Args:
            value: New Battle Power value.

        Returns:
            ``True`` on success.
        """
        return self._write_chain("bp", value)

    def set_tier(self, value: int) -> bool:
        """Set Power Tier to *value* (range 1-50).

        Args:
            value: New tier value (clamped to 1-50).

        Returns:
            ``True`` on success.
        """
        clamped = max(1, min(50, int(value)))
        return self._write_chain("tier", clamped)

    # ── Stats ──

    def set_stat(self, stat_name: str, value: int) -> bool:
        """Set a combat stat to *value*.

        Args:
            stat_name: One of ``str``/``strength``, ``dur``/``durability``,
                ``force``, ``res``/``resistance``, ``speed``, ``off``/``offense``,
                ``def``/``defense``.
            value: New stat value.

        Returns:
            ``True`` on success.
        """
        chain_name = self._STAT_CHAIN_MAP.get(stat_name.lower())
        if chain_name is None:
            logger.error("Unknown stat name: '%s'. Known: %s", stat_name, list(self._STAT_CHAIN_MAP.keys()))
            return False
        return self._write_chain(chain_name, value)

    def set_all_stats(self, value: int) -> bool:
        """Set all seven combat stats to *value*.

        Args:
            value: New value for strength, durability, force, resistance,
                speed, offense, and defense.

        Returns:
            ``True`` if **all** writes succeeded.
        """
        stats = ["strength", "durability", "force", "resistance", "speed", "offense", "defense"]
        all_ok = True
        for stat in stats:
            if not self._write_chain(stat, value):
                all_ok = False
        logger.info("set_all_stats(%d) -> %s", value, "OK" if all_ok else "partial failure")
        return all_ok

    # ── Location ──

    def set_location(self, x: int, y: int, z: int = 0) -> bool:
        """Teleport to coordinates (*x*, *y*, *z*).

        Args:
            x: X coordinate.
            y: Y coordinate.
            z: Z coordinate / layer (default 0).

        Returns:
            ``True`` if all three coordinate writes succeeded.
        """
        ok_x = self._write_chain("location_x", int(x))
        ok_y = self._write_chain("location_y", int(y))
        ok_z = self._write_chain("location_z", int(z))
        if ok_x and ok_y and ok_z:
            logger.info("Teleported to (%d, %d, %d)", x, y, z)
            return True
        logger.warning("Teleport partially failed: x=%s y=%s z=%s", ok_x, ok_y, ok_z)
        return ok_x or ok_y or ok_z

    # ── Identity / Transformation ──

    def set_transformation(self, form: str) -> bool:
        """Set transformation state.

        Args:
            form: Transformation name (e.g. ``"ssj"``, ``"ssj2"``, ``"mystic"``,
                ``"base"``).  Case-insensitive.

        Returns:
            ``True`` on success.
        """
        form_lower = form.lower()
        # Try to write as string first (if the game stores form name as string)
        chain = self.extractor.resolver.get("transformation")
        if chain is not None and chain.value_type == "string":
            final_addr = chain.resolve(self.process)
            if final_addr is not None:
                # Write string bytes with null terminator
                form_bytes = form_lower.encode("utf-8")[:31] + b"\x00"
                padded = form_bytes.ljust(32, b"\x00")
                result = self.writer.write_bytes(final_addr, padded)
                if result:
                    logger.info("Transformation set to '%s'", form_lower)
                return result

        # Fallback: write as integer enum value
        form_value = self._TRANSFORM_VALUES.get(form_lower)
        if form_value is not None:
            result = self._write_chain("transformation", form_value)
            if result:
                logger.info("Transformation set to '%s' (value=%d)", form_lower, form_value)
            return result

        logger.error(
            "Unknown transformation '%s'. Known: %s",
            form,
            list(self._TRANSFORM_VALUES.keys()),
        )
        return False

    # ── Resources ──

    def set_zenni(self, amount: int) -> bool:
        """Set zenni (money) to *amount*.

        Args:
            amount: New zenni amount.

        Returns:
            ``True`` on success.
        """
        return self._write_chain("zenni", amount)

    def set_tp(self, amount: int) -> bool:
        """Set trait points (TP) to *amount*.

        This requires a ``trait_points`` chain to be registered.  If not
        available, it falls back to writing to the ``resource_tokens`` chain.

        Args:
            amount: New trait point amount.

        Returns:
            ``True`` on success.
        """
        if self.extractor.resolver.has("trait_points"):
            return self._write_chain("trait_points", amount)
        logger.debug("No 'trait_points' chain — falling back to 'resource_tokens'")
        return self._write_chain("resource_tokens", amount)

    def set_skill_points(self, amount: int) -> bool:
        """Set skill points to *amount*.

        This requires a ``skill_points`` chain to be registered.

        Args:
            amount: New skill point amount.

        Returns:
            ``True`` on success.
        """
        if self.extractor.resolver.has("skill_points"):
            return self._write_chain("skill_points", amount)
        logger.error("No 'skill_points' chain registered")
        return False

    # ── Combo modes ──

    def god_mode(self, enable: bool = True) -> bool:
        """Enable/disable god mode (max health/ki, prevent death).

        When enabled, sets health and ki to their maximum values and
        prevents the KO flag from being set.

        Args:
            enable: ``True`` to enable, ``False`` to disable (restore normal).

        Returns:
            ``True`` if the primary health/ki writes succeeded.
        """
        if enable:
            # Read max values and set current to max
            health_max = self.extractor.get_health_max() or 999999
            ki_max = self.extractor.get_ki_max() or 999999

            ok_hp = self.set_health(health_max)
            ok_ki = self.set_ki(ki_max)

            # Also set max values high
            self.set_max_health(health_max)
            self.set_max_ki(ki_max)

            # Force KO flag off
            self._write_chain("is_ko", False)

            logger.info("God mode ENABLED (HP=%d, KI=%d)", health_max, ki_max)
            return ok_hp and ok_ki
        else:
            # Disable: just log — restoration is handled by MemoryWriter.restore_all
            logger.info("God mode DISABLED — use restore_all() to revert changes")
            return True

    def one_shot_mode(self, enable: bool = True) -> bool:
        """Enable/disable one-shot mode (max offensive stats).

        Sets strength, force, speed, and offense to extremely high values
        so every attack one-shots enemies.

        Args:
            enable: ``True`` to enable, ``False`` to disable.

        Returns:
            ``True`` if all stat writes succeeded.
        """
        if enable:
            stats = ["strength", "force", "speed", "offense"]
            all_ok = True
            for stat in stats:
                if not self._write_chain(stat, 999999):
                    all_ok = False
            logger.info("One-shot mode %s", "ENABLED" if all_ok else "partial")
            return all_ok
        else:
            logger.info("One-shot mode DISABLED — use restore_all() to revert")
            return True

    def max_all(self) -> bool:
        """Max out everything: health, ki, stats, BP, tier.

        This is the "nuclear option" — sets all player attributes to their
        maximum or near-maximum values.

        Returns:
            ``True`` if the majority of writes succeeded.
        """
        results: list[bool] = []

        # Health / Ki
        health_max = self.extractor.get_health_max() or 999999
        ki_max = self.extractor.get_ki_max() or 999999
        results.append(self.set_health(health_max))
        results.append(self.set_ki(ki_max))
        results.append(self.set_max_health(health_max * 10))
        results.append(self.set_max_ki(ki_max * 10))

        # Stats
        results.append(self.set_all_stats(999999))

        # BP / Tier
        results.append(self.set_bp(99_999_999))
        results.append(self.set_tier(50))

        success_count = sum(results)
        total = len(results)
        logger.info(
            "max_all: %d/%d writes succeeded", success_count, total
        )
        return success_count >= total // 2

    # ── Internal helpers ──

    @property
    def process(self) -> ProcessScanner:
        """Return the underlying :class:`ProcessScanner`."""
        return self.writer.process

    def _write_chain(self, chain_name: str, value: Any) -> bool:
        """Resolve a chain by name and write *value* through it.

        Args:
            chain_name: Registered chain name.
            value: Value to write.

        Returns:
            ``True`` on success.
        """
        chain = self.extractor.resolver.get(chain_name)
        if chain is None:
            logger.error("_write_chain: no chain named '%s'", chain_name)
            return False
        return self.writer.write_pointer_chain(chain, value)

    def __repr__(self) -> str:
        return f"MemoryPatcher(writer={self.writer!r}, chains={self.extractor.resolver.count})"
