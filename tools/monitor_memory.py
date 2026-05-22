#!/usr/bin/env python3
"""
DU Memory Monitor — Real-Time Memory Value Monitor

A terminal-based real-time monitor that reads game state directly from
BYOND Dream Seeker process memory and displays live values with change
indicators.

Usage::

    python tools/monitor_memory.py [calibration.json]

Keyboard Controls::

    q    Quit
    p    Pause / resume
    s    Save snapshot to JSON
    r    Change refresh rate (FPS)
    +    Increase refresh rate
    -    Decrease refresh rate
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import (
    Any,
    Dict,
    List,
    Optional,
    Tuple,
    Union,
)

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from memory.process_scanner import ProcessScanner
from memory.pointer_chain import (
    CalibrationStore,
    ChainResolver,
    PointerChain,
)

# ---------------------------------------------------------------------------
# ANSI helpers
# ---------------------------------------------------------------------------

_C = {
    "reset": "\033[0m",
    "bold": "\033[1m",
    "dim": "\033[2m",
    "clear": "\033[2J\033[H",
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
    "bg_blue": "\033[44m\033[37m",
}


def _c(text: str, colour: str) -> str:
    return f"{_C[colour]}{text}{_C['reset']}"


# ---------------------------------------------------------------------------
# Tracked value
# ---------------------------------------------------------------------------

@dataclass
class TrackedValue:
    """A single tracked memory value with history."""

    name: str
    address: Optional[int]
    chain: Optional[PointerChain]
    value_type: str
    category: str = ""

    current: Optional[Union[int, float, str]] = None
    previous: Optional[Union[int, float, str]] = None
    history: List[Union[int, float]] = field(default_factory=list)
    last_change: float = 0.0
    change_count: int = 0

    @property
    def has_changed(self) -> bool:
        return self.current != self.previous and self.current is not None

    @property
    def delta(self) -> Optional[Union[int, float]]:
        if self.current is None or self.previous is None:
            return None
        if isinstance(self.current, (int, float)) and isinstance(self.previous, (int, float)):
            return self.current - self.previous
        return None

    @property
    def delta_str(self) -> str:
        if not self.has_changed or self.delta is None:
            return _c("—", "dim")
        d = self.delta
        if isinstance(d, float):
            if abs(d) < 0.001:
                return _c("—", "dim")
            sign = "+" if d > 0 else ""
            return _c(f"{sign}{d:.2f} ▲", "green") if d > 0 else _c(f"{sign}{d:.2f} ▼", "red")
        sign = "+" if d > 0 else ""
        magnitude = abs(d)
        if magnitude > 10000:
            arrow = "▲▲" if d > 0 else "▼▼"
        elif magnitude > 100:
            arrow = "▲" if d > 0 else "▼"
        else:
            arrow = "▸" if d > 0 else "▸"
        colour = "green" if d > 0 else "red"
        return _c(f"{sign}{d:,} {arrow}", colour)

    @property
    def value_str(self) -> str:
        if self.current is None:
            return _c("???", "dim")
        if isinstance(self.current, float):
            return f"{self.current:,.2f}"
        if isinstance(self.current, int):
            return f"{self.current:,}"
        return str(self.current)

    def update(self, value: Optional[Union[int, float, str]]) -> None:
        self.previous = self.current
        self.current = value
        if isinstance(value, (int, float)):
            self.history.append(value)
            if len(self.history) > 100:
                self.history = self.history[-100:]
        if self.has_changed:
            self.last_change = time.time()
            self.change_count += 1


# ---------------------------------------------------------------------------
# Combat detector
# ---------------------------------------------------------------------------

class CombatDetector:
    """Detect combat state by monitoring health fluctuation patterns.

    Tracks recent health changes and uses heuristics to determine
    whether the player is currently in combat.
    """

    def __init__(self, window_seconds: float = 3.0) -> None:
        self.window = window_seconds
        self._changes: List[Tuple[float, int]] = []

    def record_change(self, value: int) -> None:
        """Record a health value change."""
        now = time.time()
        self._changes.append((now, value))
        # Prune old entries
        cutoff = now - self.window
        self._changes = [(t, v) for t, v in self._changes if t > cutoff]

    @property
    def in_combat(self) -> bool:
        """Heuristic: in combat if we've seen 2+ changes in the window."""
        return len(self._changes) >= 2

    @property
    def combat_intensity(self) -> str:
        """Return combat intensity string."""
        count = len(self._changes)
        if count >= 6:
            return _c("INTENSE", "b_red")
        elif count >= 3:
            return _c("ACTIVE", "yellow")
        elif count >= 2:
            return _c("COMBAT", "green")
        return _c("PEACE", "dim")

    def reset(self) -> None:
        self._changes = []


