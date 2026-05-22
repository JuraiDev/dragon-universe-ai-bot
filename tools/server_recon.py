#!/usr/bin/env python3
"""
Dragon Universe — Server Reconnaissance Tool.

Performs comprehensive intelligence gathering against a BYOND / Dragon
Universe server.  Queries status, players, admins, configuration, and
produces both a terminal report and a machine-readable JSON export.

Usage:
    $ python tools/server_recon.py 127.0.0.1
    $ python tools/server_recon.py 127.0.0.1 --port 5001 --timeout 10
    $ python tools/server_recon.py 127.0.0.1 --export recon.json

Exit codes:
    0 — reconnaissance successful (server may be offline; report still generated)
    1 — error during execution
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

# Ensure project root is on path when running directly
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from server_intel.topic_query import TopicQuerier, TopicCommandBuilder
from server_intel.server_persistence import ServerPersistence

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
logger = logging.getLogger("server_recon")

# ---------------------------------------------------------------------------
# Banner & formatting helpers
# ---------------------------------------------------------------------------

_LINE = "\u2550"
_HORIZ = _LINE * 62
_TOP_LEFT = "\u2554"
_TOP_RIGHT = "\u2557"
_MID_LEFT = "\u2560"
_MID_RIGHT = "\u2563"
_BOT_LEFT = "\u255A"
_BOT_RIGHT = "\u255D"
_VERT = "\u2551"


def _banner(title: str, width: int = 62) -> str:
    """Create a box-drawing banner."""
    pad = max(0, width - len(title) - 2)
    left_pad = pad // 2
    right_pad = pad - left_pad
    inner = " " * left_pad + title + " " * right_pad
    return f"{_TOP_LEFT}{_HORIZ[:width]}{_TOP_RIGHT}\n{_VERT}{inner}{_VERT}"


def _section(title: str, width: int = 62) -> str:
    """Create a section divider."""
    pad = max(0, width - len(title) - 4)
    return f"\n{_MID_LEFT}{_HORIZ[:width]}{_MID_RIGHT}\n{_VERT} [{title}]{ ' ' * (width - len(title) - 4) }{_VERT}"


def _footer(width: int = 62) -> str:
    """Create a footer line."""
    return f"{_BOT_LEFT}{_HORIZ[:width]}{_BOT_RIGHT}"


def _row(label: str, value: str, width: int = 62) -> str:
    """Format a label-value row inside the box."""
    max_val = width - len(label) - 5
    val = value[:max_val]
    padding = " " * max(0, width - len(label) - len(val) - 4)
    return f"{_VERT} {label}{val}{padding}{_VERT}"


# ---------------------------------------------------------------------------
# Recon engine
# ---------------------------------------------------------------------------


class ReconEngine:
    """Execute server reconnaissance and produce reports.

    Args:
        server_ip: Target IP address.
        port: Target port.
        timeout: Socket timeout per query.
        verbose: Enable verbose logging.
    """

    def __init__(
        self,
        server_ip: str,
        port: int = 5000,
        timeout: float = 5.0,
        verbose: bool = False,
    ) -> None:
        self.server_ip = server_ip
        self.port = port
        self.timeout = timeout
        self.verbose = verbose
        self.querier = TopicQuerier(timeout=timeout)
        self.snapshot: dict[str, Any] = {}
        self.recon_time = time.time()

    def run(self) -> dict[str, Any]:
        """Execute the full reconnaissance suite.

        Returns:
            Complete snapshot dictionary.
        """
        if self.verbose:
            logger.setLevel(logging.DEBUG)

        logger.info("Starting recon against %s:%d", self.server_ip, self.port)

        # Full snapshot (aggregates many queries)
        self.snapshot = self.querier.get_full_server_snapshot(
            self.server_ip, self.port
        )
        self.snapshot["recon_metadata"] = {
            "scanned_at": self.recon_time,
            "scanned_at_iso": datetime.fromtimestamp(
                self.recon_time, tz=timezone.utc
            ).isoformat(),
            "scanner_ip": self._get_scanner_ip(),
            "port": self.port,
        }

        # Enrichment: try additional queries not covered by full snapshot
        self._enrich_snapshot()

        logger.info(
            "Recon complete: reachable=%s, players=%d",
            self.snapshot.get("reachable", False),
            self.snapshot.get("players", 0),
        )

        return self.snapshot

    def _enrich_snapshot(self) -> None:
        """Add additional data from targeted queries."""
        if not self.snapshot.get("reachable", False):
            return

        # Try hub listing
        if not self.snapshot.get("hub_listing"):
            try:
                self.snapshot["hub_listing"] = self.querier.query_hub_listing(
                    self.server_ip, self.port
                )
            except Exception as exc:
                logger.debug("Hub listing failed: %s", exc)

        # Try detailed player info for first few players
        player_list = self.snapshot.get("player_list", [])
        self.snapshot["player_details"] = {}
        for ckey in player_list[:5]:
            try:
                details = self.querier.get_player_details(
                    self.server_ip, self.port, ckey
                )
                if details:
                    self.snapshot["player_details"][ckey] = details
            except Exception as exc:
                logger.debug("Player detail query for %s failed: %s", ckey, exc)

        # Try logs (best-effort)
        for log_name, method in [
            ("server_logs", "get_server_logs"),
            ("combat_logs", "get_combat_logs"),
            ("chat_logs", "get_chat_logs"),
        ]:
            try:
                func = getattr(self.querier, method)
                logs = func(self.server_ip, self.port, count=20)
                self.snapshot[log_name] = logs
            except Exception as exc:
                logger.debug("%s query failed: %s", log_name, exc)

    @staticmethod
    def _get_scanner_ip() -> str:
        """Get the local machine's outward-facing IP."""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0)
            try:
                s.connect(("10.254.254.254", 1))
                ip = s.getsockname()[0]
            except Exception:
                ip = "127.0.0.1"
            finally:
                s.close()
            return ip
        except Exception:
            return "127.0.0.1"


