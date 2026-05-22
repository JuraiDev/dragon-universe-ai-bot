"""
Continuous server monitoring for BYOND / Dragon Universe servers.

Provides background monitoring, event detection, and historical analysis
capabilities for tracking server health, player populations, and
administrative activity over time.

Example:
    >>> monitor = ServerMonitor("127.0.0.1", 5000, interval=30)
    >>> monitor.start_monitoring()
    >>> # ... wait ...
    >>> events = monitor.detect_events()
    >>> monitor.stop_monitoring()
"""

from __future__ import annotations

import dataclasses
import json
import logging
import statistics
import threading
import time
from collections import deque
from datetime import datetime, timezone
from enum import Enum, auto
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from server_intel.topic_query import TopicQuerier, _TOPIC_TIMEOUT

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


class EventType(Enum):
    """Classification of server events detected by the monitor."""

    MASS_DISCONNECT = auto()
    ADMIN_JOIN = auto()
    ADMIN_LEAVE = auto()
    POPULATION_SPIKE = auto()
    POPULATION_DROP = auto()
    SERVER_RESTART = auto()
    SERVER_UNREACHABLE = auto()
    SERVER_RECOVERED = auto()
    NEW_PLAYER_BURST = auto()
    QUIET_PERIOD = auto()


@dataclasses.dataclass
class ServerEvent:
    """A single detected server event.

    Attributes:
        event_type: Classification of the event.
        timestamp: Unix timestamp when the event was detected.
        description: Human-readable description.
        data: Additional structured data about the event.
    """

    event_type: EventType
    timestamp: float
    description: str
    data: dict[str, Any] = dataclasses.field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialise the event to a plain dictionary."""
        return {
            "event_type": self.event_type.name,
            "timestamp": self.timestamp,
            "datetime": datetime.fromtimestamp(self.timestamp, tz=timezone.utc).isoformat(),
            "description": self.description,
            "data": self.data,
        }


@dataclasses.dataclass
class StatusSnapshot:
    """A single point-in-time server status snapshot.

    Attributes:
        timestamp: Unix timestamp.
        players: Number of online players.
        max_players: Server player capacity.
        admins: List of online admin ckeys.
        player_list: Full list of online player ckeys.
        server_name: Human-readable server name.
        map_name: Current map name.
        revision: Server code revision.
        uptime_seconds: Server uptime in seconds.
        reachable: Whether the server responded to the query.
    """

    timestamp: float
    players: int = 0
    max_players: int = 0
    admins: list[str] = dataclasses.field(default_factory=list)
    player_list: list[str] = dataclasses.field(default_factory=list)
    server_name: str = ""
    map_name: str = ""
    revision: str = ""
    uptime_seconds: int = 0
    reachable: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a plain dictionary."""
        return {
            "timestamp": self.timestamp,
            "datetime": datetime.fromtimestamp(self.timestamp, tz=timezone.utc).isoformat(),
            "players": self.players,
            "max_players": self.max_players,
            "admins": self.admins,
            "player_list": self.player_list,
            "server_name": self.server_name,
            "map_name": self.map_name,
            "revision": self.revision,
            "uptime_seconds": self.uptime_seconds,
            "reachable": self.reachable,
        }


# ---------------------------------------------------------------------------
# ServerMonitor
# ---------------------------------------------------------------------------


