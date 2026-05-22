"""
Persistent storage and historical analysis for server intelligence.

Uses SQLite (standard library) to store scan results, player counts,
admin activity, and derived analytics.  Enables long-term trend analysis,
optimal training time calculation, and player targeting.

Example:
    >>> pers = ServerPersistence("data/server_intel.db")
    >>> pers.record_scan("127.0.0.1", {"players": 12, "name": "DU Test"})
    >>> trend = pers.get_player_trend("127.0.0.1", hours=24)
"""

from __future__ import annotations

import json
import logging
import sqlite3
import statistics
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator, Optional

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SQL schema
# ---------------------------------------------------------------------------

_SCHEMA_SQL = """
-- Server scan results (full snapshots)
CREATE TABLE IF NOT EXISTS server_scans (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    server_ip   TEXT NOT NULL,
    port        INTEGER NOT NULL DEFAULT 5000,
    scanned_at  REAL NOT NULL,  -- Unix timestamp
    players     INTEGER NOT NULL DEFAULT 0,
    max_players INTEGER NOT NULL DEFAULT 0,
    server_name TEXT,
    map_name    TEXT,
    revision    TEXT,
    uptime_secs INTEGER,
    admins_online TEXT,  -- JSON list
    player_list   TEXT,  -- JSON list
    raw_data      TEXT,  -- Full snapshot JSON
    reachable     INTEGER NOT NULL DEFAULT 1
);

-- Player count over time (lightweight time-series)
CREATE TABLE IF NOT EXISTS player_counts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    server_ip  TEXT NOT NULL,
    port       INTEGER NOT NULL DEFAULT 5000,
    recorded_at REAL NOT NULL,
    player_count INTEGER NOT NULL DEFAULT 0,
    max_players  INTEGER NOT NULL DEFAULT 0
);

-- Admin presence snapshots
CREATE TABLE IF NOT EXISTS admin_presence (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    server_ip   TEXT NOT NULL,
    port        INTEGER NOT NULL DEFAULT 5000,
    recorded_at REAL NOT NULL,
    admin_ckey  TEXT NOT NULL
);

-- Player sightings (for playtime estimation)
CREATE TABLE IF NOT EXISTS player_sightings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    server_ip   TEXT NOT NULL,
    port        INTEGER NOT NULL DEFAULT 5000,
    ckey        TEXT NOT NULL,
    first_seen  REAL NOT NULL,
    last_seen   REAL NOT NULL,
    session_count INTEGER NOT NULL DEFAULT 1
);

-- Server events (detected anomalies)
CREATE TABLE IF NOT EXISTS server_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    server_ip    TEXT NOT NULL,
    port         INTEGER NOT NULL DEFAULT 5000,
    detected_at  REAL NOT NULL,
    event_type   TEXT NOT NULL,
    description  TEXT,
    event_data   TEXT  -- JSON
);

-- Indexes for common queries
CREATE INDEX IF NOT EXISTS idx_scans_ip ON server_scans(server_ip, port);
CREATE INDEX IF NOT EXISTS idx_scans_time ON server_scans(scanned_at);
CREATE INDEX IF NOT EXISTS idx_players_ip_time ON player_counts(server_ip, port, recorded_at);
CREATE INDEX IF NOT EXISTS idx_admins_ip ON admin_presence(server_ip, port, recorded_at);
CREATE INDEX IF NOT EXISTS idx_sightings_ckey ON player_sightings(server_ip, ckey);
CREATE INDEX IF NOT EXISTS idx_events_ip ON server_events(server_ip, port, detected_at);
"""


# ---------------------------------------------------------------------------
# ServerPersistence
# ---------------------------------------------------------------------------


