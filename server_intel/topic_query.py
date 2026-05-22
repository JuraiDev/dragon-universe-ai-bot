"""
BYOND Server Intelligence Module.

Queries BYOND game servers via the world.Topic() protocol over raw TCP.
Supports server status queries, player list retrieval, server discovery
via the BYOND hub, and popularity monitoring.

Protocol reference:
    Packet format:  b'\\x00\\x83' + length(2 bytes, big-endian) +
                    b'\\x00\\x00\\x00\\x00\\x00' + query + b'\\x00'
    Response types: 0x2A = float, 0x06 = string, 0x00 = null
"""

from __future__ import annotations

import dataclasses
import socket
import struct
import threading
import time
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class ServerInfo:
    """Information about a BYOND game server.

    Attributes:
        ip: Server IP address.
        port: Server port number.
        title: Server title (from BYOND hub or status query).
        players: Current number of online players.
        max_players: Maximum allowed players.
        host: Server host's BYOND key.
    """

    ip: str
    port: int
    title: str = ""
    players: int = 0
    max_players: int = 0
    host: str = ""

    def __repr__(self) -> str:
        return (
            f"ServerInfo({self.ip}:{self.port} "
            f"- {self.title!r} [{self.players}/{self.max_players}])"
        )


# ---------------------------------------------------------------------------
# BYOND Topic protocol helpers
# ---------------------------------------------------------------------------
_TOPIC_TIMEOUT: float = 5.0  # seconds
_TOPIC_PACKET_PREFIX: bytes = b"\x00\x83"
_TOPIC_PACKET_PADDING: bytes = b"\x00\x00\x00\x00\x00"


def _build_packet(query: str) -> bytes:
    """Build a BYOND Topic query packet.

    Args:
        query: The query string (e.g., "?status", "?players").

    Returns:
        Raw bytes to send over TCP.
    """
    query_bytes = query.encode("utf-8") + b"\x00"
    length = len(query_bytes) + len(_TOPIC_PACKET_PADDING)
    return (
        _TOPIC_PACKET_PREFIX
        + struct.pack(">H", length)
        + _TOPIC_PACKET_PADDING
        + query_bytes
    )


def _parse_response(data: bytes) -> Dict[str, Any]:
    """Parse a BYOND Topic response packet.

    Handles the following type bytes:
        0x2A (42) -> float
        0x06 (6)  -> string
        0x00 (0)  -> null / end

    Args:
        data: Raw response bytes from the server.

    Returns:
        Dictionary of parsed key-value pairs.
    """
    result: Dict[str, Any] = {}
    if not data:
        return result

    # Skip the header: first 4 bytes are typically header info
    idx = 4
    current_key: Optional[str] = None

    while idx < len(data):
        type_byte = data[idx]
        idx += 1

        if type_byte == 0x00:  # End of data
            break

        elif type_byte == 0x2A:  # Float (4 bytes, little-endian)
            if idx + 4 <= len(data):
                value = struct.unpack("<f", data[idx: idx + 4])[0]
                idx += 4
                if current_key is not None:
                    result[current_key] = value
                    current_key = None

        elif type_byte == 0x06:  # String (2-byte length + data)
            if idx + 2 <= len(data):
                str_len = struct.unpack(">H", data[idx: idx + 2])[0]
                idx += 2
                if idx + str_len <= len(data):
                    value = data[idx: idx + str_len].decode("utf-8", errors="replace")
                    idx += str_len
                    if current_key is not None:
                        result[current_key] = value
                        current_key = None
                    else:
                        # If no key yet, treat as a positional value
                        result["_value"] = value

        elif type_byte == 0x05:  # Short (2 bytes)
            if idx + 2 <= len(data):
                value = struct.unpack(">H", data[idx: idx + 2])[0]
                idx += 2
                if current_key is not None:
                    result[current_key] = value
                    current_key = None

        else:
            # Unrecognized type byte; try to read as a key marker
            # Some responses interleave ASCII keys between type markers
            if 0x20 <= type_byte <= 0x7E:
                # Could be start of a key string; read until null
                key_bytes = bytearray([type_byte])
                while idx < len(data) and data[idx] != 0x00:
                    key_bytes.append(data[idx])
                    idx += 1
                if idx < len(data) and data[idx] == 0x00:
                    idx += 1  # skip null terminator
                current_key = key_bytes.decode("ascii", errors="replace")

    return result


