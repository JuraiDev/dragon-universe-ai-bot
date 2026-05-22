"""
Memory Module — V3 Direct Memory Access for Dragon Universe.

This module replaces the V2 vision pipeline with direct process memory reading.
It provides:

- ProcessScanner: Windows API wrapper for finding processes and reading memory
- PointerChain: Multi-level pointer chain resolution for game values
- ChainResolver: Batch resolution of multiple pointer chains
- SignatureScanner: Byte-pattern scanning for finding memory offsets
- StateExtractor: High-level game state extraction from memory
- CalibrationResult: Offset calibration result data

Usage::

    from memory import ProcessScanner, StateExtractor, ChainResolver

    scanner = ProcessScanner()
    pid = scanner.find_process("dreamseeker.exe")
    handle = scanner.open_process(pid)

    extractor = StateExtractor(process=scanner)
    extractor.load_calibration("offsets.json")

    state = extractor.get_player_state()
    print(f"Health: {state['health']}")
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from memory.process_scanner import ProcessScanner
    from memory.pointer_chain import PointerChain, ChainResolver
    from memory.signature_scanner import SignatureScanner
    from memory.state_extractor import StateExtractor, CalibrationResult

__all__ = [
    "ProcessScanner",
    "PointerChain",
    "ChainResolver",
    "SignatureScanner",
    "StateExtractor",
    "CalibrationResult",
]
