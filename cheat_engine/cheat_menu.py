"""
cheat_menu.py — Interactive cheat menu (terminal UI) for Dragon Universe.

Provides the :class:`CheatMenu` and :class:`Cheat` dataclass for toggling
cheats on/off via a terminal interface.  Each cheat has a risk level
(low/high) indicating how detectable it is.

The menu displays all registered cheats with their status, description,
and risk level.  Users can toggle individual cheats or apply presets.

Example::
    scanner = ProcessScanner()
    scanner.auto_attach("dreamseeker.exe")

    writer = MemoryWriter(scanner)
    patcher = MemoryPatcher(writer, extractor)
    speed = SpeedHack(scanner)
    cooldowns = CooldownRemover(scanner, patcher)

    menu = CheatMenu(patcher, speed, cooldowns)
    menu.show_menu()          # interactive display
    menu.toggle_cheat("god_mode")
    menu.toggle_cheat("speed_5x")
"""

from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from cheat_engine.cooldown_remover import CooldownRemover
    from cheat_engine.memory_writer import MemoryPatcher
    from cheat_engine.speed_hack import SpeedHack

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Cheat dataclass
# ---------------------------------------------------------------------------


@dataclass
class Cheat:
    """A single cheat definition.

    Attributes:
        name: Human-readable display name (e.g. ``"God Mode"``).
        action: Callable to execute when the cheat is toggled on.
            Signature: ``action(enable: bool) -> bool`` or ``action() -> bool``.
        description: Human-readable explanation of what the cheat does.
        params: List of parameter names if the cheat requires user input.
        risky: If ``True``, the cheat is more detectable by anti-cheat.
        enabled: Current enabled state.
        category: Category for grouping (e.g. ``"combat"``, ``"speed"``, ``"utility"``).
        last_result: Result of the most recent toggle attempt.
        toggle_count: Number of times this cheat has been toggled.
    """

    name: str
    action: Callable[..., bool] | None
    description: str
    params: list[str] = field(default_factory=list)
    risky: bool = False
    enabled: bool = False
    category: str = "general"
    last_result: bool = False
    toggle_count: int = 0

    def toggle(self) -> bool:
        """Toggle the cheat on/off.

        Calls the action with the new enable state (for actions that accept
        an ``enable`` parameter) or calls it directly (for parameterless actions).

        Returns:
            ``True`` if the action succeeded.
        """
        if self.action is None:
            logger.warning("Cheat '%s' has no action", self.name)
            return False

        self.enabled = not self.enabled
        self.toggle_count += 1

        try:
            import inspect

            sig = inspect.signature(self.action)
            if len(sig.parameters) >= 1:
                self.last_result = self.action(self.enabled)
            else:
                self.last_result = self.action()
        except Exception as exc:
            logger.error("Cheat '%s' toggle failed: %s", self.name, exc)
            self.last_result = False
            self.enabled = not self.enabled  # revert

        return self.last_result

    def enable(self) -> bool:
        """Enable the cheat (if not already enabled)."""
        if not self.enabled:
            return self.toggle()
        return True

    def disable(self) -> bool:
        """Disable the cheat (if not already disabled)."""
        if self.enabled:
            return self.toggle()
        return True

    def __repr__(self) -> str:
        return (
            f"Cheat({self.name!r}, enabled={self.enabled}, risky={self.risky})"
        )


# ---------------------------------------------------------------------------
# CheatMenu
# ---------------------------------------------------------------------------