class ServerMonitor:
    """Continuously monitor a BYOND / Dragon Universe server.

    Runs a background thread that polls the server at a configurable
    interval, maintaining a rolling history of status snapshots.
    Detects events such as mass disconnects, admin activity, population
    spikes, and server restarts.

    Args:
        server_ip: IP address of the server to monitor.
        port: Server port (default 5000).
        interval: Seconds between polls (default 30).
        timeout: Socket timeout for each query (default 5.0).
        max_history: Maximum number of snapshots to retain in memory.
        event_callback: Optional callable invoked on each detected event.
    """

    def __init__(
        self,
        server_ip: str,
        port: int = 5000,
        interval: int = 30,
        timeout: float = _TOPIC_TIMEOUT,
        max_history: int = 1000,
        event_callback: Optional[Callable[[ServerEvent], None]] = None,
    ) -> None:
        self.server_ip = server_ip
        self.port = port
        self.interval = max(5, interval)  # minimum 5 seconds
        self.timeout = timeout
        self.max_history = max(10, max_history)
        self.event_callback = event_callback

        # Mutable state
        self.running: bool = False
        self._history: deque[StatusSnapshot] = deque(maxlen=self.max_history)
        self._events: deque[ServerEvent] = deque(maxlen=self.max_history)
        self._current_status: StatusSnapshot = StatusSnapshot(timestamp=time.time())
        self._previous_admins: set[str] = set()
        self._previous_players: set[str] = set()
        self._unreachable_since: Optional[float] = None

        # Threading
        self._monitor_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

        # Querier instance (re-used for connection pooling benefits)
        self._querier = TopicQuerier(timeout=self.timeout)

        # Event detector
        self._detector = ServerEventDetector()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start_monitoring(self) -> None:
        """Start the background monitoring thread.

        Safe to call multiple times — only starts if not already running.
        """
        with self._lock:
            if self.running:
                logger.warning("Monitor already running for %s:%d", self.server_ip, self.port)
                return
            self.running = True
            self._stop_event.clear()

        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()
        logger.info(
            "Started monitoring %s:%d (interval=%ds)",
            self.server_ip, self.port, self.interval,
        )

    def stop_monitoring(self) -> None:
        """Stop the background monitoring thread gracefully."""
        with self._lock:
            if not self.running:
                return
            self.running = False
            self._stop_event.set()

        if self._monitor_thread is not None:
            self._monitor_thread.join(timeout=self.interval + 5)
            self._monitor_thread = None
        logger.info("Stopped monitoring %s:%d", self.server_ip, self.port)

    def is_running(self) -> bool:
        """Return whether the monitor is currently active."""
        with self._lock:
            return self.running

    # ------------------------------------------------------------------
    # Accessors
    # ------------------------------------------------------------------

    def get_current_status(self) -> dict[str, Any]:
        """Get the most recent server status snapshot.

        Returns:
            Dictionary representation of the latest snapshot.
        """
        with self._lock:
            return self._current_status.to_dict()

    def get_player_history(self) -> list[dict[str, Any]]:
        """Get player count history over time.

        Returns:
            List of dicts with ``timestamp`` and ``players`` keys.
        """
        with self._lock:
            return [
                {
                    "timestamp": snap.timestamp,
                    "datetime": datetime.fromtimestamp(snap.timestamp, tz=timezone.utc).isoformat(),
                    "players": snap.players,
                    "max_players": snap.max_players,
                }
                for snap in self._history
            ]

    def get_full_history(self) -> list[dict[str, Any]]:
        """Get the complete monitoring history.

        Returns:
            List of snapshot dictionaries.
        """
        with self._lock:
            return [snap.to_dict() for snap in self._history]

    def get_events(self) -> list[dict[str, Any]]:
        """Get all detected events.

        Returns:
            List of event dictionaries.
        """
        with self._lock:
            return [evt.to_dict() for evt in self._events]

    # ------------------------------------------------------------------
    # Analysis
    # ------------------------------------------------------------------

    def get_popular_times(self) -> dict[str, Any]:
        """Analyse when the server is most active.

        Buckets player counts by hour of day and computes averages.

        Returns:
            Dict with ``hourly_averages``, ``peak_hour``, ``quiet_hour``.
        """
        with self._lock:
            if not self._history:
                return {"hourly_averages": {}, "peak_hour": None, "quiet_hour": None}

            hourly_totals: dict[int, list[int]] = {}
            for snap in self._history:
                if not snap.reachable:
                    continue
                hour = datetime.fromtimestamp(snap.timestamp, tz=timezone.utc).hour
                hourly_totals.setdefault(hour, []).append(snap.players)

            if not hourly_totals:
                return {"hourly_averages": {}, "peak_hour": None, "quiet_hour": None}

            hourly_averages = {
                f"{h:02d}:00": round(statistics.mean(vals), 2)
                for h, vals in sorted(hourly_totals.items())
            }

            peak_hour = max(hourly_totals, key=lambda h: statistics.mean(hourly_totals[h]))
            quiet_hour = min(hourly_totals, key=lambda h: statistics.mean(hourly_totals[h]))

            return {
                "hourly_averages": hourly_averages,
                "peak_hour": f"{peak_hour:02d}:00",
                "quiet_hour": f"{quiet_hour:02d}:00",
                "peak_avg_players": round(statistics.mean(hourly_totals[peak_hour]), 2),
                "quiet_avg_players": round(statistics.mean(hourly_totals[quiet_hour]), 2),
            }

    def detect_events(self) -> list[dict[str, Any]]:
        """Run event detection over the full history.

        This is a one-shot analysis; the background loop also
        emits events incrementally.

        Returns:
            List of detected event dictionaries.
        """
        with self._lock:
            history_list = list(self._history)

        events: list[ServerEvent] = []

        # Mass disconnect
        if self._detector.detect_mass_disconnect(history_list):
            events.append(
                ServerEvent(
                    event_type=EventType.MASS_DISCONNECT,
                    timestamp=time.time(),
                    description="Mass player disconnect detected",
                    data={"threshold": self._detector.mass_disconnect_threshold},
                )
            )

        # Population spike
        spike = self._detector.detect_population_spike(history_list)
        if spike:
            events.append(
                ServerEvent(
                    event_type=EventType.POPULATION_SPIKE,
                    timestamp=spike.get("timestamp", time.time()),
                    description=f"Population spike: {spike.get('change', '?')} players",
                    data=spike,
                )
            )

        # Server restart
        if self._detector.detect_server_restart(history_list):
            events.append(
                ServerEvent(
                    event_type=EventType.SERVER_RESTART,
                    timestamp=time.time(),
                    description="Server restart detected (uptime reset)",
                    data={},
                )
            )

        return [evt.to_dict() for evt in events]

    def get_uptime_summary(self) -> dict[str, Any]:
        """Summarise server reachability over the monitoring period.

        Returns:
            Dict with ``total_snapshots``, ``reachable_snapshots``,
            ``unreachable_snapshots``, ``uptime_percent``.
        """
        with self._lock:
            total = len(self._history)
            reachable = sum(1 for s in self._history if s.reachable)

        unreachable = total - reachable
        uptime_pct = round((reachable / total) * 100, 2) if total > 0 else 0.0

        return {
            "total_snapshots": total,
            "reachable_snapshots": reachable,
            "unreachable_snapshots": unreachable,
            "uptime_percent": uptime_pct,
            "monitoring_since": (
                datetime.fromtimestamp(self._history[0].timestamp, tz=timezone.utc).isoformat()
                if self._history else None
            ),
        }

    def get_unique_players(self) -> set[str]:
        """Return the set of all unique player ckeys seen.

        Returns:
            Set of player BYOND keys.
        """
        with self._lock:
            players: set[str] = set()
            for snap in self._history:
                players.update(snap.player_list)
            return players

    def get_admin_activity_summary(self) -> dict[str, Any]:
        """Summarise admin presence over the monitoring period.

        Returns:
            Dict with ``unique_admins``, ``admin_counts_over_time``,
            ``most_active_admin``.
        """
        with self._lock:
            admin_counts: dict[str, int] = {}
            hourly_admin_presence: dict[int, list[int]] = {}

            for snap in self._history:
                if not snap.reachable:
                    continue
                hour = datetime.fromtimestamp(snap.timestamp, tz=timezone.utc).hour
                hourly_admin_presence.setdefault(hour, []).append(len(snap.admins))
                for admin in snap.admins:
                    admin_counts[admin] = admin_counts.get(admin, 0) + 1

        unique_admins = list(admin_counts.keys())
        most_active = max(admin_counts, key=admin_counts.get) if admin_counts else None

        return {
            "unique_admins": unique_admins,
            "total_unique": len(unique_admins),
            "most_active_admin": most_active,
            "most_active_snapshots": admin_counts.get(most_active, 0) if most_active else 0,
            "hourly_avg_admins": {
                f"{h:02d}:00": round(statistics.mean(vals), 2)
                for h, vals in sorted(hourly_admin_presence.items())
            },
        }

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def export_history(self, path: str) -> None:
        """Export monitoring history to a JSON file.

        Args:
            path: File path to write. Parent directories are created.
        """
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)

        export_data = {
            "meta": {
                "server_ip": self.server_ip,
                "port": self.port,
                "exported_at": datetime.now(tz=timezone.utc).isoformat(),
                "interval_seconds": self.interval,
            },
            "uptime_summary": self.get_uptime_summary(),
            "popular_times": self.get_popular_times(),
            "admin_summary": self.get_admin_activity_summary(),
            "events": self.get_events(),
            "history": self.get_full_history(),
        }

        with target.open("w", encoding="utf-8") as fh:
            json.dump(export_data, fh, indent=2, default=str)

        logger.info("Exported monitoring history to %s", target)

    # ------------------------------------------------------------------
    # Background loop
    # ------------------------------------------------------------------

    def _monitor_loop(self) -> None:
        """Internal background loop — polls the server continuously."""
        consecutive_failures = 0
        max_consecutive_failures = 5

        while not self._stop_event.is_set():
            loop_start = time.time()
            snapshot = self._poll_server()

            with self._lock:
                self._history.append(snapshot)
                self._current_status = snapshot

                # Detect incremental events
                new_events = self._detect_incremental_events(snapshot)
                for evt in new_events:
                    self._events.append(evt)
                    logger.info("Event detected: %s — %s", evt.event_type.name, evt.description)
                    if self.event_callback:
                        try:
                            self.event_callback(evt)
                        except Exception:
                            logger.exception("Event callback failed")

                # Update tracking sets
                if snapshot.reachable:
                    self._previous_admins = set(snapshot.admins)
                    self._previous_players = set(snapshot.player_list)
                    consecutive_failures = 0
                else:
                    consecutive_failures += 1

            # Sleep until next poll
            elapsed = time.time() - loop_start
            sleep_time = max(0, self.interval - elapsed)
            if self._stop_event.wait(sleep_time):
                break

            # Back off if server is consistently unreachable
            if consecutive_failures >= max_consecutive_failures:
                logger.warning(
                    "Server %s:%d unreachable for %d consecutive polls — backing off",
                    self.server_ip, self.port, consecutive_failures,
                )
                # Double interval temporarily (up to 5 min)
                backoff = min(self.interval * 2, 300)
                if self._stop_event.wait(backoff):
                    break

    def _poll_server(self) -> StatusSnapshot:
        """Perform a single poll of the server.

        Returns:
            A :class:`StatusSnapshot` populated with whatever data
            could be retrieved.
        """
        now = time.time()

        # Try a full snapshot first
        try:
            full = self._querier.get_full_server_snapshot(self.server_ip, self.port)
        except Exception:
            full = {"reachable": False}

        if not full.get("reachable", False):
            return StatusSnapshot(timestamp=now, reachable=False)

        # Build snapshot from the response
        snapshot = StatusSnapshot(
            timestamp=now,
            players=full.get("players", 0),
            max_players=full.get("max_players", 0),
            admins=full.get("admins_online", []),
            player_list=full.get("player_list", []),
            server_name=full.get("server_name", "Unknown"),
            map_name=full.get("map") or "",
            revision=full.get("revision") or "",
            uptime_seconds=full.get("uptime_seconds") or 0,
            reachable=True,
        )
        return snapshot

    def _detect_incremental_events(self, snapshot: StatusSnapshot) -> list[ServerEvent]:
        """Detect events by comparing the latest snapshot to previous state.

        Args:
            snapshot: The most recently captured snapshot.

        Returns:
            List of detected :class:`ServerEvent` objects.
        """
        events: list[ServerEvent] = []

        if not snapshot.reachable:
            if self._unreachable_since is None:
                self._unreachable_since = snapshot.timestamp
            return events

        # Server recovered
        if self._unreachable_since is not None:
            downtime = round(snapshot.timestamp - self._unreachable_since, 1)
            events.append(
                ServerEvent(
                    event_type=EventType.SERVER_RECOVERED,
                    timestamp=snapshot.timestamp,
                    description=f"Server recovered after {downtime}s downtime",
                    data={"downtime_seconds": downtime},
                )
            )
            self._unreachable_since = None

        # Admin joins / leaves
        current_admins = set(snapshot.admins)
        admin_events = self._detector.detect_admin_activity(
            list(self._previous_admins), list(current_admins)
        )
        for evt_data in admin_events:
            evt_type = (
                EventType.ADMIN_JOIN
                if evt_data.get("type") == "join"
                else EventType.ADMIN_LEAVE
            )
            events.append(
                ServerEvent(
                    event_type=evt_type,
                    timestamp=snapshot.timestamp,
                    description=evt_data.get("description", "Admin activity"),
                    data=evt_data,
                )
            )

        # New player burst
        current_players = set(snapshot.player_list)
        new_players = current_players - self._previous_players
        if len(new_players) >= 3 and self._previous_players:
            events.append(
                ServerEvent(
                    event_type=EventType.NEW_PLAYER_BURST,
                    timestamp=snapshot.timestamp,
                    description=f"{len(new_players)} new players joined at once",
                    data={"new_players": list(new_players)},
                )
            )

        # Quiet period (no admins, low population)
        if (
            snapshot.admins == []
            and snapshot.players <= 3
            and len(self._history) >= 3
        ):
            # Check if previous snapshots also had low activity
            recent = list(self._history)[-3:]
            if all(s.players <= 3 and s.admins == [] for s in recent):
                events.append(
                    ServerEvent(
                        event_type=EventType.QUIET_PERIOD,
                        timestamp=snapshot.timestamp,
                        description=f"Quiet period: {snapshot.players} players, no admins",
                        data={"duration_snapshots": len(recent)},
                    )
                )

        return events


