"""
Process memory scanner for Windows.

Wraps Windows API calls (ReadProcessMemory, VirtualQueryEx, etc.) to
scan and read from another process's address space.

Example::

    scanner = ProcessScanner("dreamseeker.exe")
    for result in scanner.first_scan(847, "int32"):
        print(f"0x{result.address:08X} = {result.value}")
    for result in scanner.next_scan(623):
        print(f"0x{result.address:08X} = {result.value}")
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import json
import struct
import sys
import time
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import (
    Any,
    Dict,
    Iterator,
    List,
    Optional,
    Tuple,
    Union,
)

# ---------------------------------------------------------------------------
# Windows API constants & types
# ---------------------------------------------------------------------------

PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008
PROCESS_QUERY_INFORMATION = 0x0400

MEM_COMMIT = 0x1000
MEM_FREE = 0x10000
MEM_RESERVE = 0x2000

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

SIZE_T = ctypes.c_size_t


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    """Windows MEMORY_BASIC_INFORMATION structure."""

    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", ctypes.wintypes.DWORD),
        ("RegionSize", SIZE_T),
        ("State", ctypes.wintypes.DWORD),
        ("Protect", ctypes.wintypes.DWORD),
        ("Type", ctypes.wintypes.DWORD),
    ]


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class MemoryRegion:
    """A readable memory region in the target process."""

    base: int
    size: int
    protect: int

    @property
    def end(self) -> int:
        return self.base + self.size

    def __repr__(self) -> str:
        return f"MemoryRegion(0x{self.base:08X} - 0x{self.end:08X}, size={self.size:,})"


@dataclass
class ScanResult:
    """A single result from a memory scan."""

    address: int
    value: Union[int, float, str, bytes]
    value_type: str

    def __repr__(self) -> str:
        if isinstance(self.value, float):
            val_str = f"{self.value:.4f}"
        elif isinstance(self.value, bytes):
            val_str = self.value.hex()[:32]
        else:
            val_str = str(self.value)
        return f"ScanResult(0x{self.address:08X}, {self.value_type}, {val_str})"


@dataclass
class PointerChainResult:
    """A resolved pointer chain."""

    base_module: str
    base_address: int
    offsets: List[int]
    final_address: int

    def __repr__(self) -> str:
        chain = " -> ".join(f"[0x{o:X}]" for o in self.offsets)
        return f"PointerChain({self.base_module}+0x{self.base_address:X} -> {chain} -> 0x{self.final_address:08X})"


    def to_dict(self) -> dict:
        return {
            "module": self.base_module,
            "base": self.base_address,
            "offsets": self.offsets,
            "final_address": self.final_address,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PointerChainResult":
        return cls(
            base_module=data["module"],
            base_address=data["base"],
            offsets=data["offsets"],
            final_address=data["final_address"],
        )


# ---------------------------------------------------------------------------
# Process scanner
# ---------------------------------------------------------------------------

class ProcessScanner:
    """Scan and read memory from a Windows process.

    Wraps Windows API calls to search for values, read pointer chains,
    and enumerate memory regions in the target process.
    """

    _readable_protections: Tuple[int, ...] = (
        PAGE_READONLY,
        PAGE_READWRITE,
        PAGE_WRITECOPY,
        PAGE_EXECUTE_READ,
        PAGE_EXECUTE_READWRITE,
        PAGE_EXECUTE_WRITECOPY,
    )

    def __init__(self, process_name: str = "dreamseeker.exe") -> None:
        self.process_name: str = process_name
        self.pid: Optional[int] = None
        self.handle: Optional[int] = None
        self.arch: str = "unknown"
        self._regions: List[MemoryRegion] = []
        self._last_scan_results: List[ScanResult] = []
        self._modules: Dict[str, int] = {}

        self._kernel32 = ctypes.windll.kernel32
        self._psapi = ctypes.windll.psapi

        self._open_process()
        if self.handle:
            self._detect_architecture()
            self._enum_modules()
            self._enum_regions()

    # -- Windows API wrappers ------------------------------------------------

    def _open_process(self) -> None:
        """Find the process by name and open a handle."""
        try:
            import psutil
        except ImportError:
            # Fallback: use ctypes snapshot
            self._open_process_ctypes()
            return

        for proc in psutil.process_iter(["pid", "name"]):
            if proc.info["name"].lower() == self.process_name.lower():
                self.pid = proc.info["pid"]
                break

        if self.pid is None:
            return

        self.handle = self._kernel32.OpenProcess(
            PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, self.pid
        )
        if not self.handle:
            self.pid = None

    def _open_process_ctypes(self) -> None:
        """Fallback process enumeration using ctypes."""
        # This is a simplified fallback; psutil is preferred
        pass

    def _detect_architecture(self) -> None:
        """Detect whether the target process is x86 or x86_64."""
        if sys.maxsize <= 2**32:
            self.arch = "x86"
            return

        try:
            is_wow64 = ctypes.wintypes.BOOL()
            self._kernel32.IsWow64Process(self.handle, ctypes.byref(is_wow64))
            self.arch = "x86" if is_wow64.value else "x64"
        except Exception:
            self.arch = "x64"

    def _enum_modules(self) -> None:
        """Enumerate loaded modules and record their base addresses."""
        if not self.handle:
            return

        h_mods = (ctypes.wintypes.HMODULE * 1024)()
        cb_needed = ctypes.wintypes.DWORD()

        if self._psapi.EnumProcessModules(
            self.handle, ctypes.byref(h_mods), ctypes.sizeof(h_mods), ctypes.byref(cb_needed)
        ):
            count = cb_needed.value // ctypes.sizeof(ctypes.wintypes.HMODULE)
            for i in range(count):
                mod_base = h_mods[i]
                name_buf = ctypes.create_unicode_buffer(260)
                if self._psapi.GetModuleBaseNameW(self.handle, mod_base, name_buf, 260):
                    self._modules[name_buf.value] = mod_base

    def _enum_regions(self) -> None:
        """Enumerate all readable memory regions."""
        if not self.handle:
            return

        self._regions = []
        address = 0
        mbi = MEMORY_BASIC_INFORMATION()

        while True:
            result = self._kernel32.VirtualQueryEx(
                self.handle,
                ctypes.c_void_p(address),
                ctypes.byref(mbi),
                ctypes.sizeof(mbi),
            )
            if result == 0:
                break

            if (
                mbi.State == MEM_COMMIT
                and mbi.Protect in self._readable_protections
                and mbi.RegionSize > 0
            ):
                self._regions.append(
                    MemoryRegion(
                        base=mbi.BaseAddress,
                        size=mbi.RegionSize,
                        protect=mbi.Protect,
                    )
                )

            address = mbi.BaseAddress + mbi.RegionSize
            if address > 0x7FFF_FFFF_FFFF_FFFF:
                break

    # -- Public properties ---------------------------------------------------

    @property
    def is_open(self) -> bool:
        """Whether the process handle is valid and open."""
        return self.handle is not None and self.handle != 0

    @property
    def regions(self) -> List[MemoryRegion]:
        """List of readable memory regions."""
        return self._regions

    @property
    def modules(self) -> Dict[str, int]:
        """Dictionary of module name -> base address."""
        return self._modules

    @property
    def last_scan_results(self) -> List[ScanResult]:
        """Results from the most recent scan."""
        return self._last_scan_results

    # -- Memory reading ------------------------------------------------------

    def read_memory(self, address: int, size: int) -> Optional[bytes]:
        """Read raw bytes from the target process.

        Args:
            address: Virtual address in the target process.
            size: Number of bytes to read.

        Returns:
            Raw bytes, or ``None`` on failure.
        """
        if not self.handle:
            return None

        buf = ctypes.create_string_buffer(size)
        bytes_read = SIZE_T()

        success = self._kernel32.ReadProcessMemory(
            self.handle,
            ctypes.c_void_p(address),
            buf,
            size,
            ctypes.byref(bytes_read),
        )
        if not success:
            return None
        return buf.raw[: bytes_read.value]

    def read_int32(self, address: int) -> Optional[int]:
        """Read a 32-bit signed integer."""
        data = self.read_memory(address, 4)
        if data is None or len(data) < 4:
            return None
        return struct.unpack("<i", data[:4])[0]

    def read_uint32(self, address: int) -> Optional[int]:
        """Read a 32-bit unsigned integer."""
        data = self.read_memory(address, 4)
        if data is None or len(data) < 4:
            return None
        return struct.unpack("<I", data[:4])[0]

    def read_int64(self, address: int) -> Optional[int]:
        """Read a 64-bit signed integer."""
        data = self.read_memory(address, 8)
        if data is None or len(data) < 8:
            return None
        return struct.unpack("<q", data[:8])[0]

    def read_float(self, address: int) -> Optional[float]:
        """Read a 32-bit float."""
        data = self.read_memory(address, 4)
        if data is None or len(data) < 4:
            return None
        return struct.unpack("<f", data[:4])[0]

    def read_double(self, address: int) -> Optional[float]:
        """Read a 64-bit double."""
        data = self.read_memory(address, 8)
        if data is None or len(data) < 8:
            return None
        return struct.unpack("<d", data[:8])[0]

    def read_string(self, address: int, max_length: int = 256) -> Optional[str]:
        """Read a null-terminated ASCII/UTF-8 string."""
        data = self.read_memory(address, max_length)
        if data is None:
            return None
        null_idx = data.find(b"\x00")
        if null_idx >= 0:
            data = data[:null_idx]
        try:
            return data.decode("utf-8", errors="replace")
        except UnicodeDecodeError:
            return data.decode("latin-1", errors="replace")

    def read_value(self, address: int, value_type: str) -> Optional[Union[int, float, str]]:
        """Read a typed value from memory.

        Args:
            address: Memory address.
            value_type: One of ``int32``, ``uint32``, ``int64``, ``float``,
                ``double``, ``string``.

        Returns:
            The decoded value, or ``None`` on failure.
        """
        readers = {
            "int32": self.read_int32,
            "uint32": self.read_uint32,
            "int64": self.read_int64,
            "float": self.read_float,
            "double": self.read_double,
            "string": self.read_string,
        }
        reader = readers.get(value_type)
        if reader is None:
            return None
        return reader(address)

    def read_pointer(self, address: int) -> Optional[int]:
        """Read a pointer-sized value (32- or 64-bit depending on arch)."""
        if self.arch == "x64":
            return self.read_int64(address)
        return self.read_int32(address)

    # -- Scanning ------------------------------------------------------------

    def first_scan(
        self,
        value: Union[int, float, str],
        value_type: str = "int32",
    ) -> List[ScanResult]:
        """Perform an initial scan for a value across all readable memory.

        Args:
            value: The value to search for.
            value_type: Type of the value (``int32``, ``float``, ``string``, …).

        Returns:
            List of :class:`ScanResult` where the value was found.
        """
        self._last_scan_results = []
        results: List[ScanResult] = []

        if not self.is_open:
            return results

        # Build the search bytes pattern
        pattern = self._value_to_bytes(value, value_type)
        if pattern is None:
            return results

        element_size = len(pattern)

        for region in self._regions:
            data = self.read_memory(region.base, region.size)
            if data is None:
                continue

            offset = 0
            while True:
                idx = data.find(pattern, offset)
                if idx == -1:
                    break
                addr = region.base + idx
                decoded = self._bytes_to_value(data[idx : idx + element_size], value_type)
                if decoded is not None:
                    result = ScanResult(
                        address=addr,
                        value=decoded,
                        value_type=value_type,
                    )
                    results.append(result)
                offset = idx + 1

        self._last_scan_results = results
        return results

    def next_scan(self, new_value: Union[int, float, str]) -> List[ScanResult]:
        """Filter previous scan results to only addresses matching *new_value*.

        Args:
            new_value: The updated value to match.

        Returns:
            Filtered list of :class:`ScanResult`.
        """
        if not self._last_scan_results:
            return []

        value_type = self._last_scan_results[0].value_type
        filtered: List[ScanResult] = []

        for prev in self._last_scan_results:
            current = self.read_value(prev.address, value_type)
            if current == new_value:
                result = ScanResult(
                    address=prev.address,
                    value=current,
                    value_type=value_type,
                )
                filtered.append(result)

        self._last_scan_results = filtered
        return filtered

    def scan_nearby(
        self,
        center_address: int,
        radius: int = 0x1000,
        value_type: str = "int32",
    ) -> List[ScanResult]:
        """Scan memory near a known address for values of a given type.

        Args:
            center_address: Center address to scan around.
            radius: Number of bytes before and after to scan.
            value_type: Type of values to look for.

        Returns:
            List of nearby values found.
        """
        results: List[ScanResult] = []
        if not self.is_open:
            return results

        read_size = radius * 2
        start_addr = max(0, center_address - radius)

        data = self.read_memory(start_addr, read_size)
        if data is None:
            return results

        type_sizes = {"int32": 4, "uint32": 4, "int64": 8, "float": 4, "double": 8}
        size = type_sizes.get(value_type, 4)

        for i in range(0, len(data) - size + 1, size):
            addr = start_addr + i
            decoded = self._bytes_to_value(data[i : i + size], value_type)
            if decoded is not None:
                results.append(ScanResult(address=addr, value=decoded, value_type=value_type))

        return results

    # -- Pointer chain scanning ----------------------------------------------

    def scan_pointer_chains(
        self,
        target_address: int,
        max_depth: int = 7,
        max_offset: int = 0x2000,
    ) -> List[PointerChainResult]:
        """Search for pointer chains that resolve to *target_address*.

        This performs a reverse scan: starting from module base addresses,
        it follows pointer dereferences up to *max_depth* levels to see if
        any chain reaches *target_address*.

        Args:
            target_address: The final address the chain should resolve to.
            max_depth: Maximum number of pointer dereferences.
            max_offset: Maximum offset value to try at each level.

        Returns:
            List of pointer chains that resolve to the target.
        """
        results: List[PointerChainResult] = []
        if not self.is_open:
            return results

        pointer_size = 8 if self.arch == "x64" else 4
        step = max(8, pointer_size)

        for mod_name, mod_base in self._modules.items():
            # Depth 0: direct address (module base itself points to target)
            ptr = self.read_pointer(mod_base)
            if ptr is not None:
                self._chain_dfs(
                    mod_name, mod_base, [], ptr, target_address,
                    max_depth, max_offset, pointer_size, step, results,
                )

            # Try offsets from module base
            for offset in range(0, max_offset, step):
                ptr = self.read_pointer(mod_base + offset)
                if ptr is None:
                    continue
                self._chain_dfs(
                    mod_name, mod_base, [offset], ptr, target_address,
                    max_depth, max_offset, pointer_size, step, results,
                )

                if len(results) >= 50:  # Cap to avoid runaway scans
                    return results

        return results

    def _chain_dfs(
        self,
        mod_name: str,
        mod_base: int,
        offsets: List[int],
        current_ptr: int,
        target_address: int,
        max_depth: int,
        max_offset: int,
        pointer_size: int,
        step: int,
        results: List[PointerChainResult],
    ) -> None:
        """Depth-first search for pointer chains."""
        current_depth = len(offsets)

        if current_depth >= max_depth:
            return

        if current_ptr == target_address:
            results.append(
                PointerChainResult(
                    base_module=mod_name,
                    base_address=offsets[0] if offsets else 0,
                    offsets=offsets[1:] if offsets else [],
                    final_address=target_address,
                )
            )
            return

        if len(results) >= 50:
            return

        # If we're close, try small offsets from current pointer
        if current_depth < max_depth - 1:
            for next_off in range(0, max_offset, step):
                next_ptr = self.read_pointer(current_ptr + next_off)
                if next_ptr is None:
                    continue

                new_offsets = offsets + [next_off]
                self._chain_dfs(
                    mod_name, mod_base, new_offsets, next_ptr,
                    target_address, max_depth, max_offset, pointer_size,
                    step, results,
                )

    # -- Helper methods ------------------------------------------------------

    @staticmethod
    def _value_to_bytes(
        value: Union[int, float, str], value_type: str
    ) -> Optional[bytes]:
        """Encode a Python value into bytes for memory scanning."""
        try:
            if value_type in ("int32",):
                return struct.pack("<i", int(value))
            elif value_type in ("uint32",):
                return struct.pack("<I", int(value))
            elif value_type == "int64":
                return struct.pack("<q", int(value))
            elif value_type == "float":
                return struct.pack("<f", float(value))
            elif value_type == "double":
                return struct.pack("<d", float(value))
            elif value_type == "string":
                return str(value).encode("utf-8")
        except (struct.error, ValueError, OverflowError):
            return None
        return None

    @staticmethod
    def _bytes_to_value(
        data: bytes, value_type: str
    ) -> Optional[Union[int, float, str]]:
        """Decode bytes into a Python value."""
        try:
            if value_type == "int32":
                return struct.unpack("<i", data[:4])[0]
            elif value_type == "uint32":
                return struct.unpack("<I", data[:4])[0]
            elif value_type == "int64":
                return struct.unpack("<q", data[:8])[0]
            elif value_type == "float":
                return struct.unpack("<f", data[:4])[0]
            elif value_type == "double":
                return struct.unpack("<d", data[:8])[0]
            elif value_type == "string":
                idx = data.find(b"\x00")
                if idx >= 0:
                    data = data[:idx]
                return data.decode("utf-8", errors="replace")
        except (struct.error, UnicodeDecodeError):
            return None
        return None

    def get_module_base(self, module_name: str) -> Optional[int]:
        """Get the base address of a loaded module."""
        return self._modules.get(module_name)

    # -- Context manager -----------------------------------------------------

    def __enter__(self) -> "ProcessScanner":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close the process handle and release resources."""
        if self.handle:
            self._kernel32.CloseHandle(self.handle)
            self.handle = None
            self.pid = None
