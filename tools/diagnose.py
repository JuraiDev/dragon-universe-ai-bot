#!/usr/bin/env python3
"""
DU AI Bot V3 -- System Diagnostics Tool (Memory Architecture)

A comprehensive system readiness checker that validates:
  - Python version
  - Operating system compatibility (Windows required for memory access)
  - Required dependencies (psutil, pywin32)
  - BYOND / dreamseeker.exe process detection
  - Memory access permissions
  - Calibration file presence and validity
  - Process architecture (x86 / x86_64)
  - Memory regions availability
  - Disk space and RAM

This V3 version replaces all CV/OCR checks with memory-based diagnostics.

Usage::

    python tools/diagnose.py [--fix] [--verbose]

Examples::

    python tools/diagnose.py           # Run all checks
    python tools/diagnose.py --fix     # Attempt to auto-fix issues
    python tools/diagnose.py --verbose # Detailed output
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import shutil
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
MIN_PYTHON_VERSION: Tuple[int, int] = (3, 10)

REQUIRED_PACKAGES: List[Dict[str, Any]] = [
    {"name": "psutil", "import_name": "psutil", "min_version": "5.9.0"},
    {"name": "pywin32", "import_name": "win32api", "min_version": "306", "windows_only": True},
]

OPTIONAL_PACKAGES: List[Dict[str, Any]] = [
    {"name": "anthropic", "import_name": "anthropic", "min_version": "0.25.0"},
    {"name": "numpy", "import_name": "numpy", "min_version": "1.24.0"},
    {"name": "pyyaml", "import_name": "yaml", "min_version": "6.0"},
    {"name": "transitions", "import_name": "transitions", "min_version": "0.9.0"},
]

CALIBRATION_FILE: str = "calibration.json"
EXPECTED_CHAINS: List[str] = [
    "health_current",
    "health_max",
    "ki_current",
    "bp_value",
    "tier",
    "strength",
    "durability",
    "force",
    "resistance",
    "speed",
    "pos_x",
    "pos_y",
]

# ---------------------------------------------------------------------------
# Symbols
# ---------------------------------------------------------------------------
PASS: str = "[OK]"
FAIL: str = "[X]"
WARN: str = "[!]"
INFO: str = "[i]"
SKIP: str = "[.]"


# ---------------------------------------------------------------------------
# Check result
# ---------------------------------------------------------------------------
@dataclass
class CheckResult:
    """Result of a single diagnostic check."""

    name: str
    passed: bool
    message: str
    fix_hint: str = ""
    critical: bool = True


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------
class Diagnostics:
    """Runs all system diagnostic checks for the V3 memory architecture."""

    def __init__(self, verbose: bool = False) -> None:
        self.verbose = verbose
        self.results: List[CheckResult] = []
        self._is_windows: bool = sys.platform.startswith("win")
        self._scanner: Any = None
        self._process_info: Dict[str, Any] = {}

    def _log(self, message: str) -> None:
        if self.verbose:
            print(f"  {INFO} {message}")

    # -- Python version ----------------------------------------------------
    def check_python_version(self) -> CheckResult:
        """Check that Python meets the minimum version requirement."""
        version_info = sys.version_info
        version_str = f"{version_info.major}.{version_info.minor}.{version_info.micro}"

        if version_info >= MIN_PYTHON_VERSION:
            return CheckResult(
                name="Python Version",
                passed=True,
                message=f"Python {version_str} (required: >={MIN_PYTHON_VERSION[0]}.{MIN_PYTHON_VERSION[1]})",
            )
        return CheckResult(
            name="Python Version",
            passed=False,
            message=f"Python {version_str} (required: >={MIN_PYTHON_VERSION[0]}.{MIN_PYTHON_VERSION[1]})",
            fix_hint=f"Upgrade to Python {MIN_PYTHON_VERSION[0]}.{MIN_PYTHON_VERSION[1]}+ (python.org)",
            critical=True,
        )

    # -- Operating system --------------------------------------------------
    def check_operating_system(self) -> CheckResult:
        """Check that the OS supports process memory access."""
        system = platform.system()
        release = platform.release()
        version = platform.version()

        if self._is_windows:
            return CheckResult(
                name="Operating System",
                passed=True,
                message=f"Windows {release} (build {version})",
            )
        return CheckResult(
            name="Operating System",
            passed=False,
            message=f"{system} {release} — memory tools require Windows",
            fix_hint="Run on Windows 10/11 for process memory access",
            critical=True,
        )

    # -- Architecture ------------------------------------------------------
    def check_architecture(self) -> CheckResult:
        """Check that we can detect system architecture."""
        machine = platform.machine()
        arch = platform.architecture()[0]

        if machine in ("AMD64", "x86_64", "i386", "i686", "x86"):
            return CheckResult(
                name="Architecture",
                passed=True,
                message=f"{machine} ({arch})",
            )
        return CheckResult(
            name="Architecture",
            passed=False,
            message=f"{machine} ({arch}) — may not be supported",
            fix_hint="Use x86 or x86_64 architecture",
            critical=False,
        )

    # -- Dependencies ------------------------------------------------------
    def _get_package_version(self, import_name: str) -> Optional[str]:
        """Try to get the version of an installed package."""
        try:
            mod = importlib.import_module(import_name)
            for attr in ("__version__", "VERSION", "version"):
                if hasattr(mod, attr):
                    ver = getattr(mod, attr)
                    if isinstance(ver, str):
                        return ver
                    if isinstance(ver, tuple):
                        return ".".join(str(v) for v in ver)
            try:
                from importlib.metadata import version as get_ver
                dist_names = [import_name, import_name.replace("_", "-")]
                for dist_name in dist_names:
                    try:
                        return get_ver(dist_name)
                    except Exception:
                        continue
            except Exception:
                pass
        except Exception:
            pass
        return None

    def _parse_version(self, version_str: str) -> Tuple[int, ...]:
        """Parse a version string into a tuple of integers."""
        parts = []
        for part in version_str.split("."):
            digits = ""
            for ch in part:
                if ch.isdigit():
                    digits += ch
                else:
                    break
            if digits:
                parts.append(int(digits))
        return tuple(parts) if parts else (0,)

    def check_required_dependencies(self) -> List[CheckResult]:
        """Check that all required packages are installed."""
        results: List[CheckResult] = []

        for pkg in REQUIRED_PACKAGES:
            name = pkg["name"]
            import_name = pkg["import_name"]
            min_ver = pkg.get("min_version", "")
            windows_only = pkg.get("windows_only", False)

            if windows_only and not self._is_windows:
                results.append(
                    CheckResult(
                        name=name,
                        passed=True,
                        message=f"{name} (Windows-only, skipped on this platform)",
                        critical=False,
                    )
                )
                continue

            installed_ver = self._get_package_version(import_name)

            if installed_ver is None:
                results.append(
                    CheckResult(
                        name=name,
                        passed=False,
                        message=f"{name} not installed",
                        fix_hint=f"pip install {name}>={min_ver}",
                        critical=True,
                    )
                )
                continue

            if min_ver:
                installed_parsed = self._parse_version(installed_ver)
                min_parsed = self._parse_version(min_ver)
                if installed_parsed < min_parsed:
                    results.append(
                        CheckResult(
                            name=name,
                            passed=False,
                            message=f"{name} {installed_ver} (required: >={min_ver})",
                            fix_hint=f"pip install --upgrade {name}>={min_ver}",
                            critical=True,
                        )
                    )
                    continue

            results.append(
                CheckResult(
                    name=name,
                    passed=True,
                    message=f"{name} {installed_ver}",
                )
            )

        return results

    def check_optional_dependencies(self) -> List[CheckResult]:
        """Check that optional packages are installed."""
        results: List[CheckResult] = []

        for pkg in OPTIONAL_PACKAGES:
            name = pkg["name"]
            import_name = pkg["import_name"]
            installed_ver = self._get_package_version(import_name)

            if installed_ver is None:
                results.append(
                    CheckResult(
                        name=name,
                        passed=False,
                        message=f"{name} not installed (optional)",
                        fix_hint=f"pip install {name}",
                        critical=False,
                    )
                )
            else:
                results.append(
                    CheckResult(
                        name=name,
                        passed=True,
                        message=f"{name} {installed_ver}",
                    )
                )

        return results

    # -- BYOND / Process detection -----------------------------------------
    def check_byond_process(self) -> CheckResult:
        """Check if dreamseeker.exe is currently running."""
        if not self._is_windows:
            return CheckResult(
                name="BYOND Process",
                passed=False,
                message="Process detection requires Windows",
                fix_hint="Run on Windows to detect the game process",
                critical=True,
            )

        try:
            import psutil
            for proc in psutil.process_iter(["pid", "name"]):
                if proc.info["name"].lower() == "dreamseeker.exe":
                    self._process_info["pid"] = proc.info["pid"]
                    return CheckResult(
                        name="BYOND Process",
                        passed=True,
                        message=f"dreamseeker.exe running (PID={proc.info['pid']})",
                    )
            return CheckResult(
                name="BYOND Process",
                passed=False,
                message="dreamseeker.exe NOT RUNNING",
                fix_hint="Open BYOND and connect to a Dragon Universe server first",
                critical=True,
            )
        except ImportError:
            return CheckResult(
                name="BYOND Process",
                passed=False,
                message="psutil not available for process detection",
                fix_hint="pip install psutil>=5.9.0",
                critical=True,
            )

    def check_memory_access(self) -> CheckResult:
        """Check if we can open the process and read memory."""
        if not self._is_windows:
            return CheckResult(
                name="Memory Access",
                passed=False,
                message="Memory access requires Windows",
                fix_hint="Run on Windows with administrator privileges",
                critical=True,
            )

        try:
            from memory.process_scanner import ProcessScanner

            scanner = ProcessScanner("dreamseeker.exe")
            if not scanner.is_open:
                return CheckResult(
                    name="Memory Access",
                    passed=False,
                    message="Cannot open dreamseeker.exe for memory reading",
                    fix_hint="Run as administrator; ensure dreamseeker.exe is running",
                    critical=True,
                )

            # Try a test read
            regions = scanner.regions
            if not regions:
                return CheckResult(
                    name="Memory Access",
                    passed=False,
                    message="No readable memory regions found",
                    fix_hint="The process may be protected — run as administrator",
                    critical=True,
                )

            # Read from first region
            data = scanner.read_memory(regions[0].base, 4)
            if data is None or len(data) < 4:
                return CheckResult(
                    name="Memory Access",
                    passed=False,
                    message=f"Read from 0x{regions[0].base:08X} returned no data",
                    fix_hint="Run as administrator to enable memory reading",
                    critical=True,
                )

            scanner.close()
            return CheckResult(
                name="Memory Access",
                passed=True,
                message=f"Read OK — {len(regions)} readable regions",
            )

        except ImportError as exc:
            return CheckResult(
                name="Memory Access",
                passed=False,
                message=f"Cannot import memory module: {exc}",
                fix_hint="Ensure the memory/ package is present in the project root",
                critical=True,
            )
        except Exception as exc:
            return CheckResult(
                name="Memory Access",
                passed=False,
                message=f"Memory access error: {exc}",
                fix_hint="Run as administrator; check Windows API access",
                critical=True,
            )

    def check_memory_regions(self) -> CheckResult:
        """Count readable memory regions in the target process."""
        if not self._is_windows:
            return CheckResult(
                name="Memory Regions",
                passed=False,
                message="Requires Windows",
                fix_hint="Run on Windows",
                critical=False,
            )

        try:
            from memory.process_scanner import ProcessScanner

            scanner = ProcessScanner("dreamseeker.exe")
            if not scanner.is_open:
                return CheckResult(
                    name="Memory Regions",
                    passed=False,
                    message="Cannot open process to count regions",
                    fix_hint="Run as administrator",
                    critical=False,
                )

            count = len(scanner.regions)
            total_size = sum(r.size for r in scanner.regions)
            scanner.close()

            return CheckResult(
                name="Memory Regions",
                passed=True,
                message=f"{count} readable regions ({total_size / (1024*1024):.1f} MB total)",
            )

        except Exception as exc:
            return CheckResult(
                name="Memory Regions",
                passed=False,
                message=f"Cannot enumerate regions: {exc}",
                fix_hint="Run as administrator",
                critical=False,
            )

    def check_process_architecture(self) -> CheckResult:
        """Detect whether dreamseeker.exe is 32-bit or 64-bit."""
        if not self._is_windows:
            return CheckResult(
                name="Process Architecture",
                passed=False,
                message="Requires Windows",
                fix_hint="Run on Windows",
                critical=False,
            )

        try:
            from memory.process_scanner import ProcessScanner

            scanner = ProcessScanner("dreamseeker.exe")
            if not scanner.is_open:
                return CheckResult(
                    name="Process Architecture",
                    passed=False,
                    message="Cannot open process",
                    fix_hint="Run dreamseeker.exe first",
                    critical=False,
                )

            arch = scanner.arch
            scanner.close()

            return CheckResult(
                name="Process Architecture",
                passed=True,
                message=f"dreamseeker.exe is {arch}",
            )

        except Exception as exc:
            return CheckResult(
                name="Process Architecture",
                passed=False,
                message=f"Cannot detect: {exc}",
                fix_hint="Run as administrator",
                critical=False,
            )

    # -- Calibration file --------------------------------------------------
    def check_calibration(self) -> List[CheckResult]:
        """Check if calibration.json exists and contains expected chains."""
        results: List[CheckResult] = []
        calib_path = Path(CALIBRATION_FILE)

        if not calib_path.exists():
            results.append(
                CheckResult(
                    name="Calibration File",
                    passed=False,
                    message=f"{CALIBRATION_FILE} not found",
                    fix_hint="Run: python tools/find_offsets.py to discover offsets",
                    critical=True,
                )
            )
            return results

        results.append(
            CheckResult(
                name="Calibration File",
                passed=True,
                message=f"{CALIBRATION_FILE} found ({calib_path.stat().st_size:,} bytes)",
            )
        )

        # Validate JSON structure
        try:
            with open(calib_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except json.JSONDecodeError as exc:
            results.append(
                CheckResult(
                    name="Calibration JSON",
                    passed=False,
                    message=f"Invalid JSON: {exc}",
                    fix_hint="Delete calibration.json and re-run offset discovery",
                    critical=True,
                )
            )
            return results

        chains = data.get("chains", {})
        if not chains:
            results.append(
                CheckResult(
                    name="Calibration JSON",
                    passed=False,
                    message="No 'chains' key in calibration file",
                    fix_hint="Re-run offset discovery",
                    critical=True,
                )
            )
            return results

        results.append(
            CheckResult(
                name="Calibration JSON",
                passed=True,
                message=f"{len(chains)} chain(s) defined",
            )
        )

        # Check for expected chains
        missing = [name for name in EXPECTED_CHAINS if name not in chains]
        present = [name for name in EXPECTED_CHAINS if name in chains]

        if missing:
            results.append(
                CheckResult(
                    name="Expected Chains",
                    passed=False,
                    message=f"{len(present)}/{len(EXPECTED_CHAINS)} found",
                    fix_hint=f"Missing: {', '.join(missing)} — run offset discovery",
                    critical=False,
                )
            )
        else:
            results.append(
                CheckResult(
                    name="Expected Chains",
                    passed=True,
                    message=f"All {len(EXPECTED_CHAINS)} expected chains present",
                )
            )

        # Validate chain structure
        invalid_chains = []
        for name, chain_data in chains.items():
            if not isinstance(chain_data, dict):
                invalid_chains.append(name)
                continue
            required_keys = {"module", "base", "offsets", "type"}
            if not required_keys.issubset(chain_data.keys()):
                invalid_chains.append(name)

        if invalid_chains:
            results.append(
                CheckResult(
                    name="Chain Validation",
                    passed=False,
                    message=f"{len(invalid_chains)} invalid chain(s): {', '.join(invalid_chains[:5])}",
                    fix_hint="Re-run offset discovery for invalid chains",
                    critical=False,
                )
            )
        else:
            results.append(
                CheckResult(
                    name="Chain Validation",
                    passed=True,
                    message=f"All {len(chains)} chain(s) have valid structure",
                )
            )

        return results

    # -- Memory module -----------------------------------------------------
    def check_memory_module(self) -> CheckResult:
        """Check that the memory module is importable."""
        try:
            from memory.process_scanner import ProcessScanner
            from memory.pointer_chain import ChainResolver, PointerChain

            return CheckResult(
                name="Memory Module",
                passed=True,
                message="memory.process_scanner and memory.pointer_chain imported OK",
            )
        except ImportError as exc:
            return CheckResult(
                name="Memory Module",
                passed=False,
                message=f"Cannot import memory module: {exc}",
                fix_hint="Ensure the memory/ package is in the project root",
                critical=True,
            )

    # -- Disk space --------------------------------------------------------
    def check_disk_space(self) -> CheckResult:
        """Check available disk space."""
        try:
            total, used, free = shutil.disk_usage(".")
            free_gb = free / (1024**3)

            if free_gb >= 1.0:
                return CheckResult(
                    name="Disk Space",
                    passed=True,
                    message=f"{free_gb:.1f} GB free",
                )
            else:
                return CheckResult(
                    name="Disk Space",
                    passed=False,
                    message=f"{free_gb:.1f} GB free (low)",
                    fix_hint="Free up disk space — at least 1 GB recommended",
                    critical=False,
                )
        except Exception as exc:
            return CheckResult(
                name="Disk Space",
                passed=False,
                message=f"Cannot check disk space: {exc}",
                critical=False,
            )

    # -- RAM ---------------------------------------------------------------
    def check_ram(self) -> CheckResult:
        """Check available system RAM."""
        try:
            import psutil
            mem = psutil.virtual_memory()
            total_gb = mem.total / (1024**3)
            avail_gb = mem.available / (1024**3)

            if total_gb >= 8:
                return CheckResult(
                    name="RAM",
                    passed=True,
                    message=f"{total_gb:.0f} GB total ({avail_gb:.0f} GB available)",
                )
            else:
                return CheckResult(
                    name="RAM",
                    passed=False,
                    message=f"{total_gb:.0f} GB (8+ GB recommended)",
                    fix_hint="Upgrade RAM for better performance",
                    critical=False,
                )
        except ImportError:
            return CheckResult(
                name="RAM",
                passed=False,
                message="psutil not available",
                fix_hint="pip install psutil",
                critical=False,
            )
        except Exception:
            return CheckResult(
                name="RAM",
                passed=False,
                message="Cannot check RAM",
                fix_hint="pip install psutil",
                critical=False,
            )

    # -- Run all checks ----------------------------------------------------
    def run_all(self) -> List[CheckResult]:
        """Run all diagnostic checks and return results."""
        self.results = []

        # Environment
        self.results.append(self.check_python_version())
        self.results.append(self.check_operating_system())
        self.results.append(self.check_architecture())

        # Dependencies
        self.results.extend(self.check_required_dependencies())
        self.results.extend(self.check_optional_dependencies())

        # Memory module
        self.results.append(self.check_memory_module())

        # Process
        self.results.append(self.check_byond_process())
        self.results.append(self.check_memory_access())
        self.results.append(self.check_memory_regions())
        self.results.append(self.check_process_architecture())

        # Calibration
        self.results.extend(self.check_calibration())

        # Resources
        self.results.append(self.check_disk_space())
        self.results.append(self.check_ram())

        return self.results


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
def print_report(results: List[CheckResult], verbose: bool = False) -> None:
    """Print a formatted diagnostic report."""
    print("\n" + "=" * 62)
    print("         DU AI Bot V3 -- System Diagnostics")
    print("         Memory Architecture Readiness Check")
    print("=" * 62 + "\n")

    passed = sum(1 for r in results if r.passed)
    total = len(results)
    critical_failed = [r for r in results if not r.passed and r.critical]
    warnings = [r for r in results if not r.passed and not r.critical]

    for result in results:
        symbol = PASS if result.passed else (WARN if not result.critical else FAIL)
        print(f"{symbol} {result.name}")
        print(f"    {result.message}")
        if not result.passed and result.fix_hint:
            print(f"    -> {result.fix_hint}")
        if verbose:
            print()

    # Summary
    print("\n" + "=" * 62)

    if not critical_failed and not warnings:
        print(f"Result: {passed}/{total} checks passed -- Ready to run!")
        print("=" * 62 + "\n")
        return

    if not critical_failed:
        print(f"Result: {passed}/{total} checks passed -- Ready to run with warnings")
        if warnings:
            print(f"\n  Warnings ({len(warnings)}):")
            for w in warnings:
                print(f"    {WARN} {w.name}: {w.fix_hint}")
    else:
        print(f"Result: {passed}/{total} checks passed -- Issues found")
        print(f"\n  Critical issues ({len(critical_failed)}):")
        for c in critical_failed:
            print(f"    {FAIL} {c.name}: {c.fix_hint}")
        if warnings:
            print(f"\n  Warnings ({len(warnings)}):")
            for w in warnings:
                print(f"    {WARN} {w.name}: {w.fix_hint}")

    print("=" * 62 + "\n")


def attempt_fix(results: List[CheckResult]) -> None:
    """Attempt to auto-fix issues by printing pip install commands."""
    print("\n[*] Auto-fix suggestions:\n")

    for result in results:
        if not result.passed and result.fix_hint:
            if "pip install" in result.fix_hint.lower():
                hint = result.fix_hint
                start = hint.lower().find("pip install")
                cmd = hint[start:].split(";")[0].strip()
                print(f"  {result.name}:")
                print(f"    $ {cmd}")

    print("\n  Run the commands above, then re-run diagnostics.")
    print("  For other issues, follow the manual fix hints in the report.\n")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="diagnose",
        description="System readiness checker for DU AI Bot V3 (memory architecture)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python tools/diagnose.py           # Run all checks
  python tools/diagnose.py --fix     # Show fix commands
  python tools/diagnose.py --verbose # Detailed output
        """,
    )
    parser.add_argument(
        "--fix",
        action="store_true",
        help="Show auto-fix commands for failed checks",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Verbose output with extra details",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Main entry point for the diagnostics tool."""
    args = _parse_args(argv)

    diagnostics = Diagnostics(verbose=args.verbose)
    results = diagnostics.run_all()
    print_report(results, verbose=args.verbose)

    if args.fix:
        attempt_fix(results)

    critical_failed = any(not r.passed and r.critical for r in results)
    return 1 if critical_failed else 0


if __name__ == "__main__":
    sys.exit(main())