# ---------------------------------------------------------------------------
# ServerEventDetector
# ---------------------------------------------------------------------------


class ServerEventDetector:
    """Detect interesting server events from monitoring history.

    Stateless helper class that operates on lists of :class:`StatusSnapshot`
    objects to identify anomalies and significant occurrences.
    """

    def __init__(
        self,
        mass_disconnect_threshold: int = 10,
        population_spike_percent: float = 50.0,
        population_drop_percent: float = 50.0,
        restart_uptime_drop_seconds: int = 60,
    ) -> None:
        self.mass_disconnect_threshold = mass_disconnect_threshold
        self.population_spike_percent = population_spike_percent
        self.population_drop_percent = population_drop_percent
        self.restart_uptime_drop_seconds = restart_uptime_drop_seconds

    # ------------------------------------------------------------------
    # Detection methods
    # ------------------------------------------------------------------

    def detect_mass_disconnect(self, history: list[StatusSnapshot]) -> bool:
        """Detect if many players disconnected at once.

        A mass disconnect typically indicates a server restart, crash,
        or network partition.

        Args:
            history: List of snapshots in chronological order.

        Returns:
            ``True`` if a mass disconnect pattern is detected.
        """
        if len(history) < 2:
            return False

        for i in range(1, len(history)):
            prev = history[i - 1]
            curr = history[i]
            if not prev.reachable or not curr.reachable:
                continue
            drop = prev.players - curr.players
            if (
                drop >= self.mass_disconnect_threshold
                and curr.players <= max(2, prev.players // 4)
            ):
                return True

        return False

    def detect_admin_activity(
        self, old_admins: list[str], new_admins: list[str]
    ) -> list[dict[str, Any]]:
        """Detect admin joins and leaves.

        Args:
            old_admins: Previous list of admin ckeys.
            new_admins: Current list of admin ckeys.

        Returns:
            List of event data dicts with keys ``type``,
            ``admin``, ``description``.
        """
        events: list[dict[str, Any]] = []
        old_set = set(old_admins)
        new_set = set(new_admins)

        joined = new_set - old_set
        left = old_set - new_set

        for admin in sorted(joined):
            events.append(
                {
                    "type": "join",
                    "admin": admin,
                    "description": f"Admin {admin} joined the server",
                }
            )

        for admin in sorted(left):
            events.append(
                {
                    "type": "leave",
                    "admin": admin,
                    "description": f"Admin {admin} left the server",
                }
            )

        return events

    def detect_population_spike(
        self, history: list[StatusSnapshot]
    ) -> dict[str, Any] | None:
        """Detect a sudden population increase.

        Args:
            history: List of snapshots in chronological order.

        Returns:
            Dict with spike details, or ``None`` if no spike detected.
        """
        if len(history) < 3:
            return None

        # Compute rolling average of previous snapshots
        for i in range(2, len(history)):
            prev_snaps = history[max(0, i - 5): i]
            avg_before = statistics.mean(s.players for s in prev_snaps if s.reachable) if any(
                s.reachable for s in prev_snaps
            ) else 0

            curr = history[i]
            prev = history[i - 1]
            if not curr.reachable or not prev.reachable:
                continue

            if avg_before > 0:
                increase_pct = ((curr.players - avg_before) / avg_before) * 100
            else:
                increase_pct = curr.players * 100  # from 0 to N

            if increase_pct >= self.population_spike_percent and (curr.players - prev.players) >= 3:
                return {
                    "timestamp": curr.timestamp,
                    "previous_avg": round(avg_before, 2),
                    "new_count": curr.players,
                    "change": curr.players - int(avg_before),
                    "increase_percent": round(increase_pct, 2),
                }

        return None

    def detect_population_drop(
        self, history: list[StatusSnapshot]
    ) -> dict[str, Any] | None:
        """Detect a sudden population decrease.

        Args:
            history: List of snapshots in chronological order.

        Returns:
            Dict with drop details, or ``None``.
        """
        if len(history) < 3:
            return None

        for i in range(2, len(history)):
            prev_snaps = history[max(0, i - 5): i]
            avg_before = statistics.mean(s.players for s in prev_snaps if s.reachable) if any(
                s.reachable for s in prev_snaps
            ) else 0

            curr = history[i]
            if not curr.reachable:
                continue

            if avg_before > 0:
                drop_pct = ((avg_before - curr.players) / avg_before) * 100
            else:
                continue

            if drop_pct >= self.population_drop_percent and (int(avg_before) - curr.players) >= 3:
                return {
                    "timestamp": curr.timestamp,
                    "previous_avg": round(avg_before, 2),
                    "new_count": curr.players,
                    "change": int(avg_before) - curr.players,
                    "drop_percent": round(drop_pct, 2),
                }

        return None

    def detect_server_restart(self, history: list[StatusSnapshot]) -> bool:
        """Detect a server restart from an uptime reset.

        When uptime drops significantly between snapshots, it indicates
        the server process was restarted.

        Args:
            history: List of snapshots in chronological order.

        Returns:
            ``True`` if a restart is detected.
        """
        if len(history) < 2:
            return False

        for i in range(1, len(history)):
            prev = history[i - 1]
            curr = history[i]
            if not prev.reachable or not curr.reachable:
                continue
            if prev.uptime_seconds <= 0:
                continue
            # Uptime should increase; if it drops significantly, restart
            if (
                curr.uptime_seconds < prev.uptime_seconds
                and (prev.uptime_seconds - curr.uptime_seconds)
                > self.restart_uptime_drop_seconds
            ):
                return True

        return False

    def detect_long_downtime(
        self, history: list[StatusSnapshot], threshold_seconds: float = 300.0
    ) -> dict[str, Any] | None:
        """Detect extended periods of unreachability.

        Args:
            history: List of snapshots.
            threshold_seconds: Minimum duration to qualify as "long".

        Returns:
            Dict with downtime details, or ``None``.
        """
        if not history:
            return None

        unreachable_start: Optional[float] = None
        for snap in history:
            if not snap.reachable and unreachable_start is None:
                unreachable_start = snap.timestamp
            elif snap.reachable and unreachable_start is not None:
                duration = snap.timestamp - unreachable_start
                if duration >= threshold_seconds:
                    return {
                        "start": unreachable_start,
                        "end": snap.timestamp,
                        "duration_seconds": round(duration, 1),
                    }
                unreachable_start = None

        # Still unreachable at end of history
        if unreachable_start is not None:
            duration = history[-1].timestamp - unreachable_start
            if duration >= threshold_seconds:
                return {
                    "start": unreachable_start,
                    "end": history[-1].timestamp,
                    "duration_seconds": round(duration, 1),
                }

        return None

    def summarize(self, history: list[StatusSnapshot]) -> dict[str, Any]:
        """Produce a full summary of all detections.

        Args:
            history: List of snapshots.

        Returns:
            Comprehensive summary dictionary.
        """
        spike = self.detect_population_spike(history)
        drop = self.detect_population_drop(history)
        restart = self.detect_server_restart(history)
        mass_disconnect = self.detect_mass_disconnect(history)
        long_downtime = self.detect_long_downtime(history)

        return {
            "mass_disconnect": mass_disconnect,
            "population_spike": spike,
            "population_drop": drop,
            "server_restart": restart,
            "long_downtime": long_downtime,
            "has_any_event": any([
                mass_disconnect, spike, drop, restart, long_downtime is not None,
            ]),
        }