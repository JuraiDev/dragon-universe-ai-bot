"""
process_scanner.py — Windows Process Memory Scanner for Dragon Universe AI Bot V3.

Provides the ProcessScanner class for finding, attaching to, and reading memory
from the BYOND Dream Seeker process. All memory reads go through ctypes.windll.kernel32
with comprehensive error handling and cross-platform graceful degradation.

Example::
    scanner = ProcessScanner()
    pid = scanner.find_process("dreamseeker.exe")
    handle = scanner.open_process(pid)
    val = scanner.read_int32(0x7FFF12340000)
    scanner.close_process(handle)
"""

from __future__ import annotations

import ctypes
import logging
import os
import struct
import sys
from typing import Any

# ---------------------------------------------------------------------------
# Platform guard — allow import / test on non-Windows machines
# ---------------------------------------------------------------------------
_WINDOWS: bool = sys.platform == "win32"

if _WINDOWS:
    from ctypes import wintypes

    _kernel32 = ctypes.windll.kernel32
    _psapi = ctypes.windll.psapi
else:
    _kernel32 = None  # type: ignore[assignment]
    _psapi = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Windows constants
# ---------------------------------------------------------------------------
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_OPERATION = 0x0008
PROCESS_ALL_ACCESS = 0x1F0FFF
TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010

# Memory page protection constants
PAGE_NOACCESS = 0x01
PAGE_READONLY = 0x02
PAGE_READWRITE = 0x04
PAGE_WRITECOPY = 0x08
PAGE_EXECUTE = 0x10
PAGE_EXECUTE_READ = 0x20
PAGE_EXECUTE_READWRITE = 0x40
PAGE_EXECUTE_WRITECOPY = 0x80
PAGE_GUARD = 0x100
PAGE_NOCACHE = 0x200
PAGE_WRITECOMBINE = 0x400

# Memory state constants
MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_FREE = 0x10000

_READABLE_PROTECTIONS = frozenset(
    {
        PAGE_READONLY,
        PAGE_READWRITE,
        PAGE_EXECUTE_READ,
        PAGE_EXECUTE_READWRITE,
        PAGE_WRITECOPY,
        PAGE_EXECUTE_WRITECOPY,
    }
)

# ---------------------------------------------------------------------------
# Windows structures
# ---------------------------------------------------------------------------


class PROCESSENTRY32(ctypes.Structure):
    """Describes an entry from a list of processes at snapshot time."""

    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("cntUsage", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", ctypes.c_ulong),
        ("cntThreads", ctypes.c_ulong),
        ("th32ParentProcessID", ctypes.c_ulong),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_ulong),
        ("szExeFile", ctypes.c_char * 260),
    ]


class MODULEENTRY32(ctypes.Structure):
    """Describes an entry from a list of modules at snapshot time."""

    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("th32ModuleID", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("GlblcntUsage", ctypes.c_ulong),
        ("ProccntUsage", ctypes.c_ulong),
        ("modBaseAddr", ctypes.POINTER(ctypes.c_ubyte)),
        ("modBaseSize", ctypes.c_ulong),
        ("hModule", ctypes.c_void_p),
        ("szModule", ctypes.c_char * 256),
        ("szExePath", ctypes.c_char * 260),
    ]


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    """Contains information about a range of pages in the virtual address space."""

    _fields_ = [
        ("BaseAddress", ctypes.c_size_t),
        ("AllocationBase", ctypes.c_size_t),
        ("AllocationProtect", ctypes.c_ulong),
        ("RegionSize", ctypes.c_size_t),
        ("State", ctypes.c_ulong),
        ("Protect", ctypes.c_ulong),
        ("Type", ctypes.c_ulong),
    ]