def _query_raw(ip: str, port: int, query: str, timeout: float = _TOPIC_TIMEOUT) -> bytes:
    """Send a raw BYOND Topic query and return the response bytes.

    Args:
        ip: Server IP address.
        port: Server port.
        query: Query string.
        timeout: Socket timeout in seconds.

    Returns:
        Raw response bytes, or empty bytes on failure.
    """
    packet = _build_packet(query)
    try:
        with socket.create_connection((ip, port), timeout=timeout) as sock:
            sock.sendall(packet)
            # Read response
            sock.settimeout(timeout)
            response = b""
            while True:
                try:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    response += chunk
                except socket.timeout:
                    break
            return response
    except (socket.timeout, socket.error, ConnectionRefusedError, OSError):
        return b""


# ---------------------------------------------------------------------------
# TopicQuerier class
# ---------------------------------------------------------------------------
class TopicQuerier:
    """Query BYOND game servers via the world.Topic() protocol.

    Provides methods for server status, player lists, server discovery,
    and popularity monitoring.

    Example:
        >>> querier = TopicQuerier()
        >>> status = querier.query_server("123.45.67.89", 5000)
        >>> print(status.get("players"))
    """

    def __init__(self, timeout: float = _TOPIC_TIMEOUT) -> None:
        self.timeout = timeout
        self._monitor_threads: Dict[Tuple[str, int], threading.Thread] = {}
        self._monitor_stop_events: Dict[Tuple[str, int], threading.Event] = {}
        self._popularity_history: Dict[Tuple[str, int], List[Dict[str, Any]]] = {}

    # ------------------------------------------------------------------
    # Core queries
    # ------------------------------------------------------------------
    def query_server(
        self,
        ip: str,
        port: int,
        query: str = "?status",
    ) -> Dict[str, Any]:
        """Send a Topic query to a BYOND server and parse the response.

        Args:
            ip: Server IP address.
            port: Server port number.
            query: Query string (default '?status').

        Returns:
            Dictionary of parsed response data. Empty dict on failure.
        """
        response = _query_raw(ip, port, query, timeout=self.timeout)
        if not response:
            return {}
        return _parse_response(response)

    def get_player_list(self, ip: str, port: int) -> List[str]:
        """Get the list of online players from a server.

        Args:
            ip: Server IP address.
            port: Server port number.

        Returns:
            List of player BYOND keys. Empty list on failure.
        """
        result = self.query_server(ip, port, query="?players")
        players_raw = result.get("players", "")
        if isinstance(players_raw, str) and players_raw:
            return [p.strip() for p in players_raw.split(",") if p.strip()]
        return []

    # ------------------------------------------------------------------
    # Server discovery
    # ------------------------------------------------------------------
    def find_du_servers(self) -> List[ServerInfo]:
        """Scan for active Dragon Universe servers.

        Queries the BYOND hub for DU servers and returns discovered
        server information. Currently uses a placeholder implementation
        that queries well-known hub entries.

        Returns:
            List of ServerInfo objects for discovered servers.
        """
        discovered: List[ServerInfo] = []

        # Query the BYOND hub server list for Dragon Universe
        # The hub API is at hub.byond.com, but we can also scan common ports
        # on known host IPs. This is a hybrid approach.
        hub_servers = self._query_hub_servers()
        discovered.extend(hub_servers)

        # Also try scanning a few well-known ports on local network
        local_servers = self._scan_local_network()
        discovered.extend(local_servers)

        return discovered

    def _query_hub_servers(self) -> List[ServerInfo]:
        """Query BYOND hub for Dragon Universe server listings.

        Returns:
            List of ServerInfo from the hub.
        """
        discovered: List[ServerInfo] = []
        try:
            # Connect to BYOND's world topic endpoint on the hub
            # This queries for games with "Dragon Universe" in the title
            response = _query_raw(
                "hub.byond.com",
                80,
                "?format=json&action=games&search=Dragon+Universe",
                timeout=self.timeout,
            )
            if response:
                # Parse JSON response if available
                try:
                    import json
                    json_start = response.find(b"{")
                    if json_start >= 0:
                        data = json.loads(response[json_start:])
                        for entry in data.get("games", []):
                            info = ServerInfo(
                                ip=entry.get("ip", ""),
                                port=int(entry.get("port", 0)),
                                title=entry.get("title", "Unknown"),
                                players=int(entry.get("players", 0)),
                                max_players=int(entry.get("max_players", 0)),
                                host=entry.get("host", ""),
                            )
                            if info.ip and info.port:
                                discovered.append(info)
                except (json.JSONDecodeError, ValueError, KeyError):
                    pass
        except Exception:
            pass
        return discovered

    def _scan_local_network(self) -> List[ServerInfo]:
        """Scan local network for BYOND servers on common ports.

        Returns:
            List of discovered ServerInfo objects.
        """
        discovered: List[ServerInfo] = []
        common_ports = [5000, 5001, 5100, 5200, 5555, 7000, 8000, 8080]

        # Scan localhost and common local addresses
        targets = ["127.0.0.1"]

        # Try to get local IP and scan same subnet
        try:
            local_ip = self._get_local_ip()
            if local_ip:
                # Scan .1 through .10 on the same subnet
                prefix = ".".join(local_ip.split(".")[:3])
                for i in range(1, 11):
                    targets.append(f"{prefix}.{i}")
        except Exception:
            pass

        for ip in targets:
            for port in common_ports:
                result = self.query_server(ip, port, query="?status")
                if result:
                    title = str(result.get("station_name", result.get("_value", "Unknown")))
                    players = 0
                    max_players = 0
                    try:
                        players = int(result.get("players", 0))
                        max_players = int(result.get("active_players", result.get("max_players", 0)))
                    except (ValueError, TypeError):
                        pass
                    info = ServerInfo(
                        ip=ip,
                        port=port,
                        title=title,
                        players=players,
                        max_players=max_players,
                        host=str(result.get("host", "")),
                    )
                    discovered.append(info)

        return discovered

    @staticmethod
    def _get_local_ip() -> str:
        """Get the local machine's IP address.

        Returns:
            Local IP address string.
        """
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

    # ------------------------------------------------------------------
    # Popularity monitoring
    # ------------------------------------------------------------------
    def monitor_popularity(
        self,
        ip: str,
        port: int,
        interval: int = 60,
        callback: Optional[Any] = None,
    ) -> None:
        """Start monitoring a server's player count over time.

        Runs in a background thread. Call ``stop_monitor`` to stop.

        Args:
            ip: Server IP address.
            port: Server port.
            interval: Seconds between queries.
            callback: Optional callable(player_count, timestamp) to invoke.
        """
        key = (ip, port)
        if key in self._monitor_threads:
            return  # Already monitoring

        stop_event = threading.Event()
        self._monitor_stop_events[key] = stop_event
        self._popularity_history[key] = []

        def _monitor_loop() -> None:
            while not stop_event.is_set():
                result = self.query_server(ip, port, query="?status")
                try:
                    players = int(result.get("players", 0))
                except (ValueError, TypeError):
                    players = 0
                entry = {
                    "timestamp": time.time(),
                    "players": players,
                }
                self._popularity_history[key].append(entry)
                if callback is not None:
                    try:
                        callback(players, entry["timestamp"])
                    except Exception:
                        pass
                stop_event.wait(interval)

        thread = threading.Thread(target=_monitor_loop, daemon=True)
        self._monitor_threads[key] = thread
        thread.start()

    def stop_monitor(self, ip: str, port: int) -> None:
        """Stop monitoring a server's popularity.

        Args:
            ip: Server IP address.
            port: Server port.
        """
        key = (ip, port)
        if key in self._monitor_stop_events:
            self._monitor_stop_events[key].set()
        if key in self._monitor_threads:
            self._monitor_threads[key].join(timeout=2.0)
            del self._monitor_threads[key]
            del self._monitor_stop_events[key]

    def stop_all_monitors(self) -> None:
        """Stop all active popularity monitors."""
        for key in list(self._monitor_stop_events.keys()):
            ip, port = key
            self.stop_monitor(ip, port)

    def get_popularity_history(self, ip: str, port: int) -> List[Dict[str, Any]]:
        """Get the popularity history for a monitored server.

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            List of dicts with 'timestamp' and 'players' keys.
        """
        return list(self._popularity_history.get((ip, port), []))

    # ------------------------------------------------------------------
    # Enhanced server queries (deep operations)
    # ------------------------------------------------------------------

    def get_server_revision(self, ip: str, port: int) -> str | None:
        """Get server code revision / build hash.

        Many DU servers expose a ``revision`` topic that returns the
        current code revision string (e.g. ``du-35.9.5``).

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            Revision string, or ``None`` if unavailable / unreachable.
        """
        result = self.query_server(ip, port, query="?revision")
        if not result:
            return None
        rev = result.get("revision", result.get("_value", ""))
        return str(rev) if rev else None

    def get_server_uptime(self, ip: str, port: int) -> int | None:
        """Get server uptime in seconds.

        Queries the ``?status`` endpoint and extracts the ``uptime``
        field when available.

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            Uptime in seconds, or ``None`` if unavailable.
        """
        result = self.query_server(ip, port, query="?status")
        if not result:
            return None
        raw = result.get("uptime", result.get("round_time", 0))
        try:
            return int(float(raw))
        except (ValueError, TypeError):
            return None

    def get_server_map(self, ip: str, port: int) -> str | None:
        """Get the current map name.

        DU servers often expose ``map_name`` or ``map`` via status.

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            Map name string, or ``None``.
        """
        result = self.query_server(ip, port, query="?status")
        if not result:
            return None
        for key in ("map_name", "map", "station_name", "level_name"):
            val = result.get(key)
            if val:
                return str(val)
        # Some servers embed the map inside the main status string
        status_val = result.get("_value", "")
        if isinstance(status_val, str) and "map" in status_val.lower():
            # Best-effort extraction
            return status_val.strip()
        return None

    def get_server_config(self, ip: str, port: int) -> dict | None:
        """Try to retrieve server configuration via Topic().

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            Dict of config key/value pairs, or ``None`` if unavailable.
        """
        result = self.query_server(ip, port, query="?config")
        if not result:
            return None
        # Filter out internal / meta keys
        config = {
            k: v for k, v in result.items()
            if not k.startswith("_") and k not in ("players", "active_players")
        }
        return config if config else None

    def get_admins_online(self, ip: str, port: int) -> list[str]:
        """Get the list of online admins.

        Requires the server to expose admin data via Topic().
        Some servers require authentication for this query.

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            List of admin BYOND keys. Empty list on failure.
        """
        result = self.query_server(ip, port, query="?admins")
        if not result:
            result = self.query_server(ip, port, query="?adminwho")
        if not result:
            return []
        admins_raw = result.get("admins", result.get("adminwho", ""))
        if isinstance(admins_raw, str) and admins_raw:
            return [a.strip() for a in admins_raw.split(",") if a.strip()]
        if isinstance(admins_raw, list):
            return [str(a).strip() for a in admins_raw if str(a).strip()]
        return []

    def get_bans_list(self, ip: str, port: int) -> list[dict]:
        """Try to retrieve the server's ban list.

        **Note:** Most servers restrict this query.  It may return an
        empty list even when bans exist.

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            List of ban dicts with keys ``ckey``, ``reason``,
            ``admin``, ``timestamp``. Empty list on failure.
        """
        result = self.query_server(ip, port, query="?bans")
        if not result:
            return []
        bans_raw = result.get("bans", result.get("banlist", ""))
        if isinstance(bans_raw, str) and bans_raw:
            bans: list[dict] = []
            for line in bans_raw.split("\n"):
                line = line.strip()
                if not line:
                    continue
                parts = line.split("|")
                entry: dict[str, str | int] = {"raw": line}
                if len(parts) >= 2:
                    entry["ckey"] = parts[0].strip()
                    entry["reason"] = parts[1].strip()
                if len(parts) >= 3:
                    entry["admin"] = parts[2].strip()
                if len(parts) >= 4:
                    try:
                        entry["timestamp"] = int(parts[3])
                    except ValueError:
                        entry["timestamp"] = parts[3]
                bans.append(entry)
            return bans
        if isinstance(bans_raw, list):
            return [b if isinstance(b, dict) else {"raw": str(b)} for b in bans_raw]
        return []

    def get_server_logs(self, ip: str, port: int, count: int = 50) -> list[str]:
        """Try to access server logs via Topic().

        Args:
            ip: Server IP address.
            port: Server port.
            count: Maximum number of log lines to retrieve.

        Returns:
            List of recent log lines. Empty list on failure.
        """
        query = f"?logs={{\"count\":{count}}}"
        result = self.query_server(ip, port, query=query)
        if not result:
            # Fallback: try plain query
            result = self.query_server(ip, port, query="?logs")
        if not result:
            return []
        logs_raw = result.get("logs", result.get("_value", ""))
        if isinstance(logs_raw, str) and logs_raw:
            lines = logs_raw.split("\n")
            return lines[:count] if count > 0 else lines
        if isinstance(logs_raw, list):
            return [str(line) for line in logs_raw[:count]]
        return []

    def get_combat_logs(self, ip: str, port: int, count: int = 50) -> list[str]:
        """Try to access combat-specific logs.

        Args:
            ip: Server IP address.
            port: Server port.
            count: Maximum number of log lines.

        Returns:
            List of recent combat log lines. Empty list on failure.
        """
        query = f"?combatlogs={{\"count\":{count}}}"
        result = self.query_server(ip, port, query=query)
        if not result:
            result = self.query_server(ip, port, query="?combat_logs")
        if not result:
            return []
        logs_raw = result.get("combat_logs", result.get("logs", result.get("_value", "")))
        if isinstance(logs_raw, str) and logs_raw:
            lines = logs_raw.split("\n")
            return lines[:count] if count > 0 else lines
        if isinstance(logs_raw, list):
            return [str(line) for line in logs_raw[:count]]
        return []

    def get_chat_logs(self, ip: str, port: int, count: int = 50) -> list[str]:
        """Try to access chat / say logs.

        Args:
            ip: Server IP address.
            port: Server port.
            count: Maximum number of log lines.

        Returns:
            List of recent chat log lines. Empty list on failure.
        """
        query = f"?chatlogs={{\"count\":{count}}}"
        result = self.query_server(ip, port, query=query)
        if not result:
            result = self.query_server(ip, port, query="?chat_logs")
        if not result:
            return []
        logs_raw = result.get("chat_logs", result.get("logs", result.get("_value", "")))
        if isinstance(logs_raw, str) and logs_raw:
            lines = logs_raw.split("\n")
            return lines[:count] if count > 0 else lines
        if isinstance(logs_raw, list):
            return [str(line) for line in logs_raw[:count]]
        return []

    def get_player_details(self, ip: str, port: int, ckey: str) -> dict | None:
        """Get detailed information about a specific player.

        Args:
            ip: Server IP address.
            port: Server port.
            ckey: Player BYOND key (ckey format).

        Returns:
            Dict with player details, or ``None`` on failure.
        """
        safe_ckey = "".join(c for c in ckey if c.isalnum() or c == "_")
        query = f"?player={{\"ckey\":\"{safe_ckey}\"}}"
        result = self.query_server(ip, port, query=query)
        if not result:
            return None
        details = {k: v for k, v in result.items() if not k.startswith("_")}
        if not details:
            return None
        details.setdefault("ckey", safe_ckey)
        return details

    def query_hub_listing(self, ip: str, port: int) -> dict | None:
        """Get BYOND hub listing info for this server.

        Queries the BYOND hub to see how the server is listed
        publicly.

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            Dict with hub listing data, or ``None``.
        """
        try:
            import json as _json
        except ImportError:
            return None

        # Attempt to query hub.byond.com for this server
        try:
            response = _query_raw(
                "hub.byond.com",
                80,
                f"?format=json&action=game&ip={ip}&port={port}",
                timeout=self.timeout,
            )
            if not response:
                return None
            json_start = response.find(b"{")
            if json_start < 0:
                return None
            data = _json.loads(response[json_start:])
            return dict(data) if isinstance(data, dict) else None
        except Exception:
            return None

    def get_server_rules(self, ip: str, port: int) -> list[str]:
        """Get server rules if exposed via Topic().

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            List of rule strings. Empty list on failure.
        """
        result = self.query_server(ip, port, query="?rules")
        if not result:
            return []
        rules_raw = result.get("rules", result.get("_value", ""))
        if isinstance(rules_raw, str) and rules_raw:
            return [r.strip() for r in rules_raw.split("\n") if r.strip()]
        if isinstance(rules_raw, list):
            return [str(r).strip() for r in rules_raw if str(r).strip()]
        return []

    def get_server_stats(self, ip: str, port: int) -> dict | None:
        """Get server statistics: total rounds, player peak, etc.

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            Dict with stats, or ``None`` on failure.
        """
        result = self.query_server(ip, port, query="?stats")
        if not result:
            return None
        stats = {k: v for k, v in result.items() if not k.startswith("_")}
        # Try to enrich with a status query
        try:
            status = self.query_server(ip, port, query="?status")
            if status:
                for key in ("players", "active_players", "max_players", "station_name"):
                    if key in status and key not in stats:
                        stats[key] = status[key]
        except Exception:
            pass
        return stats if stats else None

    def get_full_server_snapshot(self, ip: str, port: int) -> dict:
        """Get a comprehensive snapshot of the server.

        Aggregates results from multiple queries into a single dict.
        Safe to call even when some queries fail.

        Args:
            ip: Server IP address.
            port: Server port.

        Returns:
            Dict containing all available server information.
        """
        snapshot: dict[str, Any] = {
            "ip": ip,
            "port": port,
            "timestamp": time.time(),
            "reachable": False,
        }

        # Basic status
        status = self.query_server(ip, port, query="?status")
        if status:
            snapshot["reachable"] = True
            snapshot["status"] = status
            snapshot["players"] = int(status.get("players", 0))
            snapshot["max_players"] = int(status.get("active_players", status.get("max_players", 0)))
            snapshot["server_name"] = str(status.get("station_name", status.get("_value", "Unknown")))
        else:
            snapshot["players"] = 0
            snapshot["max_players"] = 0
            snapshot["server_name"] = "Unknown"

        # Player list
        snapshot["player_list"] = self.get_player_list(ip, port)

        # Extended info
        snapshot["revision"] = self.get_server_revision(ip, port)
        snapshot["uptime_seconds"] = self.get_server_uptime(ip, port)
        snapshot["map"] = self.get_server_map(ip, port)
        snapshot["config"] = self.get_server_config(ip, port)
        snapshot["admins_online"] = self.get_admins_online(ip, port)
        snapshot["bans"] = self.get_bans_list(ip, port)
        snapshot["rules"] = self.get_server_rules(ip, port)
        snapshot["stats"] = self.get_server_stats(ip, port)
        snapshot["hub_listing"] = self.query_hub_listing(ip, port)

        return snapshot