class ServerPersistence:
    """Store and retrieve server intelligence over time.

    Manages a SQLite database with tables for scans, player counts,
    admin presence, player sightings, and server events.  All methods
    are thread-safe via connection-per-call pattern.

    Args:
        db_path: Path to the SQLite database file.  Parent directories
            are created automatically.
    """

    def __init__(self, db_path: str = "data/server_intel.db") -> None:
        self.db_path = db_path  # keep as string for :memory: detection
        if db_path != ":memory:":
            path_obj = Path(db_path)
            path_obj.parent.mkdir(parents=True, exist_ok=True)
        # For in-memory databases we need a persistent connection
        self._memory_conn: Optional[sqlite3.Connection] = None
        if db_path == ":memory:":
            self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._memory_conn.row_factory = sqlite3.Row
            self._memory_conn.executescript(_SCHEMA_SQL)
            self._memory_conn.commit()
        self._ensure_schema()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection, None, None]:
        """Yield a SQLite connection with row factory."""
        if self._memory_conn is not None:
            yield self._memory_conn
            return

        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        """Create tables and indexes if they do not exist."""
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)
        logger.debug("Schema ensured at %s", self.db_path)

    @staticmethod
    def _now() -> float:
        """Return current Unix timestamp."""
        return time.time()

    # ------------------------------------------------------------------
    # Recording methods
    # ------------------------------------------------------------------

    def record_scan(self, server_ip: str, data: dict[str, Any], port: int = 5000) -> None:
        """Record a server scan result.

        Args:
            server_ip: IP address of the scanned server.
            data: Snapshot dictionary (from ``get_full_server_snapshot``).
            port: Server port number.
        """
        now = self._now()
        reachable = 1 if data.get("reachable", False) else 0
        players = int(data.get("players", 0))
        max_players = int(data.get("max_players", 0))
        server_name = str(data.get("server_name", "") or "")[:200]
        map_name = str(data.get("map") or "")[:100]
        revision = str(data.get("revision") or "")[:100]
        uptime = data.get("uptime_seconds")
        admins_online = json.dumps(data.get("admins_online", [])[:100])
        player_list = json.dumps(data.get("player_list", [])[:500])
        raw_data = json.dumps(data, default=str)[:10000]

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO server_scans
                    (server_ip, port, scanned_at, players, max_players,
                     server_name, map_name, revision, uptime_secs,
                     admins_online, player_list, raw_data, reachable)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    server_ip, port, now, players, max_players,
                    server_name, map_name, revision, uptime,
                    admins_online, player_list, raw_data, reachable,
                ),
            )

        # Also record lightweight player count
        self.record_player_count(server_ip, players, max_players, now, port)

        # Record admin presence
        for admin in data.get("admins_online", []):
            self._record_admin_presence(server_ip, admin, now, port)

        # Record player sightings for playtime estimation
        for ckey in data.get("player_list", []):
            self._record_player_sighting(server_ip, ckey, now, port)

        logger.debug("Recorded scan for %s:%d (players=%d)", server_ip, port, players)

    def record_player_count(
        self,
        server_ip: str,
        count: int,
        max_players: int = 0,
        timestamp: Optional[float] = None,
        port: int = 5000,
    ) -> None:
        """Record player count at a point in time.

        Args:
            server_ip: Server IP address.
            count: Number of online players.
            max_players: Server capacity.
            timestamp: Unix timestamp (default now).
            port: Server port.
        """
        ts = timestamp or self._now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO player_counts (server_ip, port, recorded_at, player_count, max_players)
                VALUES (?, ?, ?, ?, ?)
                """,
                (server_ip, port, ts, count, max_players),
            )

    def _record_admin_presence(
        self, server_ip: str, admin_ckey: str, timestamp: float, port: int = 5000
    ) -> None:
        """Record a single admin being present.

        Args:
            server_ip: Server IP address.
            admin_ckey: Admin BYOND key.
            timestamp: Unix timestamp.
            port: Server port.
        """
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO admin_presence (server_ip, port, recorded_at, admin_ckey)
                VALUES (?, ?, ?, ?)
                """,
                (server_ip, port, timestamp, admin_ckey),
            )

    def _record_player_sighting(
        self, server_ip: str, ckey: str, timestamp: float, port: int = 5000
    ) -> None:
        """Record (or update) a player sighting for playtime estimation.

        Args:
            server_ip: Server IP address.
            ckey: Player BYOND key.
            timestamp: Unix timestamp.
            port: Server port.
        """
        safe_ckey = "".join(ch for ch in ckey if ch.isalnum() or ch in "_-")[:100]
        with self._connect() as conn:
            # Check for existing record
            row = conn.execute(
                """
                SELECT id, last_seen, session_count FROM player_sightings
                WHERE server_ip = ? AND port = ? AND ckey = ?
                ORDER BY last_seen DESC LIMIT 1
                """,
                (server_ip, port, safe_ckey),
            ).fetchone()

            if row is not None:
                # Update existing
                gap = timestamp - row["last_seen"]
                new_sessions = row["session_count"] + (1 if gap > 1800 else 0)  # 30 min gap
                conn.execute(
                    """
                    UPDATE player_sightings
                    SET last_seen = ?, session_count = ?
                    WHERE id = ?
                    """,
                    (timestamp, new_sessions, row["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO player_sightings
                        (server_ip, port, ckey, first_seen, last_seen, session_count)
                    VALUES (?, ?, ?, ?, ?, 1)
                    """,
                    (server_ip, port, safe_ckey, timestamp, timestamp),
                )

    def record_event(
        self,
        server_ip: str,
        event_type: str,
        description: str = "",
        event_data: Optional[dict[str, Any]] = None,
        port: int = 5000,
    ) -> None:
        """Record a detected server event.

        Args:
            server_ip: Server IP address.
            event_type: Classification string (e.g. ``"MASS_DISCONNECT"``).
            description: Human-readable description.
            event_data: Optional structured data dict.
            port: Server port.
        """
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO server_events
                    (server_ip, port, detected_at, event_type, description, event_data)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    server_ip, port, self._now(), event_type, description,
                    json.dumps(event_data or {}, default=str),
                ),
            )

    # ------------------------------------------------------------------
    # Query methods
    # ------------------------------------------------------------------

    def get_player_trend(
        self, server_ip: str, hours: int = 24, port: int = 5000
    ) -> list[dict[str, Any]]:
        """Get player count trend over time.

        Args:
            server_ip: Server IP address.
            hours: Number of hours to look back.
            port: Server port.

        Returns:
            List of dicts with ``timestamp``, ``player_count``, ``max_players``.
        """
        cutoff = self._now() - (hours * 3600)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT recorded_at, player_count, max_players
                FROM player_counts
                WHERE server_ip = ? AND port = ? AND recorded_at >= ?
                ORDER BY recorded_at ASC
                """,
                (server_ip, port, cutoff),
            ).fetchall()

        return [
            {
                "timestamp": row["recorded_at"],
                "datetime": datetime.fromtimestamp(row["recorded_at"], tz=timezone.utc).isoformat(),
                "player_count": row["player_count"],
                "max_players": row["max_players"],
            }
            for row in rows
        ]

    def get_server_history(
        self, server_ip: str, limit: int = 1000, port: int = 5000
    ) -> list[dict[str, Any]]:
        """Get all historical scan data for a server.

        Args:
            server_ip: Server IP address.
            limit: Maximum number of records.
            port: Server port.

        Returns:
            List of scan dictionaries.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM server_scans
                WHERE server_ip = ? AND port = ?
                ORDER BY scanned_at DESC
                LIMIT ?
                """,
                (server_ip, port, limit),
            ).fetchall()

        results = []
        for row in rows:
            entry = dict(row)
            # Parse JSON fields
            for field in ("admins_online", "player_list"):
                try:
                    entry[field] = json.loads(entry.get(field) or "[]")
                except json.JSONDecodeError:
                    entry[field] = []
            try:
                entry["raw_data"] = json.loads(entry.get("raw_data") or "{}")
            except json.JSONDecodeError:
                entry["raw_data"] = {}
            entry["reachable"] = bool(entry.get("reachable", 1))
            results.append(entry)

        return results

    def get_player_playtimes(
        self, server_ip: str, port: int = 5000
    ) -> dict[str, float]:
        """Estimate playtime for each player ckey.

        Playtime is estimated as ``(last_seen - first_seen)`` multiplied
        by a session heuristic.  This is an approximation.

        Args:
            server_ip: Server IP address.
            port: Server port.

        Returns:
            Dict mapping ckey -> estimated playtime in seconds.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT ckey, first_seen, last_seen, session_count
                FROM player_sightings
                WHERE server_ip = ? AND port = ?
                """,
                (server_ip, port),
            ).fetchall()

        playtimes: dict[str, float] = {}
        for row in rows:
            raw_duration = row["last_seen"] - row["first_seen"]
            # Heuristic: scale by session count to account for gaps
            estimated = raw_duration * (1.0 + (row["session_count"] - 1) * 0.3)
            playtimes[row["ckey"]] = round(estimated, 1)

        return playtimes

    def get_admin_schedule(
        self, server_ip: str, port: int = 5000
    ) -> dict[str, list[str]]:
        """Find when admins are typically online.

        Returns a mapping of hour-of-day to lists of admin ckeys
        that were present during that hour.

        Args:
            server_ip: Server IP address.
            port: Server port.

        Returns:
            Dict mapping ``"HH:00"`` -> list of admin ckeys.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT recorded_at, admin_ckey
                FROM admin_presence
                WHERE server_ip = ? AND port = ?
                ORDER BY recorded_at ASC
                """,
                (server_ip, port),
            ).fetchall()

        hourly: dict[int, set[str]] = defaultdict(set)
        for row in rows:
            hour = datetime.fromtimestamp(row["recorded_at"], tz=timezone.utc).hour
            hourly[hour].add(row["admin_ckey"])

        return {
            f"{h:02d}:00": sorted(ckeys)
            for h, ckeys in sorted(hourly.items())
        }

    def find_best_training_time(
        self, server_ip: str, port: int = 5000
    ) -> dict[str, Any]:
        """Find optimal times for training (low population, no admins).

        Training is safest when few players are online and no admins
        are watching.

        Args:
            server_ip: Server IP address.
            port: Server port.

        Returns:
            Dict with ``best_hours``, ``risk_by_hour``, ``recommendation``.
        """
        # Get hourly averages
        cutoff = self._now() - (7 * 24 * 3600)  # 1 week lookback
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT recorded_at, player_count
                FROM player_counts
                WHERE server_ip = ? AND port = ? AND recorded_at >= ?
                """,
                (server_ip, port, cutoff),
            ).fetchall()

        if not rows:
            return {
                "best_hours": [],
                "risk_by_hour": {},
                "recommendation": "Insufficient data — monitor the server first.",
            }

        # Aggregate by hour
        hourly_players: dict[int, list[int]] = defaultdict(list)
        for row in rows:
            hour = datetime.fromtimestamp(row["recorded_at"], tz=timezone.utc).hour
            hourly_players[hour].append(row["player_count"])

        # Get admin presence by hour
        admin_rows = conn.execute(
            """
            SELECT recorded_at FROM admin_presence
            WHERE server_ip = ? AND port = ? AND recorded_at >= ?
            """,
            (server_ip, port, cutoff),
        ).fetchall() if rows else []

        hourly_admin_presence: dict[int, int] = defaultdict(int)
        for row in admin_rows:
            hour = datetime.fromtimestamp(row["recorded_at"], tz=timezone.utc).hour
            hourly_admin_presence[hour] += 1

        # Score each hour (lower is better for training)
        risk_by_hour: dict[str, dict[str, Any]] = {}
        for hour in range(24):
            avg_players = statistics.mean(hourly_players.get(hour, [0]))
            admin_presence = hourly_admin_presence.get(hour, 0)
            total_samples = len(hourly_players.get(hour, []))

            # Risk score: 0-100
            player_risk = min(100, avg_players * 2)  # 50 players = 100 risk
            admin_risk = min(100, admin_presence * 10)  # 10 admin hits = 100 risk
            total_risk = round((player_risk * 0.6) + (admin_risk * 0.4), 1)

            risk_by_hour[f"{hour:02d}:00"] = {
                "avg_players": round(avg_players, 2),
                "admin_presence_count": admin_presence,
                "risk_score": total_risk,
                "samples": total_samples,
            }

        # Find best hours (risk < 30)
        best_hours = sorted(
            [h for h, d in risk_by_hour.items() if d["risk_score"] < 30],
            key=lambda h: risk_by_hour[h]["risk_score"],
        )

        # Build recommendation
        if best_hours:
            rec = f"Optimal training hours: {', '.join(best_hours[:3])}. Low player count and minimal admin presence."
        else:
            safest = min(risk_by_hour, key=lambda h: risk_by_hour[h]["risk_score"])
            rec = f"No fully safe hours found. Lowest risk: {safest} (score: {risk_by_hour[safest]['risk_score']})."

        return {
            "best_hours": best_hours[:5],
            "risk_by_hour": risk_by_hour,
            "recommendation": rec,
            "lookback_hours": 168,
        }

    def find_target_players(
        self, server_ip: str, criteria: Optional[dict[str, Any]] = None, port: int = 5000
    ) -> list[dict[str, Any]]:
        """Find players matching criteria (e.g. for leeching targets).

        Args:
            server_ip: Server IP address.
            criteria: Optional filter dict. Supported keys:
                - ``min_playtime_seconds``: Minimum estimated playtime.
                - ``max_playtime_seconds``: Maximum estimated playtime.
                - ``active_within_hours``: Must have been seen within N hours.
                - ``min_sessions``: Minimum number of sessions.
            port: Server port.

        Returns:
            List of player dicts with ``ckey``, ``estimated_playtime``,
            ``sessions``, ``first_seen``, ``last_seen``.
        """
        criteria = criteria or {}
        cutoff_time = self._now() - (criteria.get("active_within_hours", 168) * 3600)

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT ckey, first_seen, last_seen, session_count
                FROM player_sightings
                WHERE server_ip = ? AND port = ? AND last_seen >= ?
                """,
                (server_ip, port, cutoff_time),
            ).fetchall()

        results = []
        min_pt = criteria.get("min_playtime_seconds", 0)
        max_pt = criteria.get("max_playtime_seconds", float("inf"))
        min_sessions = criteria.get("min_sessions", 0)

        for row in rows:
            raw_duration = row["last_seen"] - row["first_seen"]
            estimated = raw_duration * (1.0 + (row["session_count"] - 1) * 0.3)

            if estimated < min_pt or estimated > max_pt:
                continue
            if row["session_count"] < min_sessions:
                continue

            results.append({
                "ckey": row["ckey"],
                "estimated_playtime_seconds": round(estimated, 1),
                "estimated_playtime_hours": round(estimated / 3600, 2),
                "sessions": row["session_count"],
                "first_seen": row["first_seen"],
                "last_seen": row["last_seen"],
                "first_seen_iso": datetime.fromtimestamp(
                    row["first_seen"], tz=timezone.utc
                ).isoformat(),
                "last_seen_iso": datetime.fromtimestamp(
                    row["last_seen"], tz=timezone.utc
                ).isoformat(),
            })

        # Sort by most recently seen
        results.sort(key=lambda p: p["last_seen"], reverse=True)
        return results

    def get_event_history(
        self, server_ip: str, limit: int = 100, port: int = 5000
    ) -> list[dict[str, Any]]:
        """Get recorded events for a server.

        Args:
            server_ip: Server IP address.
            limit: Maximum number of events.
            port: Server port.

        Returns:
            List of event dictionaries.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM server_events
                WHERE server_ip = ? AND port = ?
                ORDER BY detected_at DESC
                LIMIT ?
                """,
                (server_ip, port, limit),
            ).fetchall()

        results = []
        for row in rows:
            entry = dict(row)
            try:
                entry["event_data"] = json.loads(entry.get("event_data") or "{}")
            except json.JSONDecodeError:
                entry["event_data"] = {}
            results.append(entry)

        return results

    def get_server_summary(self, server_ip: str, port: int = 5000) -> dict[str, Any]:
        """Get a summary of all known data about a server.

        Args:
            server_ip: Server IP address.
            port: Server port.

        Returns:
            Summary dictionary with aggregate statistics.
        """
        with self._connect() as conn:
            # Total scans
            total_scans_row = conn.execute(
                "SELECT COUNT(*) as count FROM server_scans WHERE server_ip = ? AND port = ?",
                (server_ip, port),
            ).fetchone()

            # Reachability
            reachable_row = conn.execute(
                """
                SELECT COUNT(*) as count FROM server_scans
                WHERE server_ip = ? AND port = ? AND reachable = 1
                """,
                (server_ip, port),
            ).fetchone()

            # Player stats
            player_stats_row = conn.execute(
                """
                SELECT
                    AVG(player_count) as avg_players,
                    MAX(player_count) as max_players_seen,
                    MIN(player_count) as min_players_seen,
                    COUNT(*) as count
                FROM player_counts
                WHERE server_ip = ? AND port = ?
                """,
                (server_ip, port),
            ).fetchone()

            # Unique players
            unique_players_row = conn.execute(
                """
                SELECT COUNT(DISTINCT ckey) as count
                FROM player_sightings
                WHERE server_ip = ? AND port = ?
                """,
                (server_ip, port),
            ).fetchone()

            # Unique admins
            unique_admins_row = conn.execute(
                """
                SELECT COUNT(DISTINCT admin_ckey) as count
                FROM admin_presence
                WHERE server_ip = ? AND port = ?
                """,
                (server_ip, port),
            ).fetchone()

            # Most recent scan
            latest_row = conn.execute(
                """
                SELECT * FROM server_scans
                WHERE server_ip = ? AND port = ?
                ORDER BY scanned_at DESC LIMIT 1
                """,
                (server_ip, port),
            ).fetchone()

        total_scans = total_scans_row["count"] if total_scans_row else 0
        reachable_scans = reachable_row["count"] if reachable_row else 0

        summary = {
            "server_ip": server_ip,
            "port": port,
            "total_scans": total_scans,
            "reachable_scans": reachable_scans,
            "unreachable_scans": total_scans - reachable_scans,
            "uptime_percent": round((reachable_scans / total_scans) * 100, 2) if total_scans else 0.0,
            "avg_players": round(player_stats_row["avg_players"] or 0, 2),
            "max_players_seen": player_stats_row["max_players_seen"] or 0,
            "min_players_seen": player_stats_row["min_players_seen"] or 0,
            "unique_players_seen": unique_players_row["count"] if unique_players_row else 0,
            "unique_admins_seen": unique_admins_row["count"] if unique_admins_row else 0,
            "latest_scan": None,
        }

        if latest_row:
            summary["latest_scan"] = {
                "scanned_at": latest_row["scanned_at"],
                "scanned_at_iso": datetime.fromtimestamp(
                    latest_row["scanned_at"], tz=timezone.utc
                ).isoformat(),
                "players": latest_row["players"],
                "server_name": latest_row["server_name"],
                "map_name": latest_row["map_name"],
                "revision": latest_row["revision"],
                "reachable": bool(latest_row["reachable"]),
            }

        return summary

    def list_tracked_servers(self) -> list[dict[str, Any]]:
        """List all servers that have been tracked.

        Returns:
            List of dicts with ``server_ip``, ``port``, ``first_seen``,
            ``last_seen``, ``total_scans``.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    server_ip,
                    port,
                    MIN(scanned_at) as first_seen,
                    MAX(scanned_at) as last_seen,
                    COUNT(*) as total_scans
                FROM server_scans
                GROUP BY server_ip, port
                ORDER BY last_seen DESC
                """,
            ).fetchall()

        return [
            {
                "server_ip": row["server_ip"],
                "port": row["port"],
                "first_seen": row["first_seen"],
                "first_seen_iso": datetime.fromtimestamp(
                    row["first_seen"], tz=timezone.utc
                ).isoformat() if row["first_seen"] else None,
                "last_seen": row["last_seen"],
                "last_seen_iso": datetime.fromtimestamp(
                    row["last_seen"], tz=timezone.utc
                ).isoformat() if row["last_seen"] else None,
                "total_scans": row["total_scans"],
            }
            for row in rows
        ]