# ---------------------------------------------------------------------------
# Performance metrics
# ---------------------------------------------------------------------------

@dataclass
class PerfMetrics:
    """Performance tracking for the monitor itself."""

    frame_times: List[float] = field(default_factory=list)
    dropped_frames: int = 0
    total_reads: int = 0
    failed_reads: int = 0

    def record_frame(self, elapsed: float, success: bool) -> None:
        self.frame_times.append(elapsed)
        self.total_reads += 1
        if not success:
            self.failed_reads += 1
            self.dropped_frames += 1
        if len(self.frame_times) > 120:
            self.frame_times = self.frame_times[-120:]

    @property
    def avg_fps(self) -> float:
        if not self.frame_times:
            return 0.0
        avg_frame = sum(self.frame_times) / len(self.frame_times)
        return 1.0 / avg_frame if avg_frame > 0 else 0.0

    @property
    def avg_latency_ms(self) -> float:
        if not self.frame_times:
            return 0.0
        return (sum(self.frame_times) / len(self.frame_times)) * 1000

    @property
    def read_success_rate(self) -> float:
        if self.total_reads == 0:
            return 100.0
        return ((self.total_reads - self.failed_reads) / self.total_reads) * 100


# ---------------------------------------------------------------------------
# Monitor
# ---------------------------------------------------------------------------