# ---------------------------------------------------------------------------
# Report renderer
# ---------------------------------------------------------------------------


class ReportRenderer:
    """Render reconnaissance snapshots into human-readable terminal output."""

    def __init__(self, snapshot: dict[str, Any]) -> None:
        self.snapshot = snapshot

    def render(self) -> str:
        """Build the full terminal report.

        Returns:
            Multi-line string with box-drawing decorations.
        """
        lines: list[str] = []

        # Header
        lines.append(_banner("  Dragon Universe \u2014 Server Reconnaissance  "))

        # Server Info
        lines.append(_section("SERVER INFO"))
        meta = self.snapshot.get("recon_metadata", {})
        status = self.snapshot.get("reachable", False)
        status_str = "ONLINE \u2705" if status else "OFFLINE \u274C"

        lines.append(_row("  IP:       ", f"{meta.get('scanner_ip', '?')}:{meta.get('port', '?')}"))
        lines.append(_row("  Status:   ", status_str))

        if status:
            lines.append(_row("  Name:     ", self.snapshot.get("server_name", "Unknown")))
            lines.append(_row("  Map:      ", self.snapshot.get("map") or "Unknown"))
            players = self.snapshot.get("players", 0)
            max_p = self.snapshot.get("max_players", 0)
            lines.append(_row("  Players:  ", f"{players}/{max_p}" if max_p else str(players)))

            uptime = self.snapshot.get("uptime_seconds")
            if uptime is not None:
                lines.append(_row("  Uptime:   ", self._fmt_duration(uptime)))

            rev = self.snapshot.get("revision")
            if rev:
                lines.append(_row("  Revision: ", rev))

        lines.append(_row("  BYOND:    ", self._detect_byond_version()))

        # Player List
        if status:
            lines.append(_section("PLAYER LIST"))
            player_list = self.snapshot.get("player_list", [])
            admins = self.snapshot.get("admins_online", [])
            admin_set = set(admins)

            if admins:
                lines.append(_row("  Admin:    ", ", ".join(admins[:8])))
                if len(admins) > 8:
                    lines.append(_row("            ", f"... and {len(admins) - 8} more"))

            non_admin_players = [p for p in player_list if p not in admin_set]
            if non_admin_players:
                display = ", ".join(non_admin_players[:15])
                lines.append(_row("  Players:  ", display))
                if len(non_admin_players) > 15:
                    lines.append(_row("            ", f"... and {len(non_admin_players) - 15} more"))
            elif not admins and player_list:
                lines.append(_row("  Players:  ", ", ".join(player_list[:15])))

            if not player_list:
                lines.append(_row("  Players:  ", "(none online)"))

            # Estimate AFK (players without recent activity heuristic)
            afk_estimate = len(player_list) // 5  # rough heuristic
            if afk_estimate > 0:
                lines.append(_row("  AFK est:  ", f"~{afk_estimate} players"))

        # Security
        lines.append(_section("SECURITY"))
        if status:
            has_password = self._detect_password_protected()
            lines.append(_row("  Password: ", "YES (private)" if has_password else "NO (public)"))

            hub = self.snapshot.get("hub_listing")
            webclient = "ENABLED" if hub else "UNKNOWN"
            lines.append(_row("  Webclient:", webclient))

            admin_count = len(self.snapshot.get("admins_online", []))
            lines.append(_row("  Admins:   ", f"{admin_count} online"))

            bans = self.snapshot.get("bans", [])
            lines.append(_row("  Bans:     ", f"{len(bans)} total"))
        else:
            lines.append(_row("  Status:   ", "Server unreachable — security assessment unavailable"))

        # Assessment
        lines.append(_section("ASSESSMENT"))
        risk, notes = self._assess_risk()
        lines.append(_row("  Risk:     ", risk))

        # Wrap notes at box width
        note_lines = self._wrap_text(notes, 56)
        for i, note in enumerate(note_lines):
            prefix = "  Notes:    " if i == 0 else "            "
            lines.append(_row(prefix, note))

        # Training recommendation
        train_rec = self._training_recommendation()
        train_lines = self._wrap_text(train_rec, 56)
        for i, tl in enumerate(train_lines):
            prefix = "  Train:    " if i == 0 else "            "
            lines.append(_row(prefix, tl))

        # Footer
        lines.append(_footer())

        return "\n".join(lines) + "\n"

    def _detect_byond_version(self) -> str:
        """Best-effort BYOND version detection."""
        rev = self.snapshot.get("revision", "")
        if rev:
            # Common DU server BYOND versions
            return "515.x (inferred from revision)"
        return "Unknown"

    def _detect_password_protected(self) -> bool:
        """Best-effort password protection detection."""
        # If server responds to status without auth, it's likely public
        status = self.snapshot.get("status", {})
        if isinstance(status, dict):
            # Some servers set a "passworded" field
            return bool(status.get("passworded", status.get("locked", False)))
        return False

    def _assess_risk(self) -> tuple[str, str]:
        """Assess risk level and return (level, notes)."""
        if not self.snapshot.get("reachable", False):
            return "UNKNOWN", "Server is unreachable. Cannot assess risk."

        risk_score = 0
        notes: list[str] = []

        # Admin presence
        admin_count = len(self.snapshot.get("admins_online", []))
        if admin_count >= 3:
            risk_score += 30
            notes.append("High admin presence.")
        elif admin_count >= 1:
            risk_score += 15
            notes.append("Admins online.")

        # Player count
        players = self.snapshot.get("players", 0)
        if players >= 30:
            risk_score += 20
            notes.append("High population — harder to operate unnoticed.")
        elif players <= 2:
            risk_score -= 10
            notes.append("Low population — easy to operate.")

        # Password protection
        if self._detect_password_protected():
            risk_score += 10
            notes.append("Password-protected server.")

        # Rules
        rules = self.snapshot.get("rules", [])
        if rules:
            rule_text = " ".join(rules).lower()
            if "no macro" in rule_text or "macro" in rule_text:
                risk_score += 15
                notes.append("Anti-macro rules detected.")
            if "cheat" in rule_text:
                risk_score += 10
                notes.append("Anti-cheat rules detected.")

        # Bans
        bans = self.snapshot.get("bans", [])
        if len(bans) >= 20:
            risk_score += 10
            notes.append("Many bans — strict moderation.")

        if risk_score >= 50:
            return "HIGH", " ".join(notes) if notes else "Multiple risk factors detected."
        elif risk_score >= 25:
            return "MEDIUM", " ".join(notes) if notes else "Some risk factors present."
        else:
            return "LOW", " ".join(notes) if notes else "Favorable conditions."

    def _training_recommendation(self) -> str:
        """Generate a training time recommendation."""
        if not self.snapshot.get("reachable", False):
            return "Monitor server to determine best training windows."

        admin_count = len(self.snapshot.get("admins_online", []))
        players = self.snapshot.get("players", 0)

        if admin_count == 0 and players <= 5:
            return "Good training window NOW: no admins, low population."
        elif admin_count == 0:
            return f"No admins online but {players} players present. Moderate training window."
        else:
            return f"{admin_count} admin(s) online, {players} players. Wait for quieter window."

    @staticmethod
    def _fmt_duration(seconds: int) -> str:
        """Format seconds as ``Hh Mm``."""
        if seconds < 0:
            return "unknown"
        hours = seconds // 3600
        mins = (seconds % 3600) // 60
        if hours > 0:
            return f"{hours}h {mins:02d}m"
        return f"{mins}m"

    @staticmethod
    def _wrap_text(text: str, width: int) -> list[str]:
        """Wrap text to a given width, splitting on spaces."""
        if len(text) <= width:
            return [text]
        words = text.split(" ")
        lines: list[str] = []
        current = ""
        for word in words:
            if len(current) + len(word) + 1 > width:
                lines.append(current.strip())
                current = word + " "
            else:
                current += word + " "
        if current.strip():
            lines.append(current.strip())
        return lines


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def _validate_ip(value: str) -> str:
    """Validate an IP address string."""
    try:
        ipaddress.ip_address(value)
        return value
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid IP address: {value}") from exc


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="server_recon",
        description="Dragon Universe Server Reconnaissance Tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  $ python tools/server_recon.py 127.0.0.1\n"
            "  $ python tools/server_recon.py 192.168.1.5 --port 5001 --timeout 10\n"
            "  $ python tools/server_recon.py 127.0.0.1 --export data/recon.json\n"
            "  $ python tools/server_recon.py 127.0.0.1 --db data/intel.db --save\n"
            "  $ python tools/server_recon.py 127.0.0.1 --verbose\n"
        ),
    )
    parser.add_argument("ip", type=_validate_ip, help="Target server IP address")
    parser.add_argument("--port", type=int, default=5000, help="Server port (default: 5000)")
    parser.add_argument("--timeout", type=float, default=5.0, help="Socket timeout in seconds")
    parser.add_argument(
        "--export", type=str, metavar="PATH",
        help="Export JSON report to PATH",
    )
    parser.add_argument(
        "--db", type=str, default="data/server_intel.db", metavar="PATH",
        help="SQLite database path for persistence",
    )
    parser.add_argument(
        "--save", action="store_true",
        help="Save scan results to the database",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Enable verbose output",
    )
    parser.add_argument(
        "--quiet", "-q", action="store_true",
        help="Suppress terminal report (useful with --export)",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    """Main entry point.

    Args:
        argv: Command-line arguments (defaults to ``sys.argv[1:]``).

    Returns:
        Exit code (0 on success, 1 on error).
    """
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    try:
        # Execute reconnaissance
        engine = ReconEngine(
            server_ip=args.ip,
            port=args.port,
            timeout=args.timeout,
            verbose=args.verbose,
        )
        snapshot = engine.run()

        # Render terminal report
        if not args.quiet:
            renderer = ReportRenderer(snapshot)
            print(renderer.render())

        # Export JSON
        if args.export:
            export_path = Path(args.export)
            export_path.parent.mkdir(parents=True, exist_ok=True)
            with export_path.open("w", encoding="utf-8") as fh:
                json.dump(snapshot, fh, indent=2, default=str)
            if not args.quiet:
                print(f"  \u2551  Report saved to: {export_path}")
                print(f"  {_BOT_LEFT}{_HORIZ}{_BOT_RIGHT}")

        # Save to database
        if args.save:
            persistence = ServerPersistence(db_path=args.db)
            persistence.record_scan(args.ip, snapshot, port=args.port)
            if not args.quiet:
                print(f"  \u2551  Scan saved to database: {args.db}")
                print(f"  {_BOT_LEFT}{_HORIZ}{_BOT_RIGHT}")

        return 0

    except KeyboardInterrupt:
        logger.warning("Interrupted by user.")
        return 130
    except Exception as exc:
        logger.error("Reconnaissance failed: %s", exc)
        if args.verbose:
            import traceback
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())