class SYSTEM_INFO(ctypes.Structure):
    """Contains information about the current computer system."""

    _fields_ = [
        ("wProcessorArchitecture", ctypes.c_ushort),
        ("wReserved", ctypes.c_ushort),
        ("dwPageSize", ctypes.c_ulong),
        ("lpMinimumApplicationAddress", ctypes.c_void_p),
        ("lpMaximumApplicationAddress", ctypes.c_void_p),
        ("dwActiveProcessorMask", ctypes.c_void_p),
        ("dwNumberOfProcessors", ctypes.c_ulong),
        ("dwProcessorType", ctypes.c_ulong),
        ("dwAllocationGranularity", ctypes.c_ulong),
        ("wProcessorLevel", ctypes.c_ushort),
        ("wProcessorRevision", ctypes.c_ushort),
    ]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _is_readable_region(mbi: MEMORY_BASIC_INFORMATION) -> bool:
    """Return True if a MEMORY_BASIC_INFORMATION region is committed and readable."""
    if mbi.State != MEM_COMMIT:
        return False
    if mbi.Protect == 0:
        return False
    # Exclude guard pages to avoid exceptions
    if mbi.Protect & PAGE_GUARD:
        return False
    return (mbi.Protect & 0xFF) in _READABLE_PROTECTIONS


def _get_system_info() -> SYSTEM_INFO:
    """Retrieve SYSTEM_INFO for the local machine."""
    si = SYSTEM_INFO()
    if _WINDOWS and _kernel32 is not None:
        _kernel32.GetSystemInfo(ctypes.byref(si))
    return si


# ---------------------------------------------------------------------------
# ProcessScanner
# ---------------------------------------------------------------------------


