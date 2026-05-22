#!/usr/bin/env python3
"""
DU AI Bot -- System Diagnostics Tool

A comprehensive system readiness checker that validates:
  - Python version
  - Operating system compatibility
  - All required and optional dependencies
  - BYOND installation
  - Game window detection
  - GPU / CUDA availability
  - API key configuration
  - Template files existence
  - Disk space availability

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
import importlib.util
import os
import platform
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
MIN_PYTHON_VERSION: tuple[int, int] = (3, 10)
REQUIRED_PACKAGES: List[Dict[str, Any]] = [
    {"name": "bettercam", "import_name": "bettercam", "min_version": "0.1.0"},
    {"name": "opencv-python", "import_name": "cv2", "min_version": "4.8.0"},
    {"name": "paddleocr", "import_name": "paddleocr", "min_version": "2.7.0"},
    {"name": "pydirectinput", "import_name": "pydirectinput", "min_version": "1.0.4"},
    {"name": "pywin32", "import_name": "win32gui", "min_version": "306", "windows_only": True},
    {"name": "anthropic", "import_name": "anthropic", "min_version": "0.25.0"},
    {"name": "numpy", "import_name": "numpy", "min_version": "1.24.0"},
    {"name": "pyyaml", "import_name": "yaml", "min_version": "6.0"},
    {"name": "transitions", "import_name": "transitions", "min_version": "0.9.0"},
    {"name": "psutil", "import_name": "psutil", "min_version": "5.9.0"},
]
OPTIONAL_PACKAGES: List[Dict[str, Any]] = [
    {"name": "openai", "import_name": "openai", "min_version": "1.0.0"},
    {"name": "mss", "import_name": "mss", "min_version": "9.0.0"},
    {"name": "ultralytics", "import_name": "ultralytics", "min_version": "8.0.0"},
    {"name": "streamlit", "import_name": "streamlit", "min_version": "1.28.0"},
]
TEMPLATE_FILES: List[str] = [
    "health_bar.png",
    "energy_bar.png",
    "chat_box.png",
    "enemy_indicator.png",
    "menu_button.png",
    "player_avatar.png",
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
    critical: bool = True  # If True, blocks running the bot


# ---------------------------------------------------------------------------
# Diagnostic checks
# ---------------------------------------------------------------------------
class Diagnostics:
    """Runs all system diagnostic checks."""

    def __init__(self, verbose: bool = False) -> None:
        self.verbose = verbose
        self.results: List[CheckResult] = []
        self._is_windows: bool = sys.platform.startswith("win")

    def _log(self, message: str) -> None:
        if self.verbose:
            print(f"  {INFO} {message}")

    # -- Python version ------------------------------------------------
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

    # -- Operating system ----------------------------------------------
    def check_operating_system(self) -> CheckResult:
        """Check that the OS is supported."""
        system = platform.system()
        release = platform.release()

        if self._is_windows:
            return CheckResult(
                name="Operating System",
                passed=True,
                message=f"Windows {release}",
            )
        elif sys.platform.startswith("linux"):
            return CheckResult(
                name="Operating System",
                passed=True,
                message=f"Linux ({platform.platform()}) -- limited functionality",
                fix_hint="Windows recommended for full input automation support",
                critical=False,
            )
        else:
            return CheckResult(
                name="Operating System",
                passed=False,
                message=f"{system} {release} -- unsupported",
                fix_hint="Use Windows 10/11 for full functionality",
                critical=False,
            )

    # -- Dependencies --------------------------------------------------
    def _get_package_version(self, import_name: str) -> Optional[str]:
        """Try to get the version of an installed package."""
        try:
            mod = importlib.import_module(import_name)
            # Try common version attributes
            for attr in ("__version__", "VERSION", "version"):
                if hasattr(mod, attr):
                    ver = getattr(mod, attr)
                    if isinstance(ver, str):
                        return ver
                    if isinstance(ver, tuple):
                        return ".".join(str(v) for v in ver)
            # Try importlib.metadata
            try:
                from importlib.metadata import version as get_ver
                # Map import name to distribution name heuristics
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

    def _parse_version(self, version_str: str) -> tuple[int, ...]:
        """Parse a version string into a tuple of integers."""
        parts = []
        for part in version_str.split("."):
            # Take only leading digits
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
        """Check that all required packages are installed and meet version requirements."""
        results: List[CheckResult] = []

        for pkg in REQUIRED_PACKAGES:
            name = pkg["name"]
            import_name = pkg["import_name"]
            min_ver = pkg.get("min_version", "")
            windows_only = pkg.get("windows_only", False)

            # Skip Windows-only packages on other platforms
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

            # Check version if specified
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

    # -- BYOND installation --------------------------------------------
    def check_byond_installation(self) -> List[CheckResult]:
        """Check if BYOND is installed and dreamseeker.exe is present."""
        results: List[CheckResult] = []

        if not self._is_windows:
            results.append(
                CheckResult(
                    name="BYOND",
                    passed=False,
                    message="BYOND check skipped (non-Windows platform)",
                    fix_hint="Install BYOND on Windows",
                    critical=False,
                )
            )
            return results

        # Common BYOND install paths
        byond_paths = [
            Path(r"C:\Program Files (x86)\BYOND"),
            Path(r"C:\Program Files\BYOND"),
            Path.home() / "BYOND",
        ]

        byond_found = False
        byond_dir: Optional[Path] = None

        for path in byond_paths:
            self._log(f"Checking BYOND path: {path}")
            if path.exists():
                byond_found = True
                byond_dir = path
                break

        if byond_found and byond_dir:
            results.append(
                CheckResult(
                    name="BYOND Directory",
                    passed=True,
                    message=f"BYOND found: {byond_dir}",
                )
            )

            # Check for dreamseeker.exe
            dreamseeker = byond_dir / "bin" / "dreamseeker.exe"
            if dreamseeker.exists():
                results.append(
                    CheckResult(
                        name="dreamseeker.exe",
                        passed=True,
                        message=f"dreamseeker.exe present: {dreamseeker}",
                    )
                )
            else:
                results.append(
                    CheckResult(
                        name="dreamseeker.exe",
                        passed=False,
                        message="dreamseeker.exe not found in BYOND/bin/",
                        fix_hint="Reinstall BYOND from byond.com",
                        critical=True,
                    )
                )
        else:
            results.append(
                CheckResult(
                    name="BYOND Directory",
                    passed=False,
                    message="BYOND not found in standard locations",
                    fix_hint="Download and install BYOND from https://www.byond.com/download/",
                    critical=True,
                )
            )

        return results

    # -- Game window detection ----------------------------------------
    def check_game_window(self) -> CheckResult:
        """Check if the Dragon Universe game window is visible."""
        if not self._is_windows:
            return CheckResult(
                name="Game Window",
                passed=False,
                message="Window detection requires Windows",
                fix_hint="Run on Windows to detect the game window",
                critical=False,
            )

        try:
            import win32gui

            found = False

            def enum_callback(hwnd: int, extra: Any) -> None:
                nonlocal found
                if not win32gui.IsWindowVisible(hwnd):
                    return
                title = win32gui.GetWindowText(hwnd)
                if "dragon universe" in title.lower() or "byond" in title.lower():
                    found = True

            win32gui.EnumWindows(enum_callback, None)

            if found:
                return CheckResult(
                    name="Game Window",
                    passed=True,
                    message="Dragon Universe / BYOND window detected",
                )
            else:
                return CheckResult(
                    name="Game Window",
                    passed=False,
                    message="Dragon Universe window NOT DETECTED",
                    fix_hint="Open BYOND and connect to a DU server first",
                    critical=False,
                )
        except Exception as exc:
            return CheckResult(
                name="Game Window",
                passed=False,
                message=f"Cannot detect windows: {exc}",
                fix_hint="Install pywin32: pip install pywin32>=306",
                critical=False,
            )

    # -- GPU / CUDA ----------------------------------------------------
    def check_gpu(self) -> List[CheckResult]:
        """Check for GPU availability and CUDA support."""
        results: List[CheckResult] = []

        # Check for GPU info via various methods
        gpu_name: Optional[str] = None
        cuda_available = False

        # Method 1: paddle
        try:
            import paddle
            if paddle.is_compiled_with_cuda() and paddle.cuda.device_count() > 0:
                cuda_available = True
                gpu_name = f"Paddle CUDA (devices: {paddle.cuda.device_count()})"
        except Exception:
            pass

        # Method 2: torch
        if not cuda_available:
            try:
                import torch
                if torch.cuda.is_available():
                    cuda_available = True
                    gpu_name = torch.cuda.get_device_name(0)
            except Exception:
                pass

        # Method 3: nvidia-smi
        if not cuda_available and self._is_windows:
            import shutil
            if shutil.which("nvidia-smi"):
                try:
                    import subprocess
                    output = subprocess.check_output(
                        ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                        text=True,
                        stderr=subprocess.DEVNULL,
                    ).strip()
                    if output:
                        gpu_name = output
                        cuda_available = True
                except Exception:
                    pass

        if gpu_name:
            results.append(
                CheckResult(
                    name="GPU",
                    passed=True,
                    message=f"GPU: {gpu_name}",
                )
            )
        else:
            results.append(
                CheckResult(
                    name="GPU",
                    passed=False,
                    message="No GPU detected",
                    fix_hint="Install an NVIDIA GPU for faster OCR inference",
                    critical=False,
                )
            )

        if cuda_available:
            results.append(
                CheckResult(
                    name="CUDA",
                    passed=True,
                    message="CUDA available (PaddleOCR will use GPU)",
                )
            )
        else:
            results.append(
                CheckResult(
                    name="CUDA",
                    passed=False,
                    message="CUDA not available (OCR will run on CPU -- slower)",
                    fix_hint="Install CUDA toolkit: https://developer.nvidia.com/cuda-downloads",
                    critical=False,
                )
            )

        return results

    # -- API Keys ------------------------------------------------------
    def check_api_keys(self) -> List[CheckResult]:
        """Check that API keys are configured."""
        results: List[CheckResult] = []

        # Anthropic
        anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not anthropic_key:
            # Check config.yaml
            try:
                config_path = Path("config.yaml")
                if config_path.exists():
                    import yaml
                    with open(config_path, "r") as f:
                        cfg = yaml.safe_load(f) or {}
                    anthropic_key = cfg.get("api_keys", {}).get("anthropic", "")
            except Exception:
                pass

        if anthropic_key:
            masked = anthropic_key[:8] + "..." if len(anthropic_key) > 8 else "***"
            results.append(
                CheckResult(
                    name="Anthropic API Key",
                    passed=True,
                    message=f"Anthropic key configured ({masked})",
                )
            )
        else:
            results.append(
                CheckResult(
                    name="Anthropic API Key",
                    passed=False,
                    message="Anthropic key not set",
                    fix_hint="Set ANTHROPIC_API_KEY env var or add to config.yaml",
                    critical=True,
                )
            )

        # OpenAI (optional)
        openai_key = os.environ.get("OPENAI_API_KEY", "")
        if openai_key:
            masked = openai_key[:8] + "..." if len(openai_key) > 8 else "***"
            results.append(
                CheckResult(
                    name="OpenAI API Key",
                    passed=True,
                    message=f"OpenAI key configured ({masked})",
                )
            )
        else:
            results.append(
                CheckResult(
                    name="OpenAI API Key",
                    passed=False,
                    message="OpenAI key not set (optional)",
                    fix_hint="Set OPENAI_API_KEY env var for fallback LLM support",
                    critical=False,
                )
            )

        return results

    # -- Template files ------------------------------------------------
    def check_templates(self) -> CheckResult:
        """Check that template files exist in assets/templates/."""
        templates_dir = Path("assets/templates")
        found: List[str] = []
        missing: List[str] = []

        for tmpl_name in TEMPLATE_FILES:
            path = templates_dir / tmpl_name
            if path.exists():
                found.append(tmpl_name)
            else:
                missing.append(tmpl_name)

        if missing:
            return CheckResult(
                name="Template Files",
                passed=False,
                message=f"{len(found)}/{len(TEMPLATE_FILES)} found ({', '.join(found)})",
                fix_hint=f"Missing: {', '.join(missing)} -- Run: python tools/calibrate.py",
                critical=False,
            )
        return CheckResult(
            name="Template Files",
            passed=True,
            message=f"All {len(TEMPLATE_FILES)} templates found",
        )

    # -- Disk space ----------------------------------------------------
    def check_disk_space(self) -> CheckResult:
        """Check available disk space."""
        try:
            import shutil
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
                    fix_hint="Free up disk space -- at least 1 GB recommended",
                    critical=False,
                )
        except Exception as exc:
            return CheckResult(
                name="Disk Space",
                passed=False,
                message=f"Cannot check disk space: {exc}",
                critical=False,
            )

    # -- RAM -----------------------------------------------------------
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
                    fix_hint="Upgrade RAM for better performance with OCR",
                    critical=False,
                )
        except Exception:
            return CheckResult(
                name="RAM",
                passed=False,
                message="Cannot check RAM (psutil not available)",
                fix_hint="pip install psutil",
                critical=False,
            )

    # -- Run all checks ------------------------------------------------
    def run_all(self) -> List[CheckResult]:
        """Run all diagnostic checks and return results."""
        self.results = []

        # Python version
        self.results.append(self.check_python_version())

        # Operating system
        self.results.append(self.check_operating_system())

        # Required dependencies
        self.results.extend(self.check_required_dependencies())

        # Optional dependencies
        self.results.extend(self.check_optional_dependencies())

        # BYOND installation
        self.results.extend(self.check_byond_installation())

        # Game window
        self.results.append(self.check_game_window())

        # GPU / CUDA
        self.results.extend(self.check_gpu())

        # API keys
        self.results.extend(self.check_api_keys())

        # Template files
        self.results.append(self.check_templates())

        # Disk space
        self.results.append(self.check_disk_space())

        # RAM
        self.results.append(self.check_ram())

        return self.results


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
def print_report(results: List[CheckResult], verbose: bool = False) -> None:
    """Print a formatted diagnostic report."""
    print("\n" + "=" * 62)
    print("         DU AI Bot -- System Diagnostics")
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
                # Extract pip command
                hint = result.fix_hint
                if "pip install" in hint:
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
        description="System readiness checker for DU AI Bot",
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

    # Return exit code: 0 if all critical checks pass, 1 otherwise
    critical_failed = any(not r.passed and r.critical for r in results)
    return 1 if critical_failed else 0


if __name__ == "__main__":
    sys.exit(main())