# ---------------------------------------------------------------------------
# TopicCommandBuilder — build complex Topic() commands with encoding
# ---------------------------------------------------------------------------
class TopicCommandBuilder:
    """Build complex BYOND Topic() commands with proper encoding.

    Provides static methods for constructing commonly used query strings
    and a flexible ``custom()`` method for arbitrary queries.

    Example:
        >>> cmd = TopicCommandBuilder.status()
        >>> TopicCommandBuilder.adminmsg("Hello admins", target="Admin_John")
    """

    @staticmethod
    def status() -> str:
        """Build a server status query.

        Returns:
            ``"?status"`` query string.
        """
        return "?status"

    @staticmethod
    def players() -> str:
        """Build a player list query.

        Returns:
            ``"?players"`` query string.
        """
        return "?players"

    @staticmethod
    def adminmsg(msg: str, target: str | None = None) -> str:
        """Build an admin-message query.

        Sends a message to online admins.  Some servers support a
        ``target`` parameter to direct the message to a specific admin.

        Args:
            msg: The message body (will be URL-encoded).
            target: Optional specific admin ckey to target.

        Returns:
            Formatted query string.
        """
        from urllib.parse import quote
        safe_msg = quote(str(msg)[:500])  # cap length
        if target:
            safe_target = "".join(c for c in target if c.isalnum() or c == "_")
            return f"?adminmsg={{\"msg\":\"{safe_msg}\",\"target\":\"{safe_target}\"}}"
        return f"?adminmsg={{\"msg\":\"{safe_msg}\"}}"

    @staticmethod
    def who() -> str:
        """Build a ``?who`` query (basic player count).

        Returns:
            ``"?who"`` query string.
        """
        return "?who"

    @staticmethod
    def revision() -> str:
        """Build a revision query.

        Returns:
            ``"?revision"`` query string.
        """
        return "?revision"

    @staticmethod
    def rules() -> str:
        """Build a server-rules query.

        Returns:
            ``"?rules"`` query string.
        """
        return "?rules"

    @staticmethod
    def logs(count: int = 50, log_type: str = "server") -> str:
        """Build a log-retrieval query.

        Args:
            count: Maximum number of log lines.
            log_type: One of ``"server"``, ``"combat"``, ``"chat"``.

        Returns:
            Formatted query string.
        """
        safe_type = log_type.lower()
        if safe_type not in ("server", "combat", "chat"):
            safe_type = "server"
        safe_count = max(1, min(count, 500))
        return f"?{safe_type}logs={{\"count\":{safe_count}}}"

    @staticmethod
    def player_info(ckey: str) -> str:
        """Build a player-detail query.

        Args:
            ckey: Player BYOND key.

        Returns:
            Formatted query string.
        """
        safe_ckey = "".join(c for c in ckey if c.isalnum() or c == "_")
        return f"?player={{\"ckey\":\"{safe_ckey}\"}}"

    @staticmethod
    def admins() -> str:
        """Build an admins-online query.

        Returns:
            ``"?admins"`` query string.
        """
        return "?admins"

    @staticmethod
    def custom(query: str, **params: Any) -> str:
        """Build a custom query with URL-encoded parameters.

        The leading ``?`` is added automatically if missing.

        Args:
            query: Base query name (e.g. ``"status"`` or ``"?status"``).
            **params: Keyword args become JSON object fields.

        Returns:
            Formatted query string.

        Raises:
            ValueError: If *query* is empty or contains illegal chars.
        """
        if not query or not isinstance(query, str):
            raise ValueError("query must be a non-empty string")

        # Validate query name (alphanumeric + underscore only)
        base = query.lstrip("?")
        if not base or not all(c.isalnum() or c == "_" for c in base):
            raise ValueError(f"Invalid query name: {base!r}")

        if not params:
            return f"?{base}"

        # Build JSON parameter object safely
        import json as _json
        param_json = _json.dumps(params, separators=(",", ":"), ensure_ascii=True)
        return f"?{base}={param_json}"


