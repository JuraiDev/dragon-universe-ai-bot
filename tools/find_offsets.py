#!/usr/bin/env python3
"""
Dragon Universe — Memory Offset Discovery Tool

A Cheat Engine-style interactive tool for discovering memory offsets.
Launch while playing Dragon Universe, enter known values (e.g. "my health
is 847"), and the tool narrows down memory addresses through successive
scans.

Usage::

    python tools/find_offsets.py

Menu::

    [1] First Scan      — Enter a value to search for
    [2] Next Scan       — Filter results after value changes
    [3] Pointer Scan    — Find pointer chains to an address
    [4] Value Monitor   — Watch values in real-time
    [5] Chain Builder   — Manually construct pointer chains
    [6] Auto Calibrate  — Attempt automatic calibration
    [7] Save & Export   — Save discovered offsets to JSON
    [8] Exit
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

# Ensure the project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from memory.process_scanner import (
    PointerChainResult,
    ProcessScanner,
    ScanResult,
)
from memory.pointer_chain import (
    CalibrationStore,
    ChainResolver,
    PointerChain,
)

# ---------------------------------------------------------------------------
# ANSI colour helpers
# ---------------------------------------------------------------------------

_C = {
    "reset": "\033[0m",
    "bold": "\033[1m",
    "dim": "\033[2m",
    "red": "\033[31m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "blue": "\033[34m",
    "magenta": "\033[35m",
    "cyan": "\033[36m",
    "white": "\033[37m",
    "b_red": "\033[91m",
    "b_green": "\033[92m",
    "b_yellow": "\033[93m",
    "b_cyan": "\033[96m",
    "bg_blue": "\033[44m",
}


def _c(text: str, colour: str) -> str:
    return f"{_C[colour]}{text}{_C['reset']}"


# ---------------------------------------------------------------------------
# Banner
# ---------------------------------------------------------------------------

BANNER = """
╔══════════════════════════════════════════════════════════════╗
║     {title}           ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║ [{o1}] First Scan      — Enter a value to search for            ║
║ [{o2}] Next Scan       — Filter results after value changes     ║
║ [{o3}] Pointer Scan    — Find pointer chains to an address      ║
║ [{o4}] Value Monitor   — Watch values in real-time              ║
║ [{o5}] Chain Builder   — Manually construct pointer chains      ║
║ [{o6}] Auto Calibrate  — Attempt automatic calibration          ║
║ [{o7}] Save & Export   — Save discovered offsets to JSON        ║
║ [{o8}] Exit                                                      ║
║                                                              ║
╚══════════════════════════════════════════════════════════════╝
""".format(
    title=_c("Dragon Universe — Memory Offset Discovery Tool", "b_cyan"),
    o1=_c("1", "b_yellow"),
    o2=_c("2", "b_yellow"),
    o3=_c("3", "b_yellow"),
    o4=_c("4", "b_yellow"),
    o5=_c("5", "b_yellow"),
    o6=_c("6", "b_yellow"),
    o7=_c("7", "b_yellow"),
    o8=_c("8", "b_yellow"),
)


# ---------------------------------------------------------------------------
# ValueFinder
# ---------------------------------------------------------------------------

class ValueFinder:
    """Manages successive value scans (first → next → next …).

    Wraps :class:`ProcessScanner` to keep track of scan results across
    multiple narrowing passes.
    """

    def __init__(self, scanner: ProcessScanner) -> None:
        self.scanner = scanner
        self._scan_history: List[Tuple[str, Union[int, float, str], int]] = []

    def first_scan(
        self, value: Union[int, float, str], value_type: str = "int32"
    ) -> List[ScanResult]:
        """Run the initial memory scan.

        Args:
            value: The value to search for.
            value_type: Type of value (``int32``, ``float``, ``string``, …).

        Returns:
            List of matching :class:`ScanResult` entries.
        """
        print(_c(f"[First Scan] Searching memory for {value_type} value {value!r}…", "cyan"))
        start = time.time()
        results = self.scanner.first_scan(value, value_type)
        elapsed = time.time() - start

        self._scan_history.append(("first", value, len(results)))

        regions = len({r.address // 0x10000 for r in results})
        print(
            _c(f"  Found {len(results):,} matches", "b_green")
            + _c(f" across {regions} regions", "dim")
            + _c(f" ({elapsed:.2f}s)", "dim")
        )
        return results

    def next_scan(self, new_value: Union[int, float, str]) -> List[ScanResult]:
        """Filter previous scan results to only matching *new_value*.

        Args:
            new_value: The updated value to filter by.

        Returns:
            Filtered list of :class:`ScanResult` entries.
        """
        prev_count = len(self.scanner.last_scan_results)
        if prev_count == 0:
            print(_c("  [!] No previous scan results. Run a First Scan first.", "yellow"))
            return []

        print(
            _c(f"[Next Scan] Filtering {prev_count:,} results for value {new_value!r}…", "cyan")
        )
        start = time.time()
        results = self.scanner.next_scan(new_value)
        elapsed = time.time() - start

        self._scan_history.append(("next", new_value, len(results)))

        if len(results) == 1:
            addr = results[0].address
            print(_c(f"  Found 1 match! Address: 0x{addr:08X}", "b_green"))
        elif len(results) == 0:
            print(_c("  No matches — the value may have changed type or address.", "red"))
        else:
            print(
                _c(f"  Found {len(results):,} matches", "b_green")
                + _c(f" ({elapsed:.2f}s)", "dim")
            )

        if len(results) <= 10 and len(results) > 0:
            for r in results:
                print(f"    0x{r.address:08X} = {r.value!r}")

        return results

    def print_history(self) -> None:
        """Print the scan history."""
        if not self._scan_history:
            print(_c("  No scans performed yet.", "dim"))
            return
        print(_c("  Scan history:", "cyan"))
        for scan_type, value, count in self._scan_history:
            arrow = "  →" if scan_type == "next" else "  ●"
            print(f"    {arrow} {scan_type:5s} value={value!r:15s} → {count:,} matches")

    def get_results(self) -> List[ScanResult]:
        """Return the current scan results."""
        return self.scanner.last_scan_results


# ---------------------------------------------------------------------------
# PointerChainFinder
# ---------------------------------------------------------------------------

class PointerChainFinder:
    """Finds pointer chains that resolve to a known static address.

    Uses reverse DFS from module base addresses to find multi-level
    pointer chains leading to a target address.
    """

    def __init__(self, scanner: ProcessScanner) -> None:
        self.scanner = scanner

    def scan_chains(
        self,
        target_address: int,
        max_depth: int = 7,
        max_offset: int = 0x2000,
    ) -> List[PointerChainResult]:
        """Scan for pointer chains leading to *target_address*.

        Args:
            target_address: The final address the chain should reach.
            max_depth: Maximum pointer dereference depth.
            max_offset: Maximum offset to scan at each level.

        Returns:
            List of discovered pointer chains.
        """
        print(
            _c(
                f"[Pointer Scan] Searching for chains to 0x{target_address:08X}…",
                "cyan",
            )
        )
        print(_c(f"  Max depth: {max_depth}, Max offset: 0x{max_offset:X}", "dim"))

        start = time.time()
        results = self.scanner.scan_pointer_chains(
            target_address, max_depth, max_offset
        )
        elapsed = time.time() - start

        print(_c(f"  Found {len(results)} valid pointer chain(s)", "b_green"))
        print(_c(f"  ({elapsed:.2f}s)", "dim"))

        for i, chain in enumerate(results):
            chain_str = _format_chain(chain)
            print(f"  [{_c(str(i), 'b_yellow')}] {chain_str}")

        return results


def _format_chain(chain: PointerChainResult) -> str:
    """Pretty-print a pointer chain."""
    parts = [f"{_c(chain.base_module, 'green')}+0x{chain.base_address:X}"]
    for off in chain.offsets:
        parts.append(f"[{_c(f'0x{off:X}', 'cyan')}]")
    parts.append(f"0x{chain.final_address:08X}")
    return " → ".join(parts)


# ---------------------------------------------------------------------------
# ChainBuilder
# ---------------------------------------------------------------------------

class ChainBuilder:
    """Interactive pointer chain builder.

    Lets the user manually enter a module, base offset, and list of
    offsets, then tests whether the chain resolves in the target process.
    """

    def __init__(self, scanner: ProcessScanner) -> None:
        self.scanner = scanner
        self.resolver = ChainResolver(scanner)

    def interactive_build(self) -> Optional[PointerChain]:
        """Run the interactive chain builder.

        Returns:
            A validated :class:`PointerChain` or ``None``.
        """
        print(_c("\n[Chain Builder] Manually construct a pointer chain", "cyan"))
        print(_c("  Enter 'q' at any prompt to cancel.\n", "dim"))

        # Module
        modules = list(self.scanner.modules.keys()) if self.scanner.modules else []
        if modules:
            print(_c("  Loaded modules:", "dim"))
            for i, mod in enumerate(modules[:10]):
                print(f"    {i}: {mod}")
            print()

        module = _prompt("Module name (e.g. dreamseeker.exe): ")
        if module is None:
            return None
        if not module.endswith(".exe") and not module.endswith(".dll"):
            module += ".exe"

        base = _prompt_hex("Base offset from module (hex, e.g. 1A3B40): ")
        if base is None:
            return None

        # Offsets
        offsets: List[int] = []
        print(_c("  Enter offsets one at a time. Press Enter with no value when done.", "dim"))
        while True:
            off_str = _prompt(f"  Offset [{len(offsets)}] (hex): ", allow_empty=True)
            if off_str is None:
                return None
            if off_str == "":
                break
            try:
                offsets.append(int(off_str, 16))
            except ValueError:
                print(_c("    Invalid hex value, try again.", "red"))

        if not offsets:
            print(_c("  [!] At least one offset is required.", "yellow"))
            return None

        # Value type
        vtype = _prompt("Value type [int32/float/double/int64/string] (default: int32): ",
                         allow_empty=True)
        if vtype is None:
            return None
        if vtype == "":
            vtype = "int32"

        chain = PointerChain(
            module=module,
            base=base,
            offsets=offsets,
            type=vtype,
        )

        # Test
        print(_c(f"\n  Testing chain: {chain}", "cyan"))
        success, value, addr = self.resolver.resolve(chain)

        if success:
            print(_c(f"  ✓ Chain resolves!  Address: 0x{addr:08X}, Value: {value!r}", "b_green"))
        else:
            print(_c("  ✗ Chain does NOT resolve.", "red"))
            print(_c("  The module may not be loaded or offsets may be wrong.", "dim"))

        save = _prompt("\nSave this chain? [y/N]: ", allow_empty=True)
        if save and save.lower() == "y":
            return chain
        return None

    def test_chain(self, chain: PointerChain) -> bool:
        """Test an existing chain and print results.

        Args:
            chain: The chain to test.

        Returns:
            ``True`` if the chain resolves successfully.
        """
        success, value, addr = self.resolver.resolve(chain)
        if success:
            print(
                _c("  ✓ ", "b_green")
                + f"{chain.name or 'chain'}: 0x{addr:08X} = {value!r}"
            )
        else:
            print(
                _c("  ✗ ", "red")
                + f"{chain.name or 'chain'}: failed to resolve"
            )
        return success


# ---------------------------------------------------------------------------
# AutoCalibrator
# ---------------------------------------------------------------------------

class AutoCalibrator:
    """Attempts automatic calibration using known DU memory signatures.

    Tries a built-in list of known pointer chains and value signatures
    for Dragon Universe to discover offsets without manual scanning.
    """

    # Known DU signatures — these are *example* patterns and would need
    # to be updated for each specific DU game version.
    KNOWN_SIGNATURES: List[Dict[str, Any]] = [
        {
            "name": "health_current",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x30, 0x0],
            "type": "int32",
            "description": "Current health value",
        },
        {
            "name": "health_max",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x30, 0x4],
            "type": "int32",
            "description": "Maximum health value",
        },
        {
            "name": "ki_current",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x38, 0x0],
            "type": "int32",
            "description": "Current ki/energy value",
        },
        {
            "name": "bp_value",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x40, 0x0],
            "type": "int32",
            "description": "Battle power (BP)",
        },
        {
            "name": "tier",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x48, 0x0],
            "type": "int32",
            "description": "Current tier/level",
        },
        {
            "name": "strength",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x50, 0x0],
            "type": "int32",
            "description": "Strength stat",
        },
        {
            "name": "durability",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x58, 0x0],
            "type": "int32",
            "description": "Durability stat",
        },
        {
            "name": "force",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x60, 0x0],
            "type": "int32",
            "description": "Force stat",
        },
        {
            "name": "resistance",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x68, 0x0],
            "type": "int32",
            "description": "Resistance stat",
        },
        {
            "name": "speed",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x70, 0x0],
            "type": "int32",
            "description": "Speed stat",
        },
        {
            "name": "pos_x",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x78, 0x0],
            "type": "int32",
            "description": "X coordinate",
        },
        {
            "name": "pos_y",
            "module": "dreamseeker.exe",
            "base": 0x001A3B40,
            "offsets": [0x10, 0x28, 0x80, 0x0],
            "type": "int32",
            "description": "Y coordinate",
        },
    ]

    def __init__(self, scanner: ProcessScanner) -> None:
        self.scanner = scanner
        self.resolver = ChainResolver(scanner)
        self.discovered: Dict[str, PointerChain] = {}

    def calibrate(self) -> Dict[str, PointerChain]:
        """Attempt automatic calibration using known signatures.

        Returns:
            Dictionary of discovered pointer chains by name.
        """
        print(_c("\n[Auto Calibrate] Testing known DU signatures…", "cyan"))
        print(
            _c(
                f"  {len(self.KNOWN_SIGNATURES)} signatures to test\n",
                "dim",
            )
        )

        found = 0
        for sig in self.KNOWN_SIGNATURES:
            chain = PointerChain.from_dict(sig, name=sig["name"])
            success, value, addr = self.resolver.resolve(chain)

            if success and value is not None and self._is_plausible(sig["name"], value):
                self.discovered[sig["name"]] = chain
                found += 1
                print(
                    _c(f"  ✓ {sig['name']:20s}", "b_green")
                    + f" 0x{addr:08X} = {value!r}  ({sig['description']})"
                )
            else:
                print(
                    _c(f"  ✗ {sig['name']:20s}", "dim")
                    + _c(f"  ({'no resolution' if not success else 'implausible value'})", "dim")
                )

        print(
            _c(
                f"\n  Found {found}/{len(self.KNOWN_SIGNATURES)} signatures",
                "b_green" if found > 0 else "yellow",
            )
        )
        return self.discovered

    @staticmethod
    def _is_plausible(name: str, value: Any) -> bool:
        """Heuristic: does the value make sense for the given field?"""
        if not isinstance(value, (int, float)):
            return False
        if "health" in name or "ki" in name or "_current" in name or "_max" in name:
            return 0 <= int(value) <= 10_000_000
        if name == "tier":
            return 0 <= int(value) <= 1000
        if name in ("strength", "durability", "force", "resistance", "speed"):
            return 0 <= int(value) <= 1_000_000
        if name == "bp_value":
            return 0 <= int(value) <= 10_000_000_000
        if "pos_" in name:
            return -1_000_000 <= int(value) <= 1_000_000
        return True


# ---------------------------------------------------------------------------
# ValueMonitor
# ---------------------------------------------------------------------------

class ValueMonitor:
    """Real-time memory value monitor.

    Polls a set of memory addresses and displays their values with
    change indicators.
    """

    def __init__(self, scanner: ProcessScanner) -> None:
        self.scanner = scanner
        self._running = False

    def monitor_address(
        self,
        address: int,
        value_type: str = "int32",
        interval: float = 0.1,
    ) -> None:
        """Monitor a single address in real-time.

        Args:
            address: Memory address to watch.
            value_type: Type of value at the address.
            interval: Polling interval in seconds.
        """
        print(
            _c(
                f"\n[Monitor] Watching 0x{address:08X} ({value_type}) — Ctrl+C to stop\n",
                "cyan",
            )
        )
        self._running = True
        prev_value: Any = None

        try:
            while self._running:
                value = self.scanner.read_value(address, value_type)
                if value is not None:
                    change = ""
                    if prev_value is not None:
                        if value > prev_value:
                            delta = value - prev_value
                            change = _c(f" +{delta} ▲", "green")
                        elif value < prev_value:
                            delta = prev_value - value
                            change = _c(f" -{delta} ▼", "red")
                        else:
                            change = _c(" —", "dim")
                    print(f"  Value: {value!r:<15s}{change}      ", end="\r")
                    prev_value = value
                else:
                    print(_c("  [read failed]     ", "red"), end="\r")
                time.sleep(interval)
        except KeyboardInterrupt:
            pass
        finally:
            self._running = False
            print("\n" + _c("  Stopped.", "dim"))

    def monitor_chain(self, chain: PointerChain, interval: float = 0.1) -> None:
        """Monitor a pointer chain in real-time.

        Args:
            chain: The pointer chain to watch.
            interval: Polling interval in seconds.
        """
        resolver = ChainResolver(self.scanner)
        print(
            _c(
                f"\n[Monitor] Watching chain: {chain} — Ctrl+C to stop\n",
                "cyan",
            )
        )
        self._running = True
        prev_value: Any = None

        try:
            while self._running:
                success, value, addr = resolver.resolve(chain)
                if success and value is not None:
                    change = ""
                    if prev_value is not None:
                        if value > prev_value:
                            delta = value - prev_value
                            change = _c(f" +{delta} ▲", "green")
                        elif value < prev_value:
                            delta = prev_value - value
                            change = _c(f" -{delta} ▼", "red")
                        else:
                            change = _c(" —", "dim")
                    print(
                        f"  0x{addr:08X}: {value!r:<15s}{change}      ",
                        end="\r",
                    )
                    prev_value = value
                else:
                    print(_c("  [chain unresolved]     ", "red"), end="\r")
                time.sleep(interval)
        except KeyboardInterrupt:
            pass
        finally:
            self._running = False
            print("\n" + _c("  Stopped.", "dim"))

    def stop(self) -> None:
        """Signal the monitor to stop."""
        self._running = False


# ---------------------------------------------------------------------------
# Input helpers
# ---------------------------------------------------------------------------

def _prompt(text: str, allow_empty: bool = False) -> Optional[str]:
    """Prompt the user for input.

    Returns ``None`` if the user enters 'q' to quit.
    """
    try:
        val = input(_c(text, "cyan")).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    if val.lower() == "q":
        return None
    if not val and not allow_empty:
        return None
    return val


def _prompt_int(text: str) -> Optional[int]:
    """Prompt for an integer value."""
    val = _prompt(text)
    if val is None:
        return None
    try:
        # Support both decimal and hex
        if val.lower().startswith("0x"):
            return int(val, 16)
        return int(val)
    except ValueError:
        print(_c("  Invalid number, try again.", "red"))
        return _prompt_int(text)


def _prompt_hex(text: str) -> Optional[int]:
    """Prompt for a hex value."""
    val = _prompt(text)
    if val is None:
        return None
    try:
        return int(val, 16)
    except ValueError:
        print(_c("  Invalid hex value, try again.", "red"))
        return _prompt_hex(text)


def _prompt_float(text: str) -> Optional[float]:
    """Prompt for a float value."""
    val = _prompt(text)
    if val is None:
        return None
    try:
        return float(val)
    except ValueError:
        print(_c("  Invalid number, try again.", "red"))
        return _prompt_float(text)


# ---------------------------------------------------------------------------
# Main interactive loop
# ---------------------------------------------------------------------------

class OffsetDiscoveryTool:
    """Main interactive CLI for memory offset discovery."""

    def __init__(self) -> None:
        self.scanner: Optional[ProcessScanner] = None
        self.finder: Optional[ValueFinder] = None
        self.chain_finder: Optional[PointerChainFinder] = None
        self.builder: Optional[ChainBuilder] = None
        self.monitor: Optional[ValueMonitor] = None
        self.calibrator: Optional[AutoCalibrator] = None
        self.store = CalibrationStore()
        self._discovered_chains: Dict[str, PointerChain] = {}

    def connect(self) -> bool:
        """Open the Dream Seeker process."""
        print(_c("[*] Attaching to dreamseeker.exe…", "cyan"))
        self.scanner = ProcessScanner("dreamseeker.exe")

        if not self.scanner.is_open:
            print(
                _c(
                    "[X] Could not open dreamseeker.exe — is the game running?\n",
                    "red",
                )
            )
            return False

        print(_c(f"[✓] Attached (PID={self.scanner.pid}, arch={self.scanner.arch})", "green"))
        print(
            _c(
                f"    Modules: {len(self.scanner.modules)}, Regions: {len(self.scanner.regions)}\n",
                "dim",
            )
        )

        self.finder = ValueFinder(self.scanner)
        self.chain_finder = PointerChainFinder(self.scanner)
        self.builder = ChainBuilder(self.scanner)
        self.monitor = ValueMonitor(self.scanner)
        self.calibrator = AutoCalibrator(self.scanner)
        return True

    def run(self) -> int:
        """Run the main interactive loop."""
        if not self.connect():
            # Allow offline mode for testing
            print(_c("  Running in OFFLINE mode (no process attached).\n", "yellow"))
            offline = _prompt("Continue offline? [y/N]: ")
            if offline and offline.lower() == "y":
                self.scanner = None
            else:
                return 1

        # Handle Ctrl+C gracefully
        signal.signal(signal.SIGINT, lambda _s, _f: sys.exit(0))

        while True:
            print(BANNER)
            choice = _prompt("> ")
            if choice is None:
                continue

            if choice == "1":
                self._do_first_scan()
            elif choice == "2":
                self._do_next_scan()
            elif choice == "3":
                self._do_pointer_scan()
            elif choice == "4":
                self._do_monitor()
            elif choice == "5":
                self._do_chain_builder()
            elif choice == "6":
                self._do_auto_calibrate()
            elif choice == "7":
                self._do_save()
            elif choice == "8":
                print(_c("\nGoodbye!\n", "green"))
                return 0
            else:
                print(_c("  [!] Invalid choice. Enter 1-8.", "yellow"))

            print()

    # -- Menu actions --------------------------------------------------------

    def _do_first_scan(self) -> None:
        """Run a first scan."""
        if self.scanner is None:
            print(_c("  [X] Not connected to a process.", "red"))
            return

        vtype = _prompt("Enter value type (int/float/string) [default: int]: ")
        if vtype is None:
            return
        if vtype == "":
            vtype = "int"

        type_map = {
            "int": "int32",
            "i": "int32",
            "int32": "int32",
            "int64": "int64",
            "uint": "uint32",
            "uint32": "uint32",
            "float": "float",
            "f": "float",
            "double": "double",
            "d": "double",
            "string": "string",
            "s": "string",
            "str": "string",
        }
        value_type = type_map.get(vtype.lower(), "int32")

        if value_type in ("float", "double"):
            value = _prompt_float("Enter current value: ")
        else:
            value = _prompt_int("Enter current value: ")
        if value is None:
            return

        self.finder.first_scan(value, value_type)

    def _do_next_scan(self) -> None:
        """Run a next scan (filter)."""
        if self.scanner is None or self.finder is None:
            print(_c("  [X] Not connected to a process.", "red"))
            return

        if not self.finder.get_results():
            print(_c("  [!] No previous scan. Run a First Scan first.", "yellow"))
            return

        print(_c("  Now change the value in-game, then enter the new value here.", "dim"))
        _prompt("Press Enter when ready…", allow_empty=True)

        current_type = self.finder.get_results()[0].value_type
        if current_type in ("float", "double"):
            value = _prompt_float("Enter new value: ")
        else:
            value = _prompt_int("Enter new value: ")
        if value is None:
            return

        self.finder.next_scan(value)

    def _do_pointer_scan(self) -> None:
        """Scan for pointer chains to a known address."""
        if self.scanner is None:
            print(_c("  [X] Not connected to a process.", "red"))
            return

        # Offer to use the most recent scan result
        if self.finder and len(self.finder.get_results()) == 1:
            addr = self.finder.get_results()[0].address
            use_it = _prompt(f"Use address 0x{addr:08X} from last scan? [Y/n]: ",
                            allow_empty=True)
            if use_it is None or use_it.lower() in ("", "y", "yes"):
                target = addr
            else:
                target = _prompt_hex("Enter target address (hex): ")
        else:
            target = _prompt_hex("Enter target address (hex): ")

        if target is None:
            return

        depth_str = _prompt("Max depth [default: 7]: ", allow_empty=True)
        depth = int(depth_str) if depth_str and depth_str.isdigit() else 7

        offset_str = _prompt("Max offset in hex [default: 2000]: ", allow_empty=True)
        max_offset = int(offset_str, 16) if offset_str else 0x2000

        chains = self.chain_finder.scan_chains(target, depth, max_offset)

        # Offer to save chains
        if chains and _prompt("\nSave discovered chains? [y/N]: ", allow_empty=True) == "y":
            for i, chain_result in enumerate(chains):
                name = _prompt(f"  Name for chain [{i}] (or Enter to skip): ",
                              allow_empty=True)
                if name:
                    self._discovered_chains[name] = PointerChain(
                        module=chain_result.base_module,
                        base=chain_result.base_address,
                        offsets=chain_result.offsets,
                        type="int32",
                        name=name,
                    )

    def _do_monitor(self) -> None:
        """Monitor a value in real-time."""
        if self.scanner is None:
            print(_c("  [X] Not connected to a process.", "red"))
            return

        mode = _prompt("Monitor [a]ddress or [c]hain? [a]: ", allow_empty=True)
        if mode is None:
            return

        if mode.lower() == "c":
            # Use a saved chain
            if not self._discovered_chains:
                print(_c("  [!] No saved chains. Build one first.", "yellow"))
                return
            print(_c("  Saved chains:", "dim"))
            for i, name in enumerate(self._discovered_chains):
                print(f"    {i}: {name}")
            idx_str = _prompt("Select chain index: ")
            if idx_str is None or not idx_str.isdigit():
                return
            chain = list(self._discovered_chains.values())[int(idx_str)]
            self.monitor.monitor_chain(chain)
        else:
            addr = _prompt_hex("Enter address to monitor (hex): ")
            if addr is None:
                return
            vtype = _prompt("Value type [int32/float] (default: int32): ", allow_empty=True)
            if vtype is None:
                return
            if vtype == "":
                vtype = "int32"
            self.monitor.monitor_address(addr, vtype)

    def _do_chain_builder(self) -> None:
        """Interactive chain builder."""
        if self.scanner is None:
            print(_c("  [X] Not connected to a process.", "red"))
            return

        chain = self.builder.interactive_build()
        if chain:
            name = _prompt("Name for this chain: ")
            if name:
                chain.name = name
                self._discovered_chains[name] = chain
                print(_c(f"  Saved chain '{name}'.", "green"))

    def _do_auto_calibrate(self) -> None:
        """Run automatic calibration."""
        if self.scanner is None:
            print(_c("  [X] Not connected to a process.", "red"))
            return

        discovered = self.calibrator.calibrate()
        if discovered:
            for name, chain in discovered.items():
                self._discovered_chains[name] = chain

    def _do_save(self) -> None:
        """Save discovered offsets to a JSON calibration file."""
        if not self._discovered_chains:
            print(_c("  [!] No chains discovered yet. Run scans or calibration first.", "yellow"))
            return

        filename = _prompt("Save as [default: calibration.json]: ", allow_empty=True)
        if filename is None:
            return
        if filename == "":
            filename = "calibration.json"

        store = CalibrationStore(filename)
        for name, chain in self._discovered_chains.items():
            store.set_chain(name, chain)

        store.metadata["discovered_at"] = datetime.now(timezone.utc).isoformat()
        store.metadata["game_version"] = _prompt(
            "Game version [default: unknown]: ", allow_empty=True
        ) or "unknown"

        if store.save():
            print(
                _c(
                    f"\n  ✓ Saved {len(self._discovered_chains)} pointer chain(s) to {filename}",
                    "b_green",
                )
            )
        else:
            print(_c(f"\n  [X] Failed to save to {filename}", "red"))


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    """Main entry point."""
    # Windows-only check
    if not sys.platform.startswith("win"):
        print(_c("[WARNING] This tool requires Windows for process memory access.", "yellow"))
        print(_c("          You can still use it to view/edit calibration files.\n", "dim"))

    tool = OffsetDiscoveryTool()
    return tool.run()


if __name__ == "__main__":
    sys.exit(main())