class MemoryMonitor:
    """Real-time memory monitor for Dragon Universe.

    Connects to Dream Seeker, reads configured memory values,
    and displays them in a terminal UI with change tracking.
    """

    # Default field definitions if no calibration is loaded
    DEFAULT_FIELDS: List[Dict[str, Any]] = [
        {"name": "Health", "chain_name": "health_current", "value_type": "int32", "category": "PLAYER"},
        {"name": "Health Max", "chain_name": "health_max", "value_type": "int32", "category": "PLAYER"},
        {"name": "Ki", "chain_name": "ki_current", "value_type": "int32", "category": "PLAYER"},
        {"name": "BP", "chain_name": "bp_value", "value_type": "int32", "category": "PLAYER"},
        {"name": "Tier", "chain_name": "tier", "value_type": "int32", "category": "PLAYER"},
        {"name": "Strength", "chain_name": "strength", "value_type": "int32", "category": "STATS"},
        {"name": "Durability", "chain_name": "durability", "value_type": "int32", "category": "STATS"},
        {"name": "Force", "chain_name": "force", "value_type": "int32", "category": "STATS"},
        {"name": "Resistance", "chain_name": "resistance", "value_type": "int32", "category": "STATS"},
        {"name": "Speed", "chain_name": "speed", "value_type": "int32", "category": "STATS"},
        {"name": "Location X", "chain_name": "pos_x", "value_type": "int32", "category": "POSITION"},
        {"name": "Location Y", "chain_name": "pos_y", "value_type": "int32", "category": "POSITION"},
    ]

    def __init__(
        self,
        calibration_path: Optional[str] = None,
        refresh_rate: float = 10.0,
    ) -> None:
        self.refresh_rate = refresh_rate
        self.interval = 1.0 / refresh_rate
        self.scanner: Optional[ProcessScanner] = None
        self.resolver: Optional[ChainResolver] = None
        self.tracked: List[TrackedValue] = []
        self.combat = CombatDetector()
        self.perf = PerfMetrics()

        self._running = False
        self._paused = False
        self._frame_count = 0

        # Try to connect
        self._connect()

        # Load calibration or use defaults
        self._load_calibration(calibration_path)

    def _connect(self) -> bool:
        """Attach to dreamseeker.exe."""
        self.scanner = ProcessScanner("dreamseeker.exe")
        if self.scanner.is_open:
            self.resolver = ChainResolver(self.scanner)
            return True
        return False

    def _load_calibration(self, path: Optional[str] = None) -> None:
        """Load field definitions from calibration or use defaults."""
        store = CalibrationStore(path or "calibration.json")

        if store.load():
            # Use chains from calibration
            for field_def in self.DEFAULT_FIELDS:
                chain = store.get_chain(field_def["chain_name"])
                tracked = TrackedValue(
                    name=field_def["name"],
                    address=None,
                    chain=chain,
                    value_type=field_def["value_type"],
                    category=field_def["category"],
                )
                self.tracked.append(tracked)
        else:
            # Use default addresses (for testing / manual entry)
            print(_c("[WARNING] No calibration.json found. Using default addresses.", "yellow"))
            print(_c("          Run tools/find_offsets.py to discover real offsets.\n", "dim"))
            base_addr = 0x1A3B4060
            for i, field_def in enumerate(self.DEFAULT_FIELDS):
                addr = base_addr + (i * 8)
                tracked = TrackedValue(
                    name=field_def["name"],
                    address=addr,
                    chain=None,
                    value_type=field_def["value_type"],
                    category=field_def["category"],
                )
                self.tracked.append(tracked)

    def _read_tracked_values(self) -> None:
        """Read all tracked values from memory."""
        if not self.scanner or not self.scanner.is_open:
            return

        for tv in self.tracked:
            value: Optional[Union[int, float, str]] = None

            if tv.chain and self.resolver:
                success, value, _ = self.resolver.resolve(tv.chain)
                if not success:
                    value = None
            elif tv.address is not None:
                value = self.scanner.read_value(tv.address, tv.value_type)

            tv.update(value)

            # Feed combat detector
            if tv.name == "Health" and isinstance(value, int):
                self.combat.record_change(value)

    def _render(self) -> None:
        """Render the terminal display."""
        # Clear screen
        print(_C["clear"], end="")

        # Header
        print(_c("╔══════════════════════════════════════════════════════════════╗", "b_cyan"))
        header = f"           DU Memory Monitor — Refresh: {self.refresh_rate:.0f} FPS"
        print(_c(f"║{header:<62}║", "b_cyan"))
        print(_c("╠══════════════════════════════════════════════════════════════╣", "b_cyan"))

        # Build category groups
        categories: Dict[str, List[TrackedValue]] = {}
        for tv in self.tracked:
            cat = tv.category or "OTHER"
            categories.setdefault(cat, []).append(tv)

        # PLAYER STATE section
        if "PLAYER" in categories:
            print(_c("║ PLAYER STATE", "bold") + " " * 51 + _c("║", "b_cyan"))
            print(_c("║ ┌────────────────────┬──────────┬──────────┬────────────┐   ║", "b_cyan"))
            print(
                _c("║ │", "b_cyan")
                + _c(f"{'Field':<18}", "bold")
                + _c("│", "b_cyan")
                + _c(f"{'Address':<10}", "bold")
                + _c("│", "b_cyan")
                + _c(f"{'Value':<10}", "bold")
                + _c("│", "b_cyan")
                + _c(f"{'Change':<12}", "bold")
                + _c("│   ║", "b_cyan")
            )
            print(_c("║ ├────────────────────┼──────────┼──────────┼────────────┤   ║", "b_cyan"))

            for tv in categories["PLAYER"]:
                addr_str = f"0x{(tv.address or 0):07X}" if tv.address else (tv.chain.name if tv.chain else "???")
                value_str = tv.value_str
                change_str = tv.delta_str
                line = (
                    f"│{tv.name:<18}│{addr_str:<10}│{value_str:<10}│{change_str:<12}│"
                )
                print(_c("║ ", "b_cyan") + line + "   ║")

            print(_c("║ └────────────────────┴──────────┴──────────┴────────────┘   ║", "b_cyan"))

        # STATS section
        if "STATS" in categories:
            print(_c("╟──────────────────────────────────────────────────────────────╢", "b_cyan"))
            print(_c("║ STATS                                                        ║", "bold"))
            print(_c("║ ┌────────────────────┬──────────┬──────────┬────────────┐   ║", "b_cyan"))
            for tv in categories["STATS"]:
                addr_str = f"0x{(tv.address or 0):07X}" if tv.address else (tv.chain.name if tv.chain else "???")
                value_str = tv.value_str
                change_str = tv.delta_str
                line = (
                    f"│{tv.name:<18}│{addr_str:<10}│{value_str:<10}│{change_str:<12}│"
                )
                print(_c("║ ", "b_cyan") + line + "   ║")
            print(_c("║ └────────────────────┴──────────┴──────────┴────────────┘   ║", "b_cyan"))

        # POSITION section
        if "POSITION" in categories:
            print(_c("╟──────────────────────────────────────────────────────────────╢", "b_cyan"))
            print(_c("║ POSITION                                                     ║", "bold"))
            print(_c("║ ┌────────────────────┬──────────┬──────────┬────────────┐   ║", "b_cyan"))
            for tv in categories["POSITION"]:
                addr_str = f"0x{(tv.address or 0):07X}" if tv.address else (tv.chain.name if tv.chain else "???")
                value_str = tv.value_str
                change_str = tv.delta_str
                line = (
                    f"│{tv.name:<18}│{addr_str:<10}│{value_str:<10}│{change_str:<12}│"
                )
                print(_c("║ ", "b_cyan") + line + "   ║")
            print(_c("║ └────────────────────┴──────────┴──────────┴────────────┘   ║", "b_cyan"))

        # COMBAT section
        print(_c("╟──────────────────────────────────────────────────────────────╢", "b_cyan"))
        print(_c("║ COMBAT                                                       ║", "bold"))
        combat_line = f"║ In Combat: {self.combat.combat_intensity}"
        combat_line += " " * (55 - len(self.combat.combat_intensity) - 12)
        print(combat_line + _c("║", "b_cyan"))
        print(_c("║                                                              ║", "b_cyan"))

        # PERFORMANCE section
        print(_c("╟──────────────────────────────────────────────────────────────╢", "b_cyan"))
        print(_c("║ PERFORMANCE                                                  ║", "bold"))
        fps_str = f"Read Rate: {self.perf.avg_fps:.1f} FPS"
        latency_str = f"Latency: {self.perf.avg_latency_ms:.2f}ms"
        drops_str = f"Drops: {self.perf.dropped_frames}"
        success_str = f"Success: {self.perf.read_success_rate:.0f}%"
        perf_line = f"║ {fps_str:22s} {latency_str:22s} {drops_str:12s} {success_str}"
        perf_line += " " * max(0, 62 - len(perf_line) + 1)
        print(perf_line + _c("║", "b_cyan"))

        # Controls
        print(_c("╟──────────────────────────────────────────────────────────────╢", "b_cyan"))
        controls = "║ [q]uit  [p]ause  [s]napshot  [r]efresh  [+]/[-] FPS"
        controls += " " * max(0, 62 - len(controls) + 1)
        print(controls + _c("║", "b_cyan"))

        # Status bar
        status = _c("║ ", "b_cyan")
        if self._paused:
            status += _c(" PAUSED ", "b_yellow")
        elif not self.scanner or not self.scanner.is_open:
            status += _c(" NO PROCESS ", "b_red")
        else:
            status += _c(" LIVE ", "b_green")
        status += f"  Frame: {self._frame_count}  Tracked: {len(self.tracked)}"
        status += " " * max(0, 62 - len(status) + 4)
        print(status + _c("║", "b_cyan"))

        print(_c("╚══════════════════════════════════════════════════════════════╝", "b_cyan"))

    def _check_keyboard(self) -> str:
        """Non-blocking keyboard check."""
        try:
            import msvcrt
            if msvcrt.kbhit():
                ch = msvcrt.getch()
                if isinstance(ch, bytes):
                    ch = ch.decode("utf-8", errors="ignore")
                return ch.lower()
        except ImportError:
            pass

        # POSIX fallback using select
        try:
            import select
            import termios
            import tty

            fd = sys.stdin.fileno()
            old_settings = termios.tcgetattr(fd)
            try:
                tty.setcbreak(fd)
                if select.select([sys.stdin], [], [], 0)[0]:
                    ch = sys.stdin.read(1)
                    return ch.lower() if ch else ""
            finally:
                termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        except Exception:
            pass

        return ""

    def run(self) -> int:
        """Run the monitor loop.

        Returns:
            Exit code (0 for clean exit).
        """
        if not self.scanner or not self.scanner.is_open:
            print(_c("[WARNING] dreamseeker.exe not found. Running in demo mode.", "yellow"))
            print(_c("          Values will display as ???\n", "dim"))
            time.sleep(1)

        self._running = True

        try:
            while self._running:
                frame_start = time.time()

                # Handle keyboard input
                key = self._check_keyboard()
                if key == "q":
                    self._running = False
                    break
                elif key == "p":
                    self._paused = not self._paused
                elif key == "s":
                    self._save_snapshot()
                elif key == "r":
                    self._change_refresh_rate()
                elif key == "+":
                    self._adjust_fps(2)
                elif key == "-":
                    self._adjust_fps(-2)

                # Read and render
                if not self._paused:
                    self._read_tracked_values()

                self._render()
                self._frame_count += 1

                # Performance tracking
                elapsed = time.time() - frame_start
                success = all(tv.current is not None for tv in self.tracked)
                self.perf.record_frame(elapsed, success)

                # Sleep to maintain frame rate
                sleep_time = self.interval - elapsed
                if sleep_time > 0:
                    time.sleep(sleep_time)

        except KeyboardInterrupt:
            pass
        finally:
            self._running = False
            print(_C["clear"] + _c("\nMonitor stopped.\n", "dim"))

        return 0

    def _save_snapshot(self) -> None:
        """Save current values to a JSON snapshot file."""
        snapshot = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "values": {},
            "combat": {
                "in_combat": self.combat.in_combat,
                "intensity": self.combat.combat_intensity.replace(_C["reset"], ""),
            },
            "performance": {
                "fps": round(self.perf.avg_fps, 1),
                "latency_ms": round(self.perf.avg_latency_ms, 2),
                "drops": self.perf.dropped_frames,
            },
        }

        for tv in self.tracked:
            snapshot["values"][tv.name] = {
                "value": tv.current,
                "type": tv.value_type,
                "changed": tv.has_changed,
                "change_count": tv.change_count,
            }

        filename = f"snapshot_{datetime.now():%Y%m%d_%H%M%S}.json"
        try:
            with open(filename, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, indent=2, default=str)
            print(_c(f"  [✓] Snapshot saved to {filename}", "green"))
        except OSError as exc:
            print(_c(f"  [X] Failed to save snapshot: {exc}", "red"))
        time.sleep(0.5)

    def _change_refresh_rate(self) -> None:
        """Interactive refresh rate change."""
        print(_C["clear"])
        print(_c("Enter new refresh rate (FPS, 1-60): ", "cyan"), end="")
        try:
            val = input().strip()
            fps = float(val)
            if 1 <= fps <= 60:
                self.refresh_rate = fps
                self.interval = 1.0 / fps
                print(_c(f"  Refresh rate set to {fps:.0f} FPS", "green"))
            else:
                print(_c("  Invalid range. Use 1-60.", "red"))
        except ValueError:
            print(_c("  Invalid number.", "red"))
        time.sleep(0.5)

    def _adjust_fps(self, delta: int) -> None:
        """Adjust FPS by a delta."""
        new_fps = max(1, min(60, self.refresh_rate + delta))
        self.refresh_rate = float(new_fps)
        self.interval = 1.0 / self.refresh_rate


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    """Main entry point for the memory monitor."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="monitor_memory",
        description="Real-time DU memory monitor",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Keyboard Controls:
  q    Quit
  p    Pause / resume
  s    Save snapshot to JSON
  r    Change refresh rate
  +/-  Adjust refresh rate
        """,
    )
    parser.add_argument(
        "calibration",
        nargs="?",
        default="calibration.json",
        help="Path to calibration JSON file (default: calibration.json)",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=10.0,
        help="Refresh rate in FPS (default: 10)",
    )
    args = parser.parse_args(argv)

    # Windows check
    if not sys.platform.startswith("win"):
        print(_c("[WARNING] This tool requires Windows for process memory access.", "yellow"))
        print(_c("          It will run in demo mode showing placeholder values.\n", "dim"))
        time.sleep(1)

    monitor = MemoryMonitor(
        calibration_path=args.calibration,
        refresh_rate=args.fps,
    )
    return monitor.run()


if __name__ == "__main__":
    sys.exit(main())
