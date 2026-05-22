"""
Memory module for Dragon Universe AI Bot V3.

Provides process memory scanning, pointer chain resolution, and
value reading/writing for BYOND Dream Seeker.
"""

from memory.process_scanner import ProcessScanner, ScanResult, MemoryRegion
from memory.pointer_chain import PointerChain, ChainResolver

__all__ = [
    "ProcessScanner",
    "ScanResult",
    "MemoryRegion",
    "PointerChain",
    "ChainResolver",
]