# ---------------------------------------------------------------------------
# Convenience helpers
# ---------------------------------------------------------------------------
def quick_status(ip: str, port: int, timeout: float = _TOPIC_TIMEOUT) -> dict:
    """One-shot server status query.

    Args:
        ip: Server IP address.
        port: Server port.
        timeout: Socket timeout in seconds.

    Returns:
        Parsed status dict. Empty on failure.
    """
    querier = TopicQuerier(timeout=timeout)
    return querier.query_server(ip, port, query="?status")


def quick_player_list(ip: str, port: int, timeout: float = _TOPIC_TIMEOUT) -> list[str]:
    """One-shot player list query.

    Args:
        ip: Server IP address.
        port: Server port.
        timeout: Socket timeout in seconds.

    Returns:
        List of player BYOND keys. Empty on failure.
    """
    querier = TopicQuerier(timeout=timeout)
    return querier.get_player_list(ip, port)


def quick_snapshot(ip: str, port: int, timeout: float = _TOPIC_TIMEOUT) -> dict:
    """One-shot full server snapshot.

    Args:
        ip: Server IP address.
        port: Server port.
        timeout: Socket timeout in seconds.

    Returns:
        Comprehensive server snapshot dict.
    """
    querier = TopicQuerier(timeout=timeout)
    return querier.get_full_server_snapshot(ip, port)
