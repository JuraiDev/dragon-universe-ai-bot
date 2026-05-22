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
