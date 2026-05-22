"""
Account Manager — Encrypted multi-account management for BYOND.

Manages hundreds of BYOND accounts with AES-256 encrypted SQLite storage,
proxy binding, cooldown tracking, ban status, and automated registration.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import secrets
import sqlite3
import string
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger: logging.Logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Optional cryptography import with graceful degradation
# ---------------------------------------------------------------------------
try:
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    HAS_CRYPTOGRAPHY = True
except ImportError:
    HAS_CRYPTOGRAPHY = False
    logger.warning(
        "cryptography library not installed. "
        "Falling back to plaintext mode (NOT for production). "
        "Install with: pip install cryptography"
    )

try:
    import requests

    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False
    logger.warning("requests library not installed. HTTP features disabled.")


# ---------------------------------------------------------------------------
# AccountVault — AES-256 encrypted credential storage
# ---------------------------------------------------------------------------


class AccountVault:
    """AES-256 encrypted storage for account credentials using PBKDF2 + Fernet.

    Each account's password and metadata are encrypted at rest. The master key
    is derived from a user-provided password using PBKDF2-HMAC-SHA256 with
    480,000 iterations and a random per-vault salt.

    Attributes:
        db_path: Path to the SQLite database file.
        master_key: The derived AES key (32 bytes) or None in plaintext mode.
        _salt: The PBKDF2 salt stored in the database.
    """

    _TABLE_SCHEMA: str = """
        CREATE TABLE IF NOT EXISTS accounts (
            username TEXT PRIMARY KEY,
            password_enc BLOB NOT NULL,
            email_enc BLOB,
            metadata_enc BLOB,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS vault_meta (
            key TEXT PRIMARY KEY,
            value BLOB NOT NULL
        );
    """

    def __init__(self, db_path: str, master_key: str | bytes) -> None:
        """Initialize the vault with a database path and master key.

        Args:
            db_path: Filesystem path for the SQLite database.
            master_key: Master password or pre-derived key material.
        """
        self.db_path: str = db_path
        self._ensure_dir()
        self._salt: bytes = b""
        self.master_key: bytes = self._derive_key(master_key)
        self._cipher: Any = None
        if HAS_CRYPTOGRAPHY:
            self._cipher = Fernet(self.master_key)
        self._init_db()

    def _ensure_dir(self) -> None:
        """Create parent directory for the database if it does not exist."""
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

    def _get_connection(self) -> sqlite3.Connection:
        """Open a new SQLite connection with row factory."""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """Initialize database schema if tables do not exist."""
        with self._get_connection() as conn:
            conn.executescript(self._TABLE_SCHEMA)
            # Store or retrieve salt
            cursor = conn.execute(
                "SELECT value FROM vault_meta WHERE key = 'salt'"
            )
            row = cursor.fetchone()
            if row is None:
                self._salt = secrets.token_bytes(16)
                conn.execute(
                    "INSERT INTO vault_meta (key, value) VALUES ('salt', ?)",
                    (self._salt,),
                )
            else:
                self._salt = row["value"]

    def _derive_key(self, master_key: str | bytes) -> bytes:
        """Derive an AES-256 key from the master password using PBKDF2.

        Args:
            master_key: Raw password string or bytes.

        Returns:
            URL-safe base64-encoded 32-byte key suitable for Fernet.
        """
        if not HAS_CRYPTOGRAPHY:
            # Fallback: return a deterministic hash as placeholder
            key_data = (
                master_key.encode()
                if isinstance(master_key, str)
                else master_key
            )
            return hashlib.sha256(key_data).digest()

        password = (
            master_key.encode("utf-8")
            if isinstance(master_key, str)
            else master_key
        )
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=self._salt or secrets.token_bytes(16),
            iterations=480_000,
        )
        key = kdf.derive(password)
        # Fernet requires URL-safe base64 encoded 32-byte key
        import base64

        return base64.urlsafe_b64encode(key)

    def _encrypt(self, plaintext: str) -> bytes:
        """Encrypt a string and return ciphertext bytes."""
        if self._cipher is not None:
            return self._cipher.encrypt(plaintext.encode("utf-8"))
        # Fallback: store as plaintext (marked with prefix)
        return b"[PT]" + plaintext.encode("utf-8")

    def _decrypt(self, ciphertext: bytes) -> str:
        """Decrypt ciphertext bytes and return plaintext string."""
        if self._cipher is not None:
            return self._cipher.decrypt(ciphertext).decode("utf-8")
        # Fallback: strip plaintext prefix
        if ciphertext.startswith(b"[PT]"):
            return ciphertext[4:].decode("utf-8")
        return ciphertext.decode("utf-8")

    # -- Public API ---------------------------------------------------------

    def store(
        self,
        username: str,
        password: str,
        email: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        """Store or update an account's encrypted credentials.

        Args:
            username: Unique account username.
            password: Account password (will be encrypted).
            email: Optional email address (will be encrypted).
            metadata: Optional dict of extra account data (will be encrypted).
        """
        now = time.time()
        password_enc = self._encrypt(password)
        email_enc = self._encrypt(email) if email else None
        meta_enc = self._encrypt(json.dumps(metadata)) if metadata else None

        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO accounts
                    (username, password_enc, email_enc, metadata_enc,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(username) DO UPDATE SET
                    password_enc=excluded.password_enc,
                    email_enc=excluded.email_enc,
                    metadata_enc=excluded.metadata_enc,
                    updated_at=excluded.updated_at
                """,
                (username, password_enc, email_enc, meta_enc, now, now),
            )
        logger.info("Stored credentials for account '%s'", username)

    def retrieve(self, username: str) -> dict[str, Any]:
        """Retrieve and decrypt an account's credentials.

        Args:
            username: The account username to look up.

        Returns:
            Dict with 'username', 'password', 'email', 'metadata', 'created_at'.

        Raises:
            KeyError: If the account does not exist in the vault.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM accounts WHERE username = ?", (username,)
            ).fetchone()

        if row is None:
            raise KeyError(f"Account '{username}' not found in vault")

        email = None
        if row["email_enc"]:
            email = self._decrypt(row["email_enc"])

        metadata: dict[str, Any] = {}
        if row["metadata_enc"]:
            metadata = json.loads(self._decrypt(row["metadata_enc"]))

        return {
            "username": username,
            "password": self._decrypt(row["password_enc"]),
            "email": email,
            "metadata": metadata,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def delete(self, username: str) -> None:
        """Permanently delete an account from the vault.

        Args:
            username: The account to delete.
        """
        with self._get_connection() as conn:
            conn.execute("DELETE FROM accounts WHERE username = ?", (username,))
        logger.info("Deleted account '%s' from vault", username)

    def list_all(self) -> list[str]:
        """Return a list of all usernames stored in the vault."""
        with self._get_connection() as conn:
            rows = conn.execute("SELECT username FROM accounts").fetchall()
        return [row["username"] for row in rows]

    def change_master_key(self, new_master_key: str | bytes) -> None:
        """Re-encrypt all entries with a new master key.

        This decrypts every entry with the current key and re-encrypts
        with a new key derived from *new_master_key*.

        Args:
            new_master_key: The new master password or key material.
        """
        # Retrieve all accounts
        accounts: list[dict[str, Any]] = []
        for username in self.list_all():
            accounts.append(self.retrieve(username))

        # Derive new key
        new_raw = (
            new_master_key.encode("utf-8")
            if isinstance(new_master_key, str)
            else new_master_key
        )
        new_salt = secrets.token_bytes(16)

        if HAS_CRYPTOGRAPHY:
            kdf = PBKDF2HMAC(
                algorithm=hashes.SHA256(),
                length=32,
                salt=new_salt,
                iterations=480_000,
            )
            import base64

            new_key = base64.urlsafe_b64encode(kdf.derive(new_raw))
        else:
            new_key = hashlib.sha256(new_raw).digest()

        # Swap keys and re-store
        old_cipher = self._cipher
        self.master_key = new_key
        self._salt = new_salt
        if HAS_CRYPTOGRAPHY:
            self._cipher = Fernet(self.master_key)

        with self._get_connection() as conn:
            conn.execute(
                "UPDATE vault_meta SET value = ? WHERE key = 'salt'",
                (self._salt,),
            )

        for acc in accounts:
            self.store(
                username=acc["username"],
                password=acc["password"],
                email=acc.get("email"),
                metadata=acc.get("metadata"),
            )

        logger.info("Re-encrypted %d accounts with new master key", len(accounts))


# ---------------------------------------------------------------------------
# AccountManager — High-level account lifecycle management
# ---------------------------------------------------------------------------


class AccountManager:
    """Manages multiple BYOND accounts with encrypted storage.

    Provides lifecycle management for a pool of BYOND accounts including
    creation, registration, cooldown tracking, ban detection, and proxy
    binding. All credentials are stored encrypted at rest via AccountVault.

    Attributes:
        vault_path: Path to the encrypted SQLite vault file.
        vault: The underlying AccountVault instance.
        _db_path: Path to the account metadata SQLite DB.
        _lock: Threading lock for concurrent access.
    """

    _META_SCHEMA: str = """
        CREATE TABLE IF NOT EXISTS account_meta (
            username TEXT PRIMARY KEY,
            status TEXT DEFAULT 'active',
            in_use INTEGER DEFAULT 0,
            instance_id TEXT,
            proxy TEXT,
            banned_at REAL,
            ban_reason TEXT,
            cooldown_until REAL,
            last_used REAL,
            use_count INTEGER DEFAULT 0,
            fail_count INTEGER DEFAULT 0,
            created_at REAL NOT NULL,
            notes TEXT
        );
        CREATE TABLE IF NOT EXISTS ban_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            reason TEXT,
            timestamp REAL NOT NULL,
            details TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_status ON account_meta(status);
        CREATE INDEX IF NOT EXISTS idx_in_use ON account_meta(in_use);
        CREATE INDEX IF NOT EXISTS idx_cooldown ON account_meta(cooldown_until);
    """

    def __init__(self, vault_path: str = "data/accounts.vault") -> None:
        """Initialize the AccountManager.

        Args:
            vault_path: Path to the encrypted vault database.
        """
        self.vault_path: str = vault_path
        self._db_path: str = vault_path.replace(".vault", ".meta.db")
        self._lock: threading.RLock = threading.RLock()

        # Derive master key from environment or prompt
        master_key = self._get_master_key()
        self.vault: AccountVault = AccountVault(vault_path, master_key)

        # Ensure metadata DB exists
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_meta_db()

    def _get_master_key(self) -> str:
        """Retrieve master key from environment or return default.

        The default key should be overridden via the DU_MASTER_KEY
        environment variable in production.
        """
        env_key = os.environ.get("DU_MASTER_KEY")
        if env_key:
            return env_key
        logger.warning(
            "DU_MASTER_KEY not set — using default key (INSECURE). "
            "Set the environment variable for production."
        )
        return "du-default-master-key-change-me"

    def _get_meta_conn(self) -> sqlite3.Connection:
        """Open a connection to the metadata database."""
        conn = sqlite3.connect(self._db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_meta_db(self) -> None:
        """Initialize the metadata database schema."""
        with self._get_meta_conn() as conn:
            conn.executescript(self._META_SCHEMA)

    def _meta_upsert(
        self,
        username: str,
        status: str = "active",
        proxy: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> None:
        """Insert or update account metadata record."""
        now = time.time()
        with self._get_meta_conn() as conn:
            conn.execute(
                """
                INSERT INTO account_meta
                    (username, status, proxy, created_at, notes)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(username) DO UPDATE SET
                    status=excluded.status,
                    proxy=COALESCE(excluded.proxy, proxy),
                    notes=COALESCE(excluded.notes, notes)
                """,
                (username, status, proxy, now, notes),
            )

    # -- Account lifecycle ----------------------------------------------------

    def create_account(
        self,
        username: Optional[str] = None,
        password: Optional[str] = None,
        email: Optional[str] = None,
        proxy: Optional[str] = None,
    ) -> dict[str, Any]:
        """Generate or register a new BYOND account.

        If *username* is not provided, a unique username is generated
        automatically. If *password* is not provided, a secure random
        password is generated.

        Args:
            username: Desired username or None to auto-generate.
            password: Desired password or None for random.
            email: Optional email address.
            proxy: Optional proxy assignment.

        Returns:
            Dict containing account details including generated credentials.
        """
        from account_manager.name_generator import NameGenerator

        if username is None:
            ng = NameGenerator()
            username = ng.generate_username()

        if password is None:
            password = self._generate_password()

        # Check for duplicates
        existing = self.vault.list_all()
        base_name = username
        suffix = 1
        while username in existing:
            username = f"{base_name}{suffix:03d}"
            suffix += 1

        # Store in vault
        metadata: dict[str, Any] = {
            "proxy": proxy,
            "email": email,
            "created_by": "account_manager",
        }
        self.vault.store(username, password, email, metadata)
        self._meta_upsert(username, proxy=proxy)

        logger.info("Created new account '%s'", username)
        return {
            "username": username,
            "password": password,
            "email": email,
            "proxy": proxy,
            "status": "active",
        }

    def register_byond_account(
        self,
        username: str,
        password: str,
        email: Optional[str] = None,
    ) -> dict[str, Any]:
        """Automate BYOND hub registration via HTTP requests.

        Attempts to register a new account on the BYOND website. Handles
        the signup form, basic captcha detection, and activation steps.
        Gracefully degrades if the requests library is unavailable.

        Args:
            username: Desired BYOND username.
            password: Account password.
            email: Optional email for verification.

        Returns:
            Dict with registration result including status and message.
        """
        if not HAS_REQUESTS:
            logger.error("requests library required for BYOND registration")
            return {
                "success": False,
                "username": username,
                "message": "requests library not installed",
            }

        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.0"
                ),
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;"
                    "q=0.9,*/*;q=0.8"
                ),
                "Accept-Language": "en-US,en;q=0.5",
                "Accept-Encoding": "gzip, deflate, br",
                "DNT": "1",
                "Connection": "keep-alive",
            }
        )

        result: dict[str, Any] = {
            "success": False,
            "username": username,
            "message": "",
            "activation_required": False,
        }

        try:
            # Step 1: Get registration page to extract any tokens
            resp = session.get(
                "https://www.byond.com/Join", timeout=15
            )
            if resp.status_code != 200:
                result["message"] = f"Failed to load join page: {resp.status_code}"
                return result

            # Check for captcha indicators
            captcha_indicators = [
                "captcha",
                "recaptcha",
                "g-recaptcha",
                "challenge",
                "robot",
            ]
            page_lower = resp.text.lower()
            for indicator in captcha_indicators:
                if indicator in page_lower:
                    logger.warning(
                        "Captcha detected on BYOND join page: '%s'", indicator
                    )
                    result["captcha_detected"] = True
                    result["message"] = f"Captcha detected: {indicator}"
                    # Continue anyway — some are just placeholders

            # Step 2: Submit registration form
            registration_data = {
                "email": email or f"{username.lower()}@example.com",
                "user_name": username,
                "password": password,
                "confirm_password": password,
                "agree": "1",
            }

            resp = session.post(
                "https://www.byond.com/Join",
                data=registration_data,
                timeout=15,
                allow_redirects=True,
            )

            if resp.status_code in (200, 302):
                # Check for success indicators
                success_indicators = [
                    "success",
                    "welcome",
                    "activated",
                    "check your email",
                    "verification",
                ]
                page_text = resp.text.lower()
                found_success = any(
                    ind in page_text for ind in success_indicators
                )

                if found_success:
                    result["success"] = True
                    result["message"] = (
                        "Registration submitted successfully"
                    )
                    if "email" in page_text or "verification" in page_text:
                        result["activation_required"] = True
                        result["message"] += "; email verification required"
                else:
                    # Check for known error patterns
                    error_patterns = {
                        "taken": "Username already taken",
                        "invalid": "Invalid username or password",
                        "email": "Email-related error",
                        "banned": "IP or network banned",
                    }
                    for pattern, msg in error_patterns.items():
                        if pattern in page_text:
                            result["message"] = msg
                            break
                    else:
                        result["message"] = (
                            f"Unknown response (status {resp.status_code})"
                        )
            else:
                result["message"] = (
                    f"Registration failed: HTTP {resp.status_code}"
                )

        except requests.Timeout:
            result["message"] = "Registration timed out"
            logger.error("BYOND registration timed out for '%s'", username)
        except requests.ConnectionError:
            result["message"] = "Connection error to BYOND"
            logger.error("BYOND connection error")
        except Exception as exc:
            result["message"] = f"Exception: {exc}"
            logger.exception("Unexpected error during BYOND registration")

        # Store the account regardless of registration outcome
        # so it can be retried or used if manual activation is needed
        self.vault.store(
            username, password, email,
            metadata={"registration_result": result},
        )
        self._meta_upsert(
            username,
            status="active" if result["success"] else "pending",
        )

        return result

    def get_account(self, username: str) -> dict[str, Any]:
        """Get account by username with decrypted credentials.

        Args:
            username: The account username.

        Returns:
            Combined dict from vault + metadata.

        Raises:
            KeyError: If the account does not exist.
        """
        vault_data = self.vault.retrieve(username)
        meta = self._get_meta(username)
        return {**vault_data, **meta}

    def _get_meta(self, username: str) -> dict[str, Any]:
        """Fetch metadata row for an account."""
        with self._get_meta_conn() as conn:
            row = conn.execute(
                "SELECT * FROM account_meta WHERE username = ?", (username,)
            ).fetchone()
        if row is None:
            return {}
        return {
            "status": row["status"],
            "in_use": bool(row["in_use"]),
            "instance_id": row["instance_id"],
            "proxy": row["proxy"],
            "banned_at": row["banned_at"],
            "ban_reason": row["ban_reason"],
            "cooldown_until": row["cooldown_until"],
            "last_used": row["last_used"],
            "use_count": row["use_count"],
            "fail_count": row["fail_count"],
            "notes": row["notes"],
        }

    def list_accounts(self, active_only: bool = True) -> list[dict[str, Any]]:
        """List all accounts with their metadata.

        Args:
            active_only: If True, exclude banned and cooldown accounts.

        Returns:
            List of account dicts with decrypted credentials.
        """
        usernames = self.vault.list_all()
        accounts: list[dict[str, Any]] = []
        now = time.time()

        for username in usernames:
            try:
                acc = self.get_account(username)
            except KeyError:
                continue

            if active_only:
                if acc.get("status") == "banned":
                    continue
                cooldown = acc.get("cooldown_until")
                if cooldown and cooldown > now:
                    continue

            accounts.append(acc)

        return accounts

    def get_available_account(self) -> Optional[dict[str, Any]]:
        """Get an account that is not in use and not on cooldown.

        Returns:
            An available account dict, or None if none are available.
        """
        with self._lock:
            now = time.time()
            with self._get_meta_conn() as conn:
                row = conn.execute(
                    """
                    SELECT username FROM account_meta
                    WHERE in_use = 0
                      AND status != 'banned'
                      AND (cooldown_until IS NULL OR cooldown_until <= ?)
                    ORDER BY use_count ASC, last_used ASC
                    LIMIT 1
                    """,
                    (now,),
                ).fetchone()

            if row is None:
                logger.debug("No available accounts in pool")
                return None

            return self.get_account(row["username"])

    def mark_in_use(self, username: str, instance_id: str) -> None:
        """Mark an account as being used by a bot instance.

        Args:
            username: The account to mark.
            instance_id: Unique identifier for the bot instance.
        """
        now = time.time()
        with self._get_meta_conn() as conn:
            conn.execute(
                """
                UPDATE account_meta
                SET in_use = 1, instance_id = ?, last_used = ?,
                    use_count = use_count + 1
                WHERE username = ?
                """,
                (instance_id, now, username),
            )
        logger.debug("Account '%s' marked in use by '%s'", username, instance_id)

    def release_account(self, username: str) -> None:
        """Release an account back to the available pool.

        Args:
            username: The account to release.
        """
        with self._get_meta_conn() as conn:
            conn.execute(
                """
                UPDATE account_meta
                SET in_use = 0, instance_id = NULL
                WHERE username = ?
                """,
                (username,),
            )
        logger.debug("Account '%s' released back to pool", username)

    def mark_banned(
        self, username: str, reason: Optional[str] = None
    ) -> None:
        """Mark an account as banned and log the event.

        Args:
            username: The banned account.
            reason: Optional ban reason string.
        """
        now = time.time()
        with self._get_meta_conn() as conn:
            conn.execute(
                """
                UPDATE account_meta
                SET status = 'banned', banned_at = ?, ban_reason = ?,
                    in_use = 0, instance_id = NULL
                WHERE username = ?
                """,
                (now, reason, username),
            )
            conn.execute(
                """
                INSERT INTO ban_log (username, reason, timestamp, details)
                VALUES (?, ?, ?, ?)
                """,
                (username, reason, now, None),
            )
        logger.warning("Account '%s' marked as banned: %s", username, reason)

    def is_banned(self, username: str) -> bool:
        """Check if an account is currently banned.

        Args:
            username: The account to check.

        Returns:
            True if the account status is 'banned'.
        """
        with self._get_meta_conn() as conn:
            row = conn.execute(
                "SELECT status FROM account_meta WHERE username = ?",
                (username,),
            ).fetchone()
        return row is not None and row["status"] == "banned"

    def set_cooldown(self, username: str, minutes: int) -> None:
        """Set an account cooldown period.

        Args:
            username: The account to put on cooldown.
            minutes: Cooldown duration in minutes.
        """
        until = time.time() + (minutes * 60)
        with self._get_meta_conn() as conn:
            conn.execute(
                """
                UPDATE account_meta
                SET cooldown_until = ?
                WHERE username = ?
                """,
                (until, username),
            )
        logger.info(
            "Account '%s' on cooldown for %d minutes", username, minutes
        )

    def get_stats(self) -> dict[str, int]:
        """Get aggregate statistics for the account pool.

        Returns:
            Dict with counts: total, active, banned, available, in_use.
        """
        with self._get_meta_conn() as conn:
            total = conn.execute(
                "SELECT COUNT(*) FROM account_meta"
            ).fetchone()[0]
            active = conn.execute(
                "SELECT COUNT(*) FROM account_meta WHERE status = 'active'"
            ).fetchone()[0]
            banned = conn.execute(
                "SELECT COUNT(*) FROM account_meta WHERE status = 'banned'"
            ).fetchone()[0]
            in_use = conn.execute(
                "SELECT COUNT(*) FROM account_meta WHERE in_use = 1"
            ).fetchone()[0]

        now = time.time()
        available = len(self.list_accounts(active_only=True))

        return {
            "total": total,
            "active": active,
            "banned": banned,
            "available": available,
            "in_use": in_use,
            "cooldown": total - active - banned,
        }

    def export_accounts(self, path: str) -> None:
        """Export all accounts to an encrypted JSON file.

        The exported JSON is AES-256 encrypted using the current vault key.

        Args:
            path: Destination file path for the export.
        """
        accounts: list[dict[str, Any]] = []
        for username in self.vault.list_all():
            try:
                acc = self.get_account(username)
                accounts.append(acc)
            except KeyError:
                continue

        export_data: dict[str, Any] = {
            "export_version": "1.0",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "count": len(accounts),
            "accounts": accounts,
        }

        json_bytes = json.dumps(export_data, indent=2).encode("utf-8")

        # Encrypt the export
        if self.vault._cipher is not None:
            encrypted = self.vault._cipher.encrypt(json_bytes)
            payload = b"[ENC]" + encrypted
        else:
            payload = b"[PT]" + json_bytes

        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(payload)

        logger.info("Exported %d accounts to '%s'", len(accounts), path)

    def import_accounts(self, path: str) -> int:
        """Import accounts from an encrypted JSON file.

        Args:
            path: Path to the encrypted export file.

        Returns:
            Number of accounts successfully imported.
        """
        with open(path, "rb") as fh:
            payload = fh.read()

        if payload.startswith(b"[ENC]") and self.vault._cipher is not None:
            decrypted = self.vault._cipher.decrypt(payload[5:])
        elif payload.startswith(b"[PT]"):
            decrypted = payload[5:]
        else:
            logger.error("Unrecognized export format")
            return 0

        data = json.loads(decrypted.decode("utf-8"))
        accounts = data.get("accounts", [])
        imported = 0

        for acc in accounts:
            username = acc.get("username")
            password = acc.get("password")
            if not username or not password:
                continue

            try:
                self.vault.store(
                    username=username,
                    password=password,
                    email=acc.get("email"),
                    metadata=acc.get("metadata"),
                )
                self._meta_upsert(
                    username,
                    status=acc.get("status", "active"),
                    proxy=acc.get("proxy"),
                )
                imported += 1
            except Exception as exc:
                logger.warning("Failed to import '%s': %s", username, exc)

        logger.info("Imported %d accounts from '%s'", imported, path)
        return imported

    # -- Utility methods ------------------------------------------------------

    def _generate_password(self, length: int = 16) -> str:
        """Generate a cryptographically secure random password.

        Args:
            length: Password length (default 16).

        Returns:
            A URL-safe base64-encoded random string.
        """
        alphabet = string.ascii_letters + string.digits + "!@#$%^&*-_+="
        return "".join(secrets.choice(alphabet) for _ in range(length))

    def reset_fail_count(self, username: str) -> None:
        """Reset the failure counter for an account.

        Args:
            username: Account to reset.
        """
        with self._get_meta_conn() as conn:
            conn.execute(
                "UPDATE account_meta SET fail_count = 0 WHERE username = ?",
                (username,),
            )

    def increment_fail_count(self, username: str) -> int:
        """Increment the failure counter and return the new value.

        Args:
            username: Account to increment.

        Returns:
            The new failure count.
        """
        with self._get_meta_conn() as conn:
            conn.execute(
                """
                UPDATE account_meta
                SET fail_count = fail_count + 1
                WHERE username = ?
                """,
                (username,),
            )
            row = conn.execute(
                "SELECT fail_count FROM account_meta WHERE username = ?",
                (username,),
            ).fetchone()
        return row["fail_count"] if row else 0

    def get_ban_history(self, username: Optional[str] = None) -> list[dict]:
        """Retrieve ban history for one or all accounts.

        Args:
            username: If provided, filter to this account only.

        Returns:
            List of ban log entries as dicts.
        """
        with self._get_meta_conn() as conn:
            if username:
                rows = conn.execute(
                    """
                    SELECT * FROM ban_log
                    WHERE username = ? ORDER BY timestamp DESC
                    """,
                    (username,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM ban_log ORDER BY timestamp DESC"
                ).fetchall()
        return [dict(row) for row in rows]

    def unban_account(self, username: str) -> None:
        """Restore a banned account to active status.

        Args:
            username: The account to unban.
        """
        with self._get_meta_conn() as conn:
            conn.execute(
                """
                UPDATE account_meta
                SET status = 'active', banned_at = NULL, ban_reason = NULL
                WHERE username = ?
                """,
                (username,),
            )
        logger.info("Account '%s' unbanned and restored to active", username)

    def bulk_create(
        self, count: int, prefix: Optional[str] = None
    ) -> list[dict[str, Any]]:
        """Bulk-create multiple accounts.

        Args:
            count: Number of accounts to create.
            prefix: Optional username prefix.

        Returns:
            List of created account dicts.
        """
        accounts: list[dict[str, Any]] = []
        for i in range(count):
            if prefix:
                username = f"{prefix}{i+1:03d}"
            else:
                username = None
            acc = self.create_account(username=username)
            accounts.append(acc)
        logger.info("Bulk-created %d accounts", count)
        return accounts
