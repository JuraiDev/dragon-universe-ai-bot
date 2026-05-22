"""
memory — Dragon Universe AI Bot V3: Process Memory Module.

Reads game state directly from BYOND Dream Seeker process memory using
Windows APIs (ReadProcessMemory, VirtualQueryEx).  No screenshots, no OCR.

Submodules::
    process_scanner    — Find/open process, raw memory reads
    pointer_chain      — Multi-level pointer chain resolution
    signature_scanner  — AOB (Array of Bytes) pattern scanning
    state_extractor    — High-level game state extraction interface

Example::
    from memory import ProcessScanner, StateExtractor, create_extractor

    scanner = ProcessScanner()
    if scanner.auto_attach("dreamseeker.exe"):
        extractor = StateExtractor(scanner)
        if extractor.calibrate():
            state = extractor.get_player_state()
            print(state["health"], state["bp"])
"""

from memory.process_scanner import (
    MEMORY_BASIC_INFORMATION,
    MODULEENTRY32,
    PAGE_EXECUTE_READ,
    PAGE_EXECUTE_READWRITE,
    PAGE_READONLY,
    PAGE_READWRITE,
    PROCESS_QUERY_INFORMATION,
    PROCESS_VM_READ,
    ProcessScanner,
    SYSTEM_INFO,
)
from memory.pointer_chain import (
    ALL_CHAIN_GROUPS,
    ChainResolver,
    DEFAULT_CHAINS,
    IDENTITY_CHAINS,
    LOCATION_CHAINS,
    PLAYER_STAT_CHAINS,
    PointerChain,
    RESOURCE_CHAINS,
    STATE_CHAINS,
    TARGET_CHAINS,
    ZENKAI_CHAINS,
    create_resolver_with_defaults,
)
from memory.signature_scanner import (
    BYOND_SIGNATURES,
    Signature,
    SignatureScanner,
    _parse_pattern,
    _pattern_to_mask,
)
from memory.state_extractor import (
    CalibrationResult,
    StateExtractor,
)

__all__ = [
    # process_scanner
    "ProcessScanner",
    "MEMORY_BASIC_INFORMATION",
    "MODULEENTRY32",
    "SYSTEM_INFO",
    "PAGE_EXECUTE_READ",
    "PAGE_EXECUTE_READWRITE",
    "PAGE_READONLY",
    "PAGE_READWRITE",
    "PROCESS_QUERY_INFORMATION",
    "PROCESS_VM_READ",
    # pointer_chain
    "PointerChain",
    "ChainResolver",
    "DEFAULT_CHAINS",
    "ALL_CHAIN_GROUPS",
    "PLAYER_STAT_CHAINS",
    "LOCATION_CHAINS",
    "IDENTITY_CHAINS",
    "STATE_CHAINS",
    "TARGET_CHAINS",
    "RESOURCE_CHAINS",
    "ZENKAI_CHAINS",
    "create_resolver_with_defaults",
    # signature_scanner
    "Signature",
    "SignatureScanner",
    "BYOND_SIGNATURES",
    "_parse_pattern",
    "_pattern_to_mask",
    # state_extractor
    "StateExtractor",
    "CalibrationResult",
]


def create_extractor(process_name: str = "dreamseeker.exe") -> tuple[ProcessScanner, StateExtractor] | None:
    """Convenience factory: attach to a process and create a calibrated extractor.

    Args:
        process_name: Executable name to search for.

    Returns:
        A ``(scanner, extractor)`` tuple, or ``None`` if attachment failed.
    """
    scanner = ProcessScanner()
    if not scanner.auto_attach(process_name):
        return None
    extractor = StateExtractor(scanner)
    return scanner, extractor