class ProcessScanner:
    """Scan, attach to, and read memory from a Windows process.

    All methods gracefully degrade on non-Windows platforms (returning ``None``
    or empty collections) so that tests and development can happen anywhere.

    Attributes:
        process_handle: The currently open process handle, or ``None``.
        pid: The process ID currently attached to, or ``None``.
        is_64bit: ``True`` if the target process is 64-bit.
        pointer_size: Size of a pointer in the target process (4 or 8).
    """

    def __init__(self) -> None:
        self.process_handle: int | None = None
        self.pid: int | None = None
        self.is_64bit: bool = _WINDOWS and (ctypes.sizeof(ctypes.c_void_p) == 8)
        self.pointer_size: int = 8 if self.is_64bit else 4
        self._arch_checked: bool = False
        self._module_cache: dict[str, int] = {}  # name -> base address
        logger.info("ProcessScanner initialized (platform=%s, is_64bit=%s)", sys.platform, self.is_64bit)

    # ── Lifecycle ──

    def find_process(self, process_name: str = "dreamseeker.exe") -> int | None:
        """Find the PID of *process_name* using a Toolhelp32 snapshot.

        Args:
            process_name: The executable name to search for (case-insensitive).

        Returns:
            The process ID, or ``None`` if not found / not on Windows.
        """
        if not _WINDOWS or _kernel32 is None:
            logger.debug("find_process: not on Windows, returning None")
            return None

        pe32 = PROCESSENTRY32()
        pe32.dwSize = ctypes.sizeof(PROCESSENTRY32)

        snap = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap == -1:
            err = ctypes.get_last_error()
            logger.error("CreateToolhelp32Snapshot failed: error=%d", err)
            return None

        try:
            if not _kernel32.Process32First(snap, ctypes.byref(pe32)):
                err = ctypes.get_last_error()
                logger.error("Process32First failed: error=%d", err)
                return None

            target_lower = process_name.lower().encode("ascii", "ignore")
            while True:
                exe_name = pe32.szExeFile.decode("ascii", "ignore").lower().rstrip("\x00")
                if exe_name == target_lower.decode("ascii"):
                    pid = int(pe32.th32ProcessID)
                    logger.info("Found process '%s' with PID=%d", process_name, pid)
                    return pid
                if not _kernel32.Process32Next(snap, ctypes.byref(pe32)):
                    break

            logger.warning("Process '%s' not found in snapshot", process_name)
            return None
        finally:
            _kernel32.CloseHandle(snap)

    def open_process(self, pid: int) -> int | None:
        """Open a handle to *pid* with read + query rights.

        Args:
            pid: The target process ID.

        Returns:
            The process handle, or ``None`` on failure.
        """
        if not _WINDOWS or _kernel32 is None:
            logger.debug("open_process: not on Windows, returning None")
            return None

        if pid <= 0:
            logger.error("open_process: invalid PID=%d", pid)
            return None

        access = PROCESS_VM_READ | PROCESS_QUERY_INFORMATION | PROCESS_VM_OPERATION
        handle = _kernel32.OpenProcess(access, False, pid)
        if not handle:
            err = ctypes.get_last_error()
            logger.error("OpenProcess(PID=%d) failed: error=%d", pid, err)
            return None

        self.process_handle = handle
        self.pid = pid
        self._module_cache.clear()
        self._detect_architecture()
        logger.info("Opened process PID=%d handle=%d arch=%s", pid, handle, "x64" if self.is_64bit else "x86")
        return handle

    def close_process(self, handle: int | None = None) -> None:
        """Close a process handle (defaults to the currently attached one)."""
        h = handle or self.process_handle
        if h and _WINDOWS and _kernel32 is not None:
            _kernel32.CloseHandle(h)
            logger.debug("Closed process handle=%d", h)
        self.process_handle = None
        self.pid = None
        self._module_cache.clear()

    def auto_attach(self, process_name: str = "dreamseeker.exe") -> bool:
        """Convenience: find + open in one call.

        Returns:
            ``True`` if successfully attached.
        """
        pid = self.find_process(process_name)
        if pid is None:
            return False
        handle = self.open_process(pid)
        return handle is not None

    # ── Architecture detection ──

    def _detect_architecture(self) -> None:
        """Determine whether the target process is 64-bit via IsWow64Process."""
        if not _WINDOWS or self.process_handle is None:
            return

        try:
            # IsWow64Process only exists on 64-bit Windows
            is_wow64 = ctypes.c_bool(False)
            fn = _kernel32.IsWow64Process
            fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_bool)]
            fn.restype = wintypes.BOOL
            if fn(self.process_handle, ctypes.byref(is_wow64)):
                # If we're 64-bit host and target is NOT Wow64, target is 64-bit
                # If we're 32-bit host, target must be 32-bit
                host_64 = ctypes.sizeof(ctypes.c_void_p) == 8
                if host_64:
                    self.is_64bit = not is_wow64.value
                else:
                    self.is_64bit = False
                self.pointer_size = 8 if self.is_64bit else 4
                self._arch_checked = True
                logger.debug("Target arch detected: is_64bit=%s", self.is_64bit)
        except Exception as exc:
            logger.warning("Architecture detection failed: %s", exc)

    # ── Process info ──

    def is_process_running(self, pid: int | None = None) -> bool:
        """Check whether *pid* (or the attached PID) is still alive.

        Uses OpenProcess with SYNCHRONIZE + QUERY_INFO as the most reliable
        cross-Windows check.
        """
        target = pid or self.pid
        if target is None:
            return False
        if not _WINDOWS or _kernel32 is None:
            return False

        handle = _kernel32.OpenProcess(PROCESS_QUERY_INFORMATION, False, target)
        if not handle:
            return False
        _kernel32.CloseHandle(handle)
        return True

    def get_process_info(self, pid: int | None = None) -> dict[str, Any]:
        """Gather metadata about a process.

        Returns a dict with keys: ``pid``, ``name``, ``path``,
        ``is_64bit``, ``pointer_size``.
        """
        target = pid or self.pid
        info: dict[str, Any] = {
            "pid": target,
            "name": None,
            "path": None,
            "is_64bit": self.is_64bit,
            "pointer_size": self.pointer_size,
            "base_address": None,
            "memory_usage_mb": None,
        }
        if target is None or not _WINDOWS or _kernel32 is None:
            return info

        # Name via Toolhelp
        pe32 = PROCESSENTRY32()
        pe32.dwSize = ctypes.sizeof(PROCESSENTRY32)
        snap = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap != -1:
            try:
                if _kernel32.Process32First(snap, ctypes.byref(pe32)):
                    while True:
                        if pe32.th32ProcessID == target:
                            info["name"] = pe32.szExeFile.decode("ascii", "ignore").rstrip("\x00")
                            break
                        if not _kernel32.Process32Next(snap, ctypes.byref(pe32)):
                            break
            finally:
                _kernel32.CloseHandle(snap)

        # Path + memory via PSAPI if handle available
        if self.process_handle:
            buf = ctypes.create_string_buffer(512)
            if _psapi is not None:
                ret = _psapi.GetModuleFileNameExA(self.process_handle, 0, buf, 512)
                if ret:
                    info["path"] = buf.value.decode("ascii", "ignore") if buf.value else None

                mem_counters = ctypes.c_ulonglong()
                cb = ctypes.c_ulong(ctypes.sizeof(mem_counters))
                if _psapi.GetProcessMemoryInfo(self.process_handle, ctypes.byref(mem_counters), cb):
                    info["memory_usage_mb"] = round(mem_counters.value / (1024 * 1024), 2)

            # Base address of main module
            mod_base = self.get_module_base(info["name"] or "dreamseeker.exe")
            info["base_address"] = mod_base

        return info

    def get_module_base(self, module_name: str = "dreamseeker.exe") -> int | None:
        """Return the base load address of *module_name* inside the target process.

        Results are cached per process attachment.
        """
        if not _WINDOWS or _kernel32 is None or self.process_handle is None:
            return None

        cache_key = module_name.lower()
        if cache_key in self._module_cache:
            return self._module_cache[cache_key]

        # Use CreateToolhelp32Snapshot for modules (works without PSAPI)
        snap = _kernel32.CreateToolhelp32Snapshot(
            TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, self.pid
        )
        if snap == -1:
            err = ctypes.get_last_error()
            logger.error("CreateToolhelp32Snapshot(MODULE) failed: error=%d", err)
            # Fallback to EnumProcessModules via PSAPI
            return self._get_module_base_psapi(module_name)

        try:
            me32 = MODULEENTRY32()
            me32.dwSize = ctypes.sizeof(MODULEENTRY32)
            if not _kernel32.Module32First(snap, ctypes.byref(me32)):
                err = ctypes.get_last_error()
                logger.error("Module32First failed: error=%d", err)
                return None

            target_lower = module_name.lower().encode("ascii", "ignore")
            while True:
                mod_name = me32.szModule.decode("ascii", "ignore").lower().rstrip("\x00")
                if mod_name == target_lower.decode("ascii"):
                    base = ctypes.cast(me32.modBaseAddr, ctypes.c_void_p).value
                    if base:
                        self._module_cache[cache_key] = base
                        logger.debug("Module '%s' base=0x%X", module_name, base)
                        return base
                if not _kernel32.Module32Next(snap, ctypes.byref(me32)):
                    break
        finally:
            _kernel32.CloseHandle(snap)

        logger.warning("Module '%s' not found, trying PSAPI fallback", module_name)
        return self._get_module_base_psapi(module_name)

    def _get_module_base_psapi(self, module_name: str) -> int | None:
        """Fallback module enumeration using PSAPI EnumProcessModules."""
        if _psapi is None or self.process_handle is None:
            return None

        arr_size = 1024
        arr = (ctypes.c_void_p * arr_size)()
        needed = ctypes.c_ulong()

        if not _psapi.EnumProcessModules(
            self.process_handle, ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(needed)
        ):
            logger.error("EnumProcessModules failed")
            return None

        count = needed.value // ctypes.sizeof(ctypes.c_void_p)
        buf = ctypes.create_string_buffer(256)
        target_lower = module_name.lower()

        for i in range(min(count, arr_size)):
            hmod = arr[i]
            if not hmod:
                continue
            ret = _psapi.GetModuleBaseNameA(self.process_handle, hmod, buf, 256)
            if ret:
                name = buf.value.decode("ascii", "ignore").lower() if buf.value else ""
                if name == target_lower:
                    self._module_cache[target_lower] = hmod
                    logger.debug("PSAPI: Module '%s' base=0x%X", module_name, hmod)
                    return hmod

        logger.warning("PSAPI fallback: Module '%s' not found", module_name)
        return None

    def list_modules(self) -> list[dict[str, Any]]:
        """Return a list of loaded modules in the target process.

        Each dict has ``name``, ``path``, ``base``, ``size``.
        """
        modules: list[dict[str, Any]] = []
        if not _WINDOWS or _kernel32 is None or self.process_handle is None:
            return modules

        snap = _kernel32.CreateToolhelp32Snapshot(
            TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, self.pid
        )
        if snap == -1:
            return modules

        try:
            me32 = MODULEENTRY32()
            me32.dwSize = ctypes.sizeof(MODULEENTRY32)
            if not _kernel32.Module32First(snap, ctypes.byref(me32)):
                return modules
            while True:
                base = ctypes.cast(me32.modBaseAddr, ctypes.c_void_p).value or 0
                modules.append(
                    {
                        "name": me32.szModule.decode("ascii", "ignore").rstrip("\x00"),
                        "path": me32.szExePath.decode("ascii", "ignore").rstrip("\x00"),
                        "base": base,
                        "size": me32.modBaseSize,
                    }
                )
                if not _kernel32.Module32Next(snap, ctypes.byref(me32)):
                    break
        finally:
            _kernel32.CloseHandle(snap)

        return modules

    # ── Raw memory reads ──

    def read_memory(self, address: int, size: int) -> bytes | None:
        """Read *size* raw bytes from *address* in the target process.

        Returns:
            The raw bytes, or ``None`` on failure / not on Windows.
        """
        if not _WINDOWS or _kernel32 is None or self.process_handle is None:
            return None
        if address == 0 or size <= 0:
            return None

        buffer = ctypes.create_string_buffer(size)
        bytes_read = ctypes.c_size_t(0)

        success = _kernel32.ReadProcessMemory(
            self.process_handle,
            ctypes.c_void_p(address),
            buffer,
            size,
            ctypes.byref(bytes_read),
        )
        if not success:
            err = ctypes.get_last_error()
            logger.debug("ReadProcessMemory(0x%X, %d) failed: error=%d", address, size, err)
            return None

        return buffer.raw[: bytes_read.value]

    def read_int32(self, address: int) -> int | None:
        """Read a 32-bit signed integer from *address*."""
        raw = self.read_memory(address, 4)
        if raw is None:
            return None
        return struct.unpack("<i", raw)[0]

    def read_uint32(self, address: int) -> int | None:
        """Read a 32-bit unsigned integer from *address*."""
        raw = self.read_memory(address, 4)
        if raw is None:
            return None
        return struct.unpack("<I", raw)[0]

    def read_int64(self, address: int) -> int | None:
        """Read a 64-bit signed integer from *address*."""
        raw = self.read_memory(address, 8)
        if raw is None:
            return None
        return struct.unpack("<q", raw)[0]

    def read_uint64(self, address: int) -> int | None:
        """Read a 64-bit unsigned integer from *address*."""
        raw = self.read_memory(address, 8)
        if raw is None:
            return None
        return struct.unpack("<Q", raw)[0]

    def read_int16(self, address: int) -> int | None:
        """Read a 16-bit signed integer from *address*."""
        raw = self.read_memory(address, 2)
        if raw is None:
            return None
        return struct.unpack("<h", raw)[0]

    def read_uint16(self, address: int) -> int | None:
        """Read a 16-bit unsigned integer from *address*."""
        raw = self.read_memory(address, 2)
        if raw is None:
            return None
        return struct.unpack("<H", raw)[0]

    def read_int8(self, address: int) -> int | None:
        """Read an 8-bit signed integer from *address*."""
        raw = self.read_memory(address, 1)
        if raw is None:
            return None
        return struct.unpack("<b", raw)[0]

    def read_uint8(self, address: int) -> int | None:
        """Read an 8-bit unsigned integer from *address*."""
        raw = self.read_memory(address, 1)
        if raw is None:
            return None
        return struct.unpack("<B", raw)[0]

    def read_float(self, address: int) -> float | None:
        """Read a 32-bit IEEE-754 float from *address*."""
        raw = self.read_memory(address, 4)
        if raw is None:
            return None
        return struct.unpack("<f", raw)[0]

    def read_double(self, address: int) -> float | None:
        """Read a 64-bit IEEE-754 double from *address*."""
        raw = self.read_memory(address, 8)
        if raw is None:
            return None
        return struct.unpack("<d", raw)[0]

    def read_bool(self, address: int) -> bool | None:
        """Read a single byte as a boolean from *address*."""
        raw = self.read_memory(address, 1)
        if raw is None:
            return None
        return raw[0] != 0

    def read_pointer(self, address: int) -> int | None:
        """Read a pointer-sized integer (4 or 8 bytes) from *address*.

        Automatically selects the correct width based on the target process
        architecture detected at attach time.
        """
        if self.is_64bit:
            return self.read_uint64(address)
        return self.read_uint32(address)

    def read_string(self, address: int, max_length: int = 256, encoding: str = "utf-8") -> str | None:
        """Read a null-terminated string from *address*.

        Args:
            address: The memory address of the first character.
            max_length: Maximum bytes to read before giving up.
            encoding: String encoding (default ``utf-8``; use ``latin-1`` for
                BYOND's internal strings).

        Returns:
            The decoded string, or ``None`` on failure.
        """
        if not _WINDOWS or _kernel32 is None or self.process_handle is None:
            return None
        if address == 0:
            return None

        # Read in chunks to avoid over-reading invalid pages
        chunk_size = min(max_length, 256)
        total_bytes = b""
        offset = 0

        while offset < max_length:
            to_read = min(chunk_size, max_length - offset)
            raw = self.read_memory(address + offset, to_read)
            if raw is None:
                break
            null_idx = raw.find(b"\x00")
            if null_idx != -1:
                total_bytes += raw[:null_idx]
                break
            total_bytes += raw
            offset += len(raw)
            if len(raw) < to_read:
                break

        if not total_bytes:
            return None

        try:
            return total_bytes.decode(encoding)
        except UnicodeDecodeError:
            # Fallback: latin-1 never fails
            return total_bytes.decode("latin-1")

    def read_wstring(self, address: int, max_length: int = 256) -> str | None:
        """Read a null-terminated UTF-16LE (wide) string from *address*."""
        raw = self.read_memory(address, max_length * 2)
        if raw is None:
            return None
        null_idx = raw.find(b"\x00\x00")
        if null_idx != -1:
            raw = raw[: null_idx + 1]
        try:
            return raw.decode("utf-16le").rstrip("\x00")
        except UnicodeDecodeError:
            return raw.decode("latin-1")

    def read_array(self, address: int, count: int, item_size: int, fmt: str) -> list[Any] | None:
        """Read an array of uniform items from *address*.

        Args:
            address: Base address of the array.
            count: Number of items.
            item_size: Bytes per item.
            fmt: ``struct`` format character (e.g. ``'<i'``, ``'<f'``).

        Returns:
            List of unpacked values, or ``None`` on failure.
        """
        total = count * item_size
        raw = self.read_memory(address, total)
        if raw is None:
            return None
        try:
            return list(struct.unpack(f"<{count}{fmt[-1]}", raw))
        except struct.error:
            logger.error("read_array: struct unpack failed (count=%d, size=%d)", count, item_size)
            return None

    # ── Memory region enumeration ──

    def get_memory_regions(self, only_readable: bool = True) -> list[dict[str, Any]]:
        """Enumerate virtual memory regions of the attached process.

        Uses ``VirtualQueryEx`` to walk every allocated region.  This is the
        backbone of signature scanning and heap analysis.

        Args:
            only_readable: If ``True``, skip PAGE_NOACCESS and guard pages.

        Returns:
            List of dicts with keys ``base``, ``size``, ``protect``,
            ``state``, ``type``.
        """
        regions: list[dict[str, Any]] = []
        if not _WINDOWS or _kernel32 is None or self.process_handle is None:
            return regions

        si = _get_system_info()
        addr = si.lpMinimumApplicationAddress or 0
        max_addr = si.lpMaximumApplicationAddress or (1 << 47)  # 128 TiB user-space for x64

        mbi = MEMORY_BASIC_INFORMATION()
        mbi_size = ctypes.sizeof(MEMORY_BASIC_INFORMATION)

        while addr < max_addr:
            ret = _kernel32.VirtualQueryEx(
                self.process_handle, ctypes.c_void_p(addr), ctypes.byref(mbi), mbi_size
            )
            if ret == 0:
                break

            if mbi.State == MEM_COMMIT:
                is_readable = _is_readable_region(mbi)
                if not only_readable or is_readable:
                    regions.append(
                        {
                            "base": mbi.BaseAddress,
                            "size": mbi.RegionSize,
                            "protect": mbi.Protect,
                            "protect_name": self._protect_name(mbi.Protect),
                            "state": mbi.State,
                            "state_name": self._state_name(mbi.State),
                            "type": mbi.Type,
                            "is_readable": is_readable,
                        }
                    )

            addr += mbi.RegionSize
            if mbi.RegionSize == 0:
                break

        logger.debug("Enumerated %d memory regions", len(regions))
        return regions

    @staticmethod
    def _protect_name(protect: int) -> str:
        """Human-readable page protection name."""
        names = {
            PAGE_NOACCESS: "NOACCESS",
            PAGE_READONLY: "READONLY",
            PAGE_READWRITE: "READWRITE",
            PAGE_WRITECOPY: "WRITECOPY",
            PAGE_EXECUTE: "EXECUTE",
            PAGE_EXECUTE_READ: "EXECUTE_READ",
            PAGE_EXECUTE_READWRITE: "EXECUTE_READWRITE",
            PAGE_EXECUTE_WRITECOPY: "EXECUTE_WRITECOPY",
        }
        base = protect & 0xFF
        n = names.get(base, f"0x{base:X}")
        if protect & PAGE_GUARD:
            n += "|GUARD"
        return n

    @staticmethod
    def _state_name(state: int) -> str:
        """Human-readable memory state name."""
        return {MEM_COMMIT: "COMMIT", MEM_RESERVE: "RESERVE", MEM_FREE: "FREE"}.get(
            state, f"0x{state:X}"
        )

    # ── Bulk read helpers ──

    def read_region_to_buffer(self, base: int, size: int) -> bytearray | None:
        """Read an entire memory region into a mutable bytearray.

        Useful for fast in-process signature scanning without calling
        ReadProcessMemory for every candidate.
        """
        raw = self.read_memory(base, size)
        return bytearray(raw) if raw is not None else None

    def is_valid_address(self, address: int) -> bool:
        """Quick check: can we read at least 1 byte from *address*?"""
        if address == 0:
            return False
        raw = self.read_memory(address, 1)
        return raw is not None

    # ── Pointer chain resolution ──

    def resolve_pointer_chain(self, base_address: int, offsets: list[int]) -> int | None:
        """Walk a multi-level pointer chain.

        Args:
            base_address: The starting absolute address.
            offsets: List of offsets to dereference sequentially.
                The last offset is added (not dereferenced) to get the final address.

        Returns:
            The final memory address, or ``None`` if any dereference fails.
        """
        if base_address == 0:
            return None

        addr = base_address
        if not offsets:
            return addr

        # All but the last offset are dereferences
        for off in offsets[:-1]:
            addr = self.read_pointer(addr + off) if self.is_64bit else self.read_uint32(addr + off)
            if addr is None or addr == 0:
                logger.debug("Pointer chain broke at offset 0x%X (intermediate=0x%X)", off, addr or 0)
                return None

        # Last offset is added, not dereferenced
        final = addr + offsets[-1]
        return final

    def dump_region_hex(self, address: int, size: int = 256) -> str:
        """Return a hex+ASCII dump of memory at *address* (for debugging)."""
        raw = self.read_memory(address, size)
        if raw is None:
            return f"<unreadable: 0x{address:X}>"

        lines: list[str] = []
        for i in range(0, len(raw), 16):
            chunk = raw[i : i + 16]
            hex_part = " ".join(f"{b:02X}" for b in chunk)
            ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
            lines.append(f"{address + i:08X}  {hex_part:<48}  {ascii_part}")
        return "\n".join(lines)

    def __repr__(self) -> str:
        return (
            f"ProcessScanner(pid={self.pid}, handle={self.process_handle}, "
            f"arch={'x64' if self.is_64bit else 'x86'})"
        )

    def __enter__(self) -> ProcessScanner:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close_process()