class CheatMenu:
    """Interactive cheat menu (terminal UI). Toggle cheats on/off.

    Provides a text-based interface for managing all available cheats.
    Cheats are organized by category with risk indicators.

    Attributes:
        patcher: The :class:`MemoryPatcher` for stat/health/ki modifications.
        speed: The :class:`SpeedHack` for speed manipulation.
        cooldowns: The :class:`CooldownRemover` for cooldown management.
        cheats: Dict mapping cheat ID -> :class:`Cheat` instance.
    """

    # ANSI color codes for terminal output
    _GREEN = "\033[92m"
    _RED = "\033[91m"
    _YELLOW = "\033[93m"
    _CYAN = "\033[96m"
    _BOLD = "\033[1m"
    _RESET = "\033[0m"
    _DIM = "\033[2m"

    def __init__(
        self,
        patcher: MemoryPatcher,
        speed: SpeedHack,
        cooldowns: CooldownRemover,
    ) -> None:
        self.patcher: MemoryPatcher = patcher
        self.speed: SpeedHack = speed
        self.cooldowns: CooldownRemover = cooldowns
        self.cheats: dict[str, Cheat] = {}
        self._categories: dict[str, list[str]] = {}
        self._register_cheats()
        logger.info(
            "CheatMenu initialized (%d cheats registered)", len(self.cheats)
        )

    # ── Cheat registration ──

    def _register_cheats(self) -> None:
        """Register all available cheats.

        Populates :attr:`cheats` with pre-defined cheat definitions for
        Dragon Universe.
        """
        cheat_defs: list[Cheat] = [
            # ---- Combat ----
            Cheat(
                name="God Mode",
                action=self.patcher.god_mode,
                description="Set health/ki to max, prevent death",
                risky=True,
                category="combat",
            ),
            Cheat(
                name="One-Shot Mode",
                action=self.patcher.one_shot_mode,
                description="Max offense stats — one-shot enemies",
                risky=True,
                category="combat",
            ),
            Cheat(
                name="Max Stats",
                action=self.patcher.max_all,
                description="Max all stats, BP, health, ki",
                risky=True,
                category="combat",
            ),
            Cheat(
                name="Set Health",
                action=lambda: self.patcher.set_health(999999),
                description="Set health to 999,999",
                risky=False,
                category="combat",
            ),
            Cheat(
                name="Set Ki",
                action=lambda: self.patcher.set_ki(999999),
                description="Set ki to 999,999",
                risky=False,
                category="combat",
            ),
            Cheat(
                name="Set BP",
                action=None,  # requires param
                description="Set Battle Power",
                params=["amount"],
                risky=True,
                category="combat",
            ),
            Cheat(
                name="Set Tier",
                action=None,  # requires param
                description="Set Power Tier (1-50)",
                params=["tier"],
                risky=True,
                category="combat",
            ),
            Cheat(
                name="Set Zenni",
                action=None,  # requires param
                description="Set zenni amount",
                params=["amount"],
                risky=False,
                category="combat",
            ),

            # ---- Speed ----
            Cheat(
                name="2x Speed",
                action=lambda: self.speed.set_speed_multiplier(2.0),
                description="Double game speed",
                risky=False,
                category="speed",
            ),
            Cheat(
                name="5x Speed",
                action=lambda: self.speed.set_speed_multiplier(5.0),
                description="5x game speed",
                risky=True,
                category="speed",
            ),
            Cheat(
                name="10x Speed",
                action=lambda: self.speed.set_speed_multiplier(10.0),
                description="10x game speed (unstable)",
                risky=True,
                category="speed",
            ),
            Cheat(
                name="Reset Speed",
                action=self.speed.reset_speed,
                description="Restore normal game speed",
                risky=False,
                category="speed",
            ),
            Cheat(
                name="Speed Up Training",
                action=lambda: self.speed.speed_up_training(5.0),
                description="5x training speed for faster BP",
                risky=True,
                category="speed",
            ),
            Cheat(
                name="Speed Up Movement",
                action=lambda: self.speed.speed_up_movement(2.0),
                description="2x movement speed",
                risky=False,
                category="speed",
            ),
            Cheat(
                name="Instant Actions",
                action=self.speed.instant_actions,
                description="Remove all action delays",
                risky=True,
                category="speed",
            ),

            # ---- Cooldowns ----
            Cheat(
                name="No Cooldowns",
                action=self.cooldowns.remove_all_cooldowns,
                description="Remove all ability cooldowns",
                risky=True,
                category="cooldown",
            ),
            Cheat(
                name="No Teleport CD",
                action=self.cooldowns.remove_teleport_cooldown,
                description="Remove teleport cooldown",
                risky=True,
                category="cooldown",
            ),
            Cheat(
                name="No Transform CD",
                action=self.cooldowns.remove_transformation_cooldown,
                description="Remove transformation cooldown",
                risky=True,
                category="cooldown",
            ),
            Cheat(
                name="Reduce Cooldowns 90%",
                action=lambda: self.cooldowns.reduce_cooldowns(0.1),
                description="Reduce all cooldowns to 10%",
                risky=False,
                category="cooldown",
            ),

            # ---- Utility ----
            Cheat(
                name="Teleport",
                action=None,  # requires params
                description="Teleport to coordinates (x, y, z)",
                params=["x", "y", "z"],
                risky=True,
                category="utility",
            ),
            Cheat(
                name="Set All Stats",
                action=lambda: self.patcher.set_all_stats(999999),
                description="Set all 7 combat stats to 999,999",
                risky=True,
                category="utility",
            ),
        ]

        # Register each cheat with a unique ID
        for cheat in cheat_defs:
            cheat_id = self._cheat_id(cheat.name)
            self.cheats[cheat_id] = cheat
            self._categories.setdefault(cheat.category, []).append(cheat_id)

    @staticmethod
    def _cheat_id(name: str) -> str:
        """Convert a display name to a cheat ID (lowercase, no spaces)."""
        return name.lower().replace(" ", "_").replace("-", "_")

    # ── Menu display ──

    def show_menu(self) -> None:
        """Display the interactive cheat menu.

        Prints a formatted list of all cheats with their current status,
        risk level, and descriptions.  This is a static display — use
        :meth:`run_interactive` for an interactive prompt.
        """
        print()
        print(self._BOLD + "=" * 60 + self._RESET)
        print(self._BOLD + "        DRAGON UNIVERSE CHEAT MENU" + self._RESET)
        print(self._BOLD + "=" * 60 + self._RESET)

        risk = self.get_risk_level()
        risk_color = self._GREEN if risk == "LOW" else self._YELLOW if risk == "MEDIUM" else self._RED
        print(f"  Active: {self._count_active()}/{len(self.cheats)}  |  Risk: {risk_color}{risk}{self._RESET}")
        print()

        for category, cheat_ids in self._categories.items():
            cat_display = category.upper()
            print(f"  {self._CYAN}[{cat_display}]{self._RESET}")
            print(f"  {'-' * 50}")

            for cid in cheat_ids:
                cheat = self.cheats[cid]
                status = self._GREEN + "ON " + self._RESET if cheat.enabled else self._DIM + "OFF" + self._RESET
                risk_icon = self._RED + "[!]" + self._RESET if cheat.risky else "   "
                params = f" ({', '.join(cheat.params)})" if cheat.params else ""

                line = f"  [{status}] {risk_icon} {self._BOLD}{cheat.name}{self._RESET}{self._DIM}{params}{self._RESET}"
                print(line)
                print(f"       {self._DIM}{cheat.description}{self._RESET}")

            print()

        print(f"  {self._DIM}Type toggle('cheat_name') to enable/disable{self._RESET}")
        print(f"  {self._DIM}Type disable_all() to turn everything off{self._RESET}")
        print()

    def run_interactive(self) -> None:
        """Run an interactive command loop for toggling cheats.

        Reads commands from stdin until 'quit' or 'exit' is entered.
        Commands: ``toggle <name>``, ``enable <name>``, ``disable <name>``,
        ``all``, ``none``, ``status``, ``quit``.
        """
        print("\nInteractive cheat menu. Type 'help' for commands, 'quit' to exit.\n")

        while True:
            try:
                cmd = input("cheat> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if not cmd:
                continue

            parts = cmd.split()
            action = parts[0].lower()
            args = parts[1:]

            if action in ("quit", "exit", "q"):
                break
            elif action == "help":
                self._print_help()
            elif action == "menu":
                self.show_menu()
            elif action in ("toggle", "t"):
                self._cmd_toggle(args)
            elif action == "enable":
                self._cmd_enable(args)
            elif action == "disable":
                self._cmd_disable(args)
            elif action in ("all", "max"):
                self._enable_all()
            elif action in ("none", "clear", "reset"):
                self.disable_all()
            elif action == "status":
                self._print_status()
            elif action == "risk":
                print(f"Current risk level: {self.get_risk_level()}")
            else:
                print(f"Unknown command: '{action}'. Type 'help' for usage.")

    def _print_help(self) -> None:
        """Print help text for the interactive menu."""
        help_text = """
Commands:
  toggle <name>     Toggle a cheat on/off
  enable <name>     Enable a cheat
  disable <name>    Disable a cheat
  all / max         Enable all non-risky cheats
  none / clear      Disable all cheats
  menu              Show the full cheat menu
  status            Show active cheat summary
  risk              Show current risk level
  help              Show this help
  quit / exit       Exit the menu

Examples:
  toggle god_mode
  enable 2x_speed
  disable max_stats
"""
        print(help_text)

    def _cmd_toggle(self, args: list[str]) -> None:
        """Handle the 'toggle' command."""
        if not args:
            print("Usage: toggle <cheat_name>")
            return
        name = args[0].lower()
        result = self.toggle_cheat(name)
        if result:
            cheat = self.cheats.get(name)
            status = "ENABLED" if (cheat and cheat.enabled) else "DISABLED"
            print(f"  {status}: {name}")
        else:
            print(f"  FAILED: {name}")

    def _cmd_enable(self, args: list[str]) -> None:
        """Handle the 'enable' command."""
        if not args:
            print("Usage: enable <cheat_name>")
            return
        name = args[0].lower()
        cheat = self.cheats.get(name)
        if cheat is None:
            print(f"  Unknown cheat: '{name}'")
            return
        result = cheat.enable()
        print(f"  {'ENABLED' if result else 'FAILED'}: {name}")

    def _cmd_disable(self, args: list[str]) -> None:
        """Handle the 'disable' command."""
        if not args:
            print("Usage: disable <cheat_name>")
            return
        name = args[0].lower()
        cheat = self.cheats.get(name)
        if cheat is None:
            print(f"  Unknown cheat: '{name}'")
            return
        result = cheat.disable()
        print(f"  {'DISABLED' if result else 'FAILED'}: {name}")

    def _enable_all(self) -> None:
        """Enable all non-risky cheats."""
        enabled = 0
        failed = 0
        for cid, cheat in self.cheats.items():
            if not cheat.risky and not cheat.enabled:
                if cheat.toggle():
                    enabled += 1
                else:
                    failed += 1
        print(f"  Enabled {enabled} safe cheats ({failed} failed)")

    def _print_status(self) -> None:
        """Print a compact status summary."""
        active = self.get_active_cheats()
        if not active:
            print("  No active cheats")
            return
        print(f"  Active cheats ({len(active)}):")
        for name in active:
            cheat = self.cheats.get(name)
            if cheat:
                risk = "RISKY" if cheat.risky else "safe"
                print(f"    - {cheat.name} ({risk})")

    # ── Cheat control ──

    def toggle_cheat(self, name: str) -> bool:
        """Toggle a cheat by its ID or display name.

        Args:
            name: Cheat ID (e.g. ``"god_mode"``) or display name
                (e.g. ``"God Mode"``).

        Returns:
            ``True`` if the cheat was found and toggled successfully.
        """
        cheat = self._find_cheat(name)
        if cheat is None:
            logger.warning("toggle_cheat: unknown cheat '%s'", name)
            return False

        result = cheat.toggle()
        logger.info(
            "Cheat '%s' -> %s (%s)",
            cheat.name,
            "ON" if cheat.enabled else "OFF",
            "OK" if result else "FAILED",
        )
        return result

    def is_enabled(self, name: str) -> bool:
        """Return ``True`` if the named cheat is currently enabled.

        Args:
            name: Cheat ID or display name.

        Returns:
            ``True`` if the cheat exists and is enabled.
        """
        cheat = self._find_cheat(name)
        return cheat.enabled if cheat else False

    def get_active_cheats(self) -> list[str]:
        """Return a list of IDs for all currently enabled cheats.

        Returns:
            List of enabled cheat IDs.
        """
        return [cid for cid, c in self.cheats.items() if c.enabled]

    def disable_all(self) -> None:
        """Disable all currently enabled cheats and restore memory."""
        active = self.get_active_cheats()
        if not active:
            return

        # First disable each cheat
        for cid in active:
            cheat = self.cheats[cid]
            try:
                cheat.disable()
            except Exception as exc:
                logger.error("disable_all: '%s' error: %s", cid, exc)

        # Then restore all memory patches
        try:
            self.patcher.writer.restore_all()
        except Exception as exc:
            logger.error("disable_all: restore_all failed: %s", exc)

        # Reset speed
        try:
            self.speed.reset_speed()
        except Exception as exc:
            logger.error("disable_all: speed reset failed: %s", exc)

        logger.info("All cheats disabled (%d were active)", len(active))

    def get_risk_level(self) -> str:
        """Calculate the overall risk level from active cheats.

        Returns:
            ``"LOW"`` — no risky cheats active.
            ``"MEDIUM"`` — 1-2 risky cheats active.
            ``"HIGH"`` — 3+ risky cheats active.
        """
        active_risky = sum(
            1 for cid in self.get_active_cheats() if self.cheats[cid].risky
        )
        if active_risky == 0:
            return "LOW"
        elif active_risky <= 2:
            return "MEDIUM"
        else:
            return "HIGH"

    def execute_with_params(self, name: str, **kwargs: Any) -> bool:
        """Execute a cheat that requires parameters.

        Args:
            name: Cheat ID or display name.
            **kwargs: Parameter values for the cheat.

        Returns:
            ``True`` on success.
        """
        cheat = self._find_cheat(name)
        if cheat is None:
            return False

        if not cheat.params:
            logger.warning("Cheat '%s' does not take parameters", name)
            return cheat.toggle()

        # Build parameter-specific action
        if cheat.name == "Set BP":
            amount = int(kwargs.get("amount", 999999))
            return self.patcher.set_bp(amount)
        elif cheat.name == "Set Tier":
            tier = int(kwargs.get("tier", 50))
            return self.patcher.set_tier(tier)
        elif cheat.name == "Set Zenni":
            amount = int(kwargs.get("amount", 999999))
            return self.patcher.set_zenni(amount)
        elif cheat.name == "Teleport":
            x = int(kwargs.get("x", 0))
            y = int(kwargs.get("y", 0))
            z = int(kwargs.get("z", 0))
            return self.patcher.set_location(x, y, z)

        logger.warning("No param handler for '%s'", cheat.name)
        return False

    # ── Presets ──

    def apply_preset(self, preset_name: str) -> bool:
        """Apply a named cheat preset.

        Available presets:
        - ``"safe"``: Enable only low-risk cheats (speed 2x, reduce cooldowns).
        - ``"aggressive"``: Enable all combat + speed + cooldown cheats.
        - ``"grinder"``: Speed up training and reduce cooldowns for grinding.
        - ``"pvp"``: One-shot mode + max stats + no cooldowns.

        Args:
            preset_name: Name of the preset to apply.

        Returns:
            ``True`` if any cheat was enabled.
        """
        presets: dict[str, list[str]] = {
            "safe": ["2x_speed", "reduce_cooldowns_90%", "speed_up_movement"],
            "aggressive": [
                "god_mode",
                "max_stats",
                "5x_speed",
                "no_cooldowns",
                "one_shot_mode",
            ],
            "grinder": [
                "speed_up_training",
                "reduce_cooldowns_90%",
                "2x_speed",
                "set_health",
                "set_ki",
            ],
            "pvp": [
                "one_shot_mode",
                "max_stats",
                "no_cooldowns",
                "no_teleport_cd",
                "no_transform_cd",
            ],
        }

        cheat_ids = presets.get(preset_name)
        if cheat_ids is None:
            logger.error("Unknown preset: '%s'. Available: %s", preset_name, list(presets.keys()))
            return False

        enabled = 0
        for cid in cheat_ids:
            cheat = self.cheats.get(cid)
            if cheat and not cheat.enabled:
                if cheat.toggle():
                    enabled += 1

        logger.info("Applied preset '%s': %d/%d cheats enabled", preset_name, enabled, len(cheat_ids))
        return enabled > 0

    # ── Internal helpers ──

    def _find_cheat(self, name: str) -> Cheat | None:
        """Find a cheat by ID or display name (case-insensitive).

        Args:
            name: Cheat ID or display name.

        Returns:
            The :class:`Cheat` instance, or ``None`` if not found.
        """
        name_lower = name.lower().strip()

        # Direct ID lookup
        if name_lower in self.cheats:
            return self.cheats[name_lower]

        # Try display name lookup
        for cheat in self.cheats.values():
            if cheat.name.lower() == name_lower:
                return cheat

        # Fuzzy: partial match on ID
        matches = [cid for cid in self.cheats if name_lower in cid]
        if len(matches) == 1:
            return self.cheats[matches[0]]

        return None

    def _count_active(self) -> int:
        """Return the number of currently enabled cheats."""
        return sum(1 for c in self.cheats.values() if c.enabled)

    def get_cheat_info(self) -> dict[str, dict[str, Any]]:
        """Return detailed info for all cheats.

        Returns:
            Dict mapping cheat ID -> info dict.
        """
        info: dict[str, dict[str, Any]] = {}
        for cid, cheat in self.cheats.items():
            info[cid] = {
                "name": cheat.name,
                "description": cheat.description,
                "category": cheat.category,
                "risky": cheat.risky,
                "enabled": cheat.enabled,
                "params": cheat.params,
                "toggle_count": cheat.toggle_count,
                "last_result": cheat.last_result,
            }
        return info

    def __repr__(self) -> str:
        return (
            f"CheatMenu(cheats={len(self.cheats)}, "
            f"active={self._count_active()}, "
            f"risk={self.get_risk_level()})"
        )
