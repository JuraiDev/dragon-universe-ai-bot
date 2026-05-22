"""
Proxy Manager — SOCKS5/HTTP proxy management for multi-account operation.

Manages a pool of proxy servers with health checking, latency measurement,
account binding, geographic selection, and automatic rotation strategies.
"""

from __future__ import annotations

import json
import logging
import os
import random
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger: logging.Logger = logging.getLogger(__name__)

try:
    import requests

    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False
    logger.warning("requests not installed — proxy testing disabled")


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class ProxyEntry:
    """Represents a single proxy server configuration.

    Attributes:
        proxy_id: Unique identifier for this proxy entry.
        host: Proxy hostname or IP address.
        port: Proxy port number.
        username: Optional authentication username.
        password: Optional authentication password.
        proxy_type: Protocol type — 'socks5', 'http', or 'https'.
        region: Geographic region code (e.g., 'US', 'EU', 'ASIA').
        latency_ms: Last measured latency in milliseconds.
        is_working: Whether the proxy passed the last health check.
        fail_count: Consecutive failure counter.
        use_count: Total number of times this proxy was assigned.
        last_tested: Unix timestamp of the last health check.
        added_at: Unix timestamp when the proxy was added.
        notes: Optional free-form notes.
    """

    proxy_id: str
    host: str
    port: int
    username: Optional[str] = None
    password: Optional[str] = None
    proxy_type: str = "socks5"
    region: str = "unknown"
    latency_ms: float = -1.0
    is_working: bool = True
    fail_count: int = 0
    use_count: int = 0
    last_tested: float = 0.0
    added_at: float = field(default_factory=time.time)
    notes: Optional[str] = None

    def to_url(self) -> str:
        """Return the proxy URL string for use with requests."""
        if self.username and self.password:
            auth = f"{self.username}:{self.password}@"
        else:
            auth = ""
        return f"{self.proxy_type}://{auth}{self.host}:{self.port}"

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dictionary."""
        return {
            "proxy_id": self.proxy_id,
            "host": self.host,
            "port": self.port,
            "username": self.username,
            "password": self.password,
            "proxy_type": self.proxy_type,
            "region": self.region,
            "latency_ms": self.latency_ms,
            "is_working": self.is_working,
            "fail_count": self.fail_count,
            "use_count": self.use_count,
            "last_tested": self.last_tested,
            "added_at": self.added_at,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProxyEntry":
        """Deserialize from a dictionary."""
        return cls(
            proxy_id=data.get("proxy_id", ""),
            host=data["host"],
            port=data["port"],
            username=data.get("username"),
            password=data.get("password"),
            proxy_type=data.get("proxy_type", "socks5"),
            region=data.get("region", "unknown"),
            latency_ms=data.get("latency_ms", -1.0),
            is_working=data.get("is_working", True),
            fail_count=data.get("fail_count", 0),
            use_count=data.get("use_count", 0),
            last_tested=data.get("last_tested", 0.0),
            added_at=data.get("added_at", time.time()),
            notes=data.get("notes"),
        )


# ---------------------------------------------------------------------------
# ProxyManager
# ---------------------------------------------------------------------------


class ProxyManager:
    """Manage SOCKS5/HTTP proxies for multi-account BYOND operation.

    Maintains a SQLite-backed proxy pool with health checking,
    latency tracking, account binding, and geographic selection.

    Attributes:
        db_path: Path to the SQLite database file.
        _lock: Thread-level lock for safe concurrent access.
    """

    _SCHEMA: str = """
        CREATE TABLE IF NOT EXISTS proxies (
            proxy_id TEXT PRIMARY KEY,
            host TEXT NOT NULL,
            port INTEGER NOT NULL,
            username TEXT,
            password TEXT,
            proxy_type TEXT DEFAULT 'socks5',
            region TEXT DEFAULT 'unknown',
            latency_ms REAL DEFAULT -1,
            is_working INTEGER DEFAULT 1,
            fail_count INTEGER DEFAULT 0,
            use_count INTEGER DEFAULT 0,
            last_tested REAL DEFAULT 0,
            added_at REAL NOT NULL,
            notes TEXT
        );
        CREATE TABLE IF NOT EXISTS proxy_bindings (
            account TEXT PRIMARY KEY,
            proxy_id TEXT NOT NULL,
            bound_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_working ON proxies(is_working);
        CREATE INDEX IF NOT EXISTS idx_region ON proxies(region);
        CREATE INDEX IF NOT EXISTS idx_latency ON proxies(latency_ms);
    """

    def __init__(self, config_path: str = "data/proxies.json") -> None:
        """Initialize the ProxyManager.

        Args:
            config_path: Used to derive the database path from the config file.
        """
        self.config_path: str = config_path
        self.db_path: str = config_path.replace(".json", ".db")
        self._lock: threading.RLock = threading.RLock()

        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        """Open a SQLite connection with row factory."""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """Create proxy tables if they do not exist."""
        with self._get_conn() as conn:
            conn.executescript(self._SCHEMA)

    def _row_to_entry(self, row: sqlite3.Row) -> ProxyEntry:
        """Convert a database row to a ProxyEntry dataclass."""
        return ProxyEntry(
            proxy_id=row["proxy_id"],
            host=row["host"],
            port=row["port"],
            username=row["username"],
            password=row["password"],
            proxy_type=row["proxy_type"],
            region=row["region"],
            latency_ms=row["latency_ms"],
            is_working=bool(row["is_working"]),
            fail_count=row["fail_count"],
            use_count=row["use_count"],
            last_tested=row["last_tested"],
            added_at=row["added_at"],
            notes=row["notes"],
        )

    def _generate_id(self, host: str, port: int) -> str:
        """Generate a unique proxy ID from host and port."""
        return f"{host.replace('.', '_')}_{port}"

    # -- CRUD operations ----------------------------------------------------

    def add_proxy(
        self,
        host: str,
        port: int,
        username: Optional[str] = None,
        password: Optional[str] = None,
        proxy_type: str = "socks5",
        region: str = "unknown",
        notes: Optional[str] = None,
    ) -> str:
        """Add a new proxy to the pool.

        Args:
            host: Proxy hostname or IP.
            port: Proxy port.
            username: Optional auth username.
            password: Optional auth password.
            proxy_type: 'socks5', 'http', or 'https'.
            region: Geographic region code.
            notes: Optional notes.

        Returns:
            The generated proxy_id.
        """
        proxy_id = self._generate_id(host, port)
        now = time.time()

        with self._get_conn() as conn:
            conn.execute(
                """
                INSERT INTO proxies
                    (proxy_id, host, port, username, password,
                     proxy_type, region, added_at, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(proxy_id) DO UPDATE SET
                    username=excluded.username,
                    password=excluded.password,
                    proxy_type=excluded.proxy_type,
                    region=excluded.region,
                    notes=excluded.notes
                """,
                (proxy_id, host, port, username, password,
                 proxy_type, region, now, notes),
            )

        logger.info("Added proxy %s (%s:%d)", proxy_id, host, port)
        return proxy_id

    def remove_proxy(self, proxy_id: str) -> None:
        """Remove a proxy from the pool.

        Args:
            proxy_id: The proxy to remove.
        """
        with self._get_conn() as conn:
            conn.execute("DELETE FROM proxies WHERE proxy_id = ?", (proxy_id,))
            conn.execute(
                "DELETE FROM proxy_bindings WHERE proxy_id = ?", (proxy_id,)
            )
        logger.info("Removed proxy '%s'", proxy_id)

    def get_proxy(self, account: Optional[str] = None) -> Optional[ProxyEntry]:
        """Get the best available proxy.

        If *account* is provided and a binding exists, returns the bound
        proxy. Otherwise returns the working proxy with lowest latency
        that has not exceeded its failure threshold.

        Args:
            account: Optional account to look up binding for.

        Returns:
            A ProxyEntry or None if no suitable proxy is available.
        """
        with self._lock:
            # Check for existing binding
            if account:
                with self._get_conn() as conn:
                    row = conn.execute(
                        """
                        SELECT p.* FROM proxies p
                        JOIN proxy_bindings b ON p.proxy_id = b.proxy_id
                        WHERE b.account = ?
                        """,
                        (account,),
                    ).fetchone()
                    if row:
                        entry = self._row_to_entry(row)
                        if entry.is_working and entry.fail_count < 5:
                            return entry

            # Find best available: working, sorted by latency, low fail count
            with self._get_conn() as conn:
                row = conn.execute(
                    """
                    SELECT * FROM proxies
                    WHERE is_working = 1 AND fail_count < 5
                    ORDER BY latency_ms ASC, use_count ASC
                    LIMIT 1
                    """,
                ).fetchone()

            if row is None:
                logger.debug("No working proxies available")
                return None

            entry = self._row_to_entry(row)

            # Increment use count
            conn.execute(
                "UPDATE proxies SET use_count = use_count + 1 WHERE proxy_id = ?",
                (entry.proxy_id,),
            )

            return entry

    def rotate_proxy(self, account: str) -> Optional[ProxyEntry]:
        """Rotate to the next proxy for an account.

        Unbinds the current proxy and assigns the next best available one.

        Args:
            account: The account to rotate proxy for.

        Returns:
            The newly assigned ProxyEntry, or None if none available.
        """
        with self._lock:
            # Get current binding
            with self._get_conn() as conn:
                old = conn.execute(
                    "SELECT proxy_id FROM proxy_bindings WHERE account = ?",
                    (account,),
                ).fetchone()
                old_id = old["proxy_id"] if old else None

            # Find next proxy (exclude current)
            with self._get_conn() as conn:
                query = """
                    SELECT * FROM proxies
                    WHERE is_working = 1 AND fail_count < 5
                """
                params: tuple = ()
                if old_id:
                    query += " AND proxy_id != ?"
                    params = (old_id,)
                query += " ORDER BY use_count ASC, latency_ms ASC LIMIT 1"

                row = conn.execute(query, params).fetchone()

            if row is None:
                logger.warning("No alternative proxy available for '%s'", account)
                return None

            new_entry = self._row_to_entry(row)

            # Update binding
            now = time.time()
            with self._get_conn() as conn:
                conn.execute(
                    """
                    INSERT INTO proxy_bindings (account, proxy_id, bound_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(account) DO UPDATE SET
                        proxy_id=excluded.proxy_id,
                        bound_at=excluded.bound_at
                    """,
                    (account, new_entry.proxy_id, now),
                )

            logger.info(
                "Rotated proxy for '%s': %s -> %s",
                account, old_id, new_entry.proxy_id,
            )
            return new_entry

    def bind_proxy(self, account: str, proxy_id: str) -> None:
        """Manually bind an account to a specific proxy.

        Args:
            account: The account username.
            proxy_id: The proxy to bind.
        """
        now = time.time()
        with self._get_conn() as conn:
            conn.execute(
                """
                INSERT INTO proxy_bindings (account, proxy_id, bound_at)
                VALUES (?, ?, ?)
                ON CONFLICT(account) DO UPDATE SET
                    proxy_id=excluded.proxy_id,
                    bound_at=excluded.bound_at
                """,
                (account, proxy_id, now),
            )
        logger.debug("Bound account '%s' to proxy '%s'", account, proxy_id)

    def unbind_account(self, account: str) -> None:
        """Remove proxy binding for an account.

        Args:
            account: The account to unbind.
        """
        with self._get_conn() as conn:
            conn.execute(
                "DELETE FROM proxy_bindings WHERE account = ?", (account,)
            )

    # -- Health checking ----------------------------------------------------

    def test_proxy(self, proxy: ProxyEntry) -> bool:
        """Test if a proxy is working and measure latency.

        Performs an HTTP GET through the proxy to a test URL and
        measures the round-trip time.

        Args:
            proxy: The ProxyEntry to test.

        Returns:
            True if the proxy is functional.
        """
        if not HAS_REQUESTS:
            logger.debug("requests not available — skipping proxy test")
            return True  # Assume working if we can't test

        proxies = {
            "http": proxy.to_url(),
            "https": proxy.to_url(),
        }

        start = time.time()
        try:
            resp = requests.get(
                "https://httpbin.org/ip",
                proxies=proxies,
                timeout=15,
            )
            elapsed = (time.time() - start) * 1000  # ms

            if resp.status_code == 200:
                self._update_proxy_status(proxy.proxy_id, True, elapsed)
                logger.debug(
                    "Proxy %s OK — %.1f ms", proxy.proxy_id, elapsed
                )
                return True
            else:
                self._update_proxy_status(proxy.proxy_id, False, elapsed)
                logger.warning(
                    "Proxy %s returned HTTP %d",
                    proxy.proxy_id, resp.status_code,
                )
                return False

        except requests.Timeout:
            self._update_proxy_status(proxy.proxy_id, False, 30000.0)
            logger.warning("Proxy %s timed out", proxy.proxy_id)
            return False
        except requests.ConnectionError:
            self._update_proxy_status(proxy.proxy_id, False, -1.0)
            logger.warning("Proxy %s connection error", proxy.proxy_id)
            return False
        except Exception:
            self._update_proxy_status(proxy.proxy_id, False, -1.0)
            logger.exception("Unexpected error testing proxy %s", proxy.proxy_id)
            return False

    def test_all_proxies(self) -> dict[str, Any]:
        """Test all proxies in the pool.

        Returns:
            Dict with 'working' and 'dead' lists of proxy IDs, plus 'summary'.
        """
        all_proxies = self.list_proxies()
        working: list[str] = []
        dead: list[str] = []

        logger.info("Testing %d proxies...", len(all_proxies))
        for proxy in all_proxies:
            if self.test_proxy(proxy):
                working.append(proxy.proxy_id)
            else:
                dead.append(proxy.proxy_id)

        result: dict[str, Any] = {
            "working": working,
            "dead": dead,
            "total": len(all_proxies),
            "working_count": len(working),
            "dead_count": len(dead),
        }
        logger.info(
            "Proxy test complete: %d working, %d dead",
            len(working), len(dead),
        )
        return result

    def _update_proxy_status(
        self, proxy_id: str, is_working: bool, latency_ms: float
    ) -> None:
        """Update a proxy's status after a health check."""
        now = time.time()
        with self._get_conn() as conn:
            if is_working:
                conn.execute(
                    """
                    UPDATE proxies
                    SET is_working = 1, latency_ms = ?,
                        fail_count = 0, last_tested = ?
                    WHERE proxy_id = ?
                    """,
                    (latency_ms, now, proxy_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE proxies
                    SET is_working = 0, latency_ms = ?,
                        fail_count = fail_count + 1, last_tested = ?
                    WHERE proxy_id = ?
                    """,
                    (latency_ms, now, proxy_id),
                )

    # -- Queries ------------------------------------------------------------

    def get_proxy_for_region(self, region: str) -> Optional[ProxyEntry]:
        """Get the best working proxy for a target region.

        Args:
            region: Region code like 'US', 'EU', 'ASIA'.

        Returns:
            Best ProxyEntry for the region, or None.
        """
        with self._get_conn() as conn:
            row = conn.execute(
                """
                SELECT * FROM proxies
                WHERE region = ? AND is_working = 1 AND fail_count < 5
                ORDER BY latency_ms ASC
                LIMIT 1
                """,
                (region,),
            ).fetchone()

        return self._row_to_entry(row) if row else None

    def list_proxies(
        self, working_only: bool = False
    ) -> list[ProxyEntry]:
        """List all proxies.

        Args:
            working_only: If True, filter to working proxies only.

        Returns:
            List of ProxyEntry objects.
        """
        with self._get_conn() as conn:
            if working_only:
                rows = conn.execute(
                    "SELECT * FROM proxies WHERE is_working = 1"
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM proxies").fetchall()

        return [self._row_to_entry(row) for row in rows]

    def get_stats(self) -> dict[str, Any]:
        """Get proxy pool statistics.

        Returns:
            Dict with total, working, dead, and average latency.
        """
        with self._get_conn() as conn:
            total = conn.execute(
                "SELECT COUNT(*) FROM proxies"
            ).fetchone()[0]
            working = conn.execute(
                "SELECT COUNT(*) FROM proxies WHERE is_working = 1"
            ).fetchone()[0]
            avg_latency = conn.execute(
                """
                SELECT AVG(latency_ms) FROM proxies
                WHERE is_working = 1 AND latency_ms > 0
                """,
            ).fetchone()[0] or 0.0

        return {
            "total": total,
            "working": working,
            "dead": total - working,
            "average_latency_ms": round(avg_latency, 1),
        }

    # -- Bulk loading -------------------------------------------------------

    def load_from_file(self, path: str) -> int:
        """Load proxy list from a text file.

        Expected format per line::

            host:port
            host:port:username:password
            host:port:username:password:socks5:US

        Args:
            path: Path to the proxy list file.

        Returns:
            Number of proxies loaded.
        """
        if not os.path.exists(path):
            logger.error("Proxy file not found: %s", path)
            return 0

        loaded = 0
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue

                parts = line.split(":")
                if len(parts) < 2:
                    continue

                host = parts[0]
                try:
                    port = int(parts[1])
                except ValueError:
                    continue

                username = parts[2] if len(parts) > 2 else None
                password = parts[3] if len(parts) > 3 else None
                ptype = parts[4] if len(parts) > 4 else "socks5"
                region = parts[5] if len(parts) > 5 else "unknown"

                self.add_proxy(host, port, username, password, ptype, region)
                loaded += 1

        logger.info("Loaded %d proxies from '%s'", loaded, path)
        return loaded

    def export_to_file(self, path: str) -> int:
        """Export working proxies to a text file.

        Args:
            path: Destination file path.

        Returns:
            Number of proxies exported.
        """
        proxies = self.list_proxies(working_only=True)
        with open(path, "w", encoding="utf-8") as fh:
            for p in proxies:
                line = f"{p.host}:{p.port}"
                if p.username and p.password:
                    line += f":{p.username}:{p.password}"
                line += f":{p.proxy_type}:{p.region}\n"
                fh.write(line)

        logger.info("Exported %d proxies to '%s'", len(proxies), path)
        return len(proxies)


# ---------------------------------------------------------------------------
# ProxyRotator — Automatic proxy rotation with configurable strategies
# ---------------------------------------------------------------------------


class ProxyRotator:
    """Automatic proxy rotation with configurable selection strategies.

    Supports round_robin, random, least_used, and best_latency strategies.
    Integrates with ProxyManager to provide seamless rotation.

    Attributes:
        proxy_manager: The ProxyManager to pull proxies from.
        strategy: Selection strategy name.
        _index: Current position for round_robin.
        _history: Use count tracking for least_used strategy.
    """

    VALID_STRATEGIES: set[str] = {
        "round_robin", "random", "least_used", "best_latency",
    }

    def __init__(
        self,
        proxy_manager: ProxyManager,
        strategy: str = "round_robin",
    ) -> None:
        """Initialize the rotator.

        Args:
            proxy_manager: ProxyManager instance to source proxies from.
            strategy: One of 'round_robin', 'random', 'least_used',
                      or 'best_latency'.

        Raises:
            ValueError: If the strategy is not recognized.
        """
        if strategy not in self.VALID_STRATEGIES:
            raise ValueError(
                f"Unknown strategy '{strategy}'. "
                f"Valid: {self.VALID_STRATEGIES}"
            )

        self.proxy_manager: ProxyManager = proxy_manager
        self.strategy: str = strategy
        self._index: int = 0
        self._history: dict[str, int] = {}
        self._lock: threading.Lock = threading.Lock()

    def get_next(self) -> Optional[ProxyEntry]:
        """Get the next proxy according to the current strategy.

        Returns:
            The selected ProxyEntry, or None if no proxies are available.
        """
        with self._lock:
            proxies = self.proxy_manager.list_proxies(working_only=True)
            if not proxies:
                return None

            if self.strategy == "round_robin":
                entry = proxies[self._index % len(proxies)]
                self._index += 1
                return entry

            elif self.strategy == "random":
                return random.choice(proxies)

            elif self.strategy == "least_used":
                return min(proxies, key=lambda p: p.use_count)

            elif self.strategy == "best_latency":
                # Filter out untested (-1) and sort by latency
                tested = [p for p in proxies if p.latency_ms > 0]
                if tested:
                    return min(tested, key=lambda p: p.latency_ms)
                return proxies[0]

            return None  # Should not reach here

    def mark_used(self, proxy: ProxyEntry) -> None:
        """Mark a proxy as having been used.

        Args:
            proxy: The proxy that was used.
        """
        self._history[proxy.proxy_id] = (
            self._history.get(proxy.proxy_id, 0) + 1
        )

    def mark_failed(self, proxy: ProxyEntry) -> None:
        """Mark a proxy as having failed.

        Args:
            proxy: The proxy that failed.
        """
        self.proxy_manager._update_proxy_status(
            proxy.proxy_id, False, -1.0
        )
        logger.debug("Marked proxy '%s' as failed", proxy.proxy_id)

    def set_strategy(self, strategy: str) -> None:
        """Change the rotation strategy at runtime.

        Args:
            strategy: New strategy name.

        Raises:
            ValueError: If the strategy is not recognized.
        """
        if strategy not in self.VALID_STRATEGIES:
            raise ValueError(
                f"Unknown strategy '{strategy}'. "
                f"Valid: {self.VALID_STRATEGIES}"
            )
        self.strategy = strategy
        logger.info("Proxy rotation strategy changed to '%s'", strategy)
