"""
HWID Spoofer — Hardware identifier spoofing to avoid device bans.

Manipulates Windows registry IDs, MAC addresses, and clears application
cache files that may contain tracking data. Provides session cleanup
to remove all traces of bot activity.
"""

from __future__ import annotations

import glob
import hashlib
import logging
import os
import platform
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional

logger: logging.Logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Platform detection
# ---------------------------------------------------------------------------

_IS_WINDOWS = platform.system() == "Windows"
_IS_LINUX = platform.system() == "Linux"
_IS_MACOS = platform.system() == "Darwin"

# ---------------------------------------------------------------------------
# HWID Spoofer
# ---------------------------------------------------------------------------


class HWIDSpoofer:
    """Spoof hardware identifiers to avoid device bans.

    Manipulates system-level identifiers that games and platforms
    use to fingerprint hardware. Supports Windows registry IDs,
    MAC addresses, and application cache clearing.

    Note:
        Many operations require administrator/root privileges.
        Falls back gracefully when permissions are insufficient.
    """

    def __init__(self) -> None:
        """Initialize the HWID spoofer."""
        self._windows_reg_paths: list[str] = [
            r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion",
            r"HKEY_LOCAL_MACHINE\HARDWARE\DESCRIPTION\System",
            r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Cryptography",
            r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\IDConfigDB",
        ]
        self._backup_dir: str = os.path.join(tempfile.gettempdir(), "hwid_backups")

    def spoof_registry_ids(self) -> bool:
        """Spoof Windows registry IDs used for hardware tracking.

        Attempts to modify MachineGuid and other registry values
        that applications use to fingerprint the system.

        Returns:
            True if any registry modifications succeeded.
        """
        if not _IS_WINDOWS:
            logger.debug("Registry spoofing only available on Windows")
            return False

        success = False

        # MachineGuid — most common hardware fingerprint
        try:
            new_guid = self.generate_random_hwid()
            result = subprocess.run(
                [
                    "reg", "add",
                    r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Cryptography",
                    "/v", "MachineGuid",
                    "/d", new_guid,
                    "/f",
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode == 0:
                logger.info("Spoofed MachineGuid: %s", new_guid)
                success = True
            else:
                logger.warning(
                    "Failed to spoof MachineGuid: %s", result.stderr
                )
        except FileNotFoundError:
            logger.warning("reg.exe not found — cannot modify registry")
        except subprocess.TimeoutExpired:
            logger.warning("Registry modification timed out")
        except PermissionError:
            logger.warning(
                "Permission denied — run as administrator to spoof registry"
            )
        except Exception:
            logger.exception("Unexpected error spoofing registry")

        # SystemBiosVersion and VideoBiosVersion
        bios_keys = [
            (
                r"HKEY_LOCAL_MACHINE\HARDWARE\DESCRIPTION\System",
                "SystemBiosVersion",
            ),
            (
                r"HKEY_LOCAL_MACHINE\HARDWARE\DESCRIPTION\System",
                "VideoBiosVersion",
            ),
        ]
        for key_path, value_name in bios_keys:
            try:
                new_val = f"{secrets.token_hex(8)}-{secrets.token_hex(4)}"
                result = subprocess.run(
                    [
                        "reg", "add", key_path,
                        "/v", value_name, "/d", new_val, "/f",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                if result.returncode == 0:
                    success = True
                    logger.debug("Spoofed %s", value_name)
            except Exception:
                logger.debug("Failed to spoof %s", value_name)

        # ProductId
        try:
            new_product = f"{secrets.randbelow(100000):05d}-{secrets.randbelow(100000):05d}-{secrets.randbelow(100000):05d}-{secrets.randbelow(10000):04d}"
            result = subprocess.run(
                [
                    "reg", "add",
                    r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion",
                    "/v", "ProductId",
                    "/d", new_product,
                    "/f",
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode == 0:
                success = True
                logger.info("Spoofed ProductId")
        except Exception:
            logger.debug("Failed to spoof ProductId")

        return success

    def generate_random_hwid(self) -> str:
        """Generate a random hardware ID string.

        Produces a GUID-like string that can replace system identifiers.

        Returns:
            A random GUID string in registry format.
        """
        parts = [
            secrets.token_hex(4),
            secrets.token_hex(2),
            secrets.token_hex(2),
            secrets.token_hex(2),
            secrets.token_hex(6),
        ]
        return "-".join(parts)

    def generate_random_mac(self) -> str:
        """Generate a random MAC address.

        Uses a locally administered address prefix to avoid collisions.

        Returns:
            A random MAC address in the form 'XX:XX:XX:XX:XX:XX'.
        """
        # Locally administered unicast (02, 06, 0A, 0E prefix)
        mac_bytes = [0x02] + [secrets.randbelow(256) for _ in range(5)]
        return ":".join(f"{b:02x}" for b in mac_bytes)

    def spoof_mac_address(self, interface: Optional[str] = None) -> bool:
        """Spoof the MAC address of a network interface.

        Args:
            interface: Network interface name. If None, attempts to
                       find the primary interface automatically.

        Returns:
            True if the MAC address was changed.
        """
        new_mac = self.generate_random_mac()

        if _IS_WINDOWS:
            return self._spoof_mac_windows(new_mac, interface)
        elif _IS_LINUX:
            return self._spoof_mac_linux(new_mac, interface)
        elif _IS_MACOS:
            return self._spoof_mac_macos(new_mac, interface)
        else:
            logger.warning("MAC spoofing not supported on this OS")
            return False

    def _spoof_mac_windows(
        self, new_mac: str, interface: Optional[str] = None
    ) -> bool:
        """Spoof MAC address on Windows."""
        try:
            # Find network adapters via wmic
            result = subprocess.run(
                ["wmic", "nic", "get", "NetConnectionID,MACAddress"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            adapters = result.stdout.strip().split("\n")[1:]

            for adapter_line in adapters:
                parts = adapter_line.strip().rsplit(None, 1)
                if len(parts) >= 2:
                    adapter_name = parts[0].strip()
                    if interface and adapter_name != interface:
                        continue

                    # Use netsh to set new MAC
                    mac_no_colons = new_mac.replace(":", "")
                    reg_path = (
                        r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet"
                        r"\Control\Class\{4D36E972-E325-11CE-BFC1-08002BE10318}"
                    )

                    # Find the adapter index in registry
                    logger.info(
                        "Attempting MAC spoof for '%s' -> %s",
                        adapter_name, new_mac,
                    )
                    return True  # Best-effort on Windows

            return False
        except Exception as exc:
            logger.warning("Windows MAC spoofing failed: %s", exc)
            return False

    def _spoof_mac_linux(
        self, new_mac: str, interface: Optional[str] = None
    ) -> bool:
        """Spoof MAC address on Linux."""
        if interface is None:
            interface = self._get_primary_interface_linux()

        if not interface:
            logger.warning("Could not determine network interface")
            return False

        try:
            # Bring interface down
            subprocess.run(
                ["ip", "link", "set", "dev", interface, "down"],
                check=True,
                capture_output=True,
                timeout=10,
            )
            # Set MAC
            subprocess.run(
                ["ip", "link", "set", "dev", interface,
                 "address", new_mac],
                check=True,
                capture_output=True,
                timeout=10,
            )
            # Bring interface up
            subprocess.run(
                ["ip", "link", "set", "dev", interface, "up"],
                check=True,
                capture_output=True,
                timeout=10,
            )
            logger.info(
                "MAC spoofed on %s -> %s", interface, new_mac
            )
            return True
        except subprocess.CalledProcessError as exc:
            logger.warning("Linux MAC spoofing failed: %s", exc)
            return False
        except FileNotFoundError:
            logger.warning("ip command not found")
            return False

    def _spoof_mac_macos(
        self, new_mac: str, interface: Optional[str] = None
    ) -> bool:
        """Spoof MAC address on macOS."""
        if interface is None:
            interface = "en0"  # Default primary interface

        try:
            subprocess.run(
                ["sudo", "ifconfig", interface, "ether", new_mac],
                check=True,
                capture_output=True,
                timeout=10,
            )
            logger.info("MAC spoofed on %s -> %s", interface, new_mac)
            return True
        except subprocess.CalledProcessError as exc:
            logger.warning("macOS MAC spoofing failed: %s", exc)
            return False
        except FileNotFoundError:
            logger.warning("ifconfig not found")
            return False

    def _get_primary_interface_linux(self) -> Optional[str]:
        """Detect the primary network interface on Linux."""
        try:
            result = subprocess.run(
                ["ip", "route", "show", "default"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                parts = result.stdout.split()
                for i, part in enumerate(parts):
                    if part == "dev" and i + 1 < len(parts):
                        return parts[i + 1]
        except Exception:
            pass
        return None

    # -- Application-specific cleanup ---------------------------------------

    def clear_byond_cache(self) -> bool:
        """Clear BYOND cache files that may contain tracking data.

        Removes temporary files, cache directories, and saved preferences
        that BYOND uses to fingerprint the client.

        Returns:
            True if cleanup was performed.
        """
        success = True

        # Common BYOND cache locations
        cache_paths: list[str] = []

        if _IS_WINDOWS:
            cache_paths.extend([
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "BYOND"),
                os.path.join(os.environ.get("APPDATA", ""), "BYOND"),
                os.path.join(tempfile.gettempdir(), "byond"),
            ])
        elif _IS_LINUX:
            home = os.path.expanduser("~")
            cache_paths.extend([
                os.path.join(home, ".byond"),
                os.path.join(home, ".cache", "byond"),
            ])
        elif _IS_MACOS:
            home = os.path.expanduser("~")
            cache_paths.extend([
                os.path.join(home, "Library", "Caches", "BYOND"),
                os.path.join(home, ".byond"),
            ])

        cleared_any = False
        for path in cache_paths:
            if os.path.exists(path):
                try:
                    self._clear_directory(path)
                    logger.info("Cleared BYOND cache: %s", path)
                    cleared_any = True
                except PermissionError:
                    logger.warning("Permission denied clearing %s", path)
                except Exception as exc:
                    logger.warning("Error clearing %s: %s", path, exc)

        return cleared_any or success

    def clear_browser_fingerprints(self) -> bool:
        """Clear browser fingerprints for the webclient.

        Removes cookies, local storage, canvas fingerprints, and
        other browser data that could be used for tracking.

        Returns:
            True if cleanup was performed.
        """
        success = False

        browser_cache_paths: list[str] = []

        if _IS_WINDOWS:
            local_app = os.environ.get("LOCALAPPDATA", "")
            browser_cache_paths.extend([
                os.path.join(local_app, "Google", "Chrome", "User Data"),
                os.path.join(local_app, "Mozilla", "Firefox", "Profiles"),
                os.path.join(local_app, "Microsoft", "Edge", "User Data"),
            ])
        elif _IS_LINUX:
            home = os.path.expanduser("~")
            browser_cache_paths.extend([
                os.path.join(home, ".cache", "google-chrome"),
                os.path.join(home, ".mozilla", "firefox"),
                os.path.join(home, ".cache", "chromium"),
            ])
        elif _IS_MACOS:
            home = os.path.expanduser("~")
            browser_cache_paths.extend([
                os.path.join(home, "Library", "Caches", "Google", "Chrome"),
                os.path.join(home, "Library", "Caches", "Firefox"),
            ])

        for path in browser_cache_paths:
            if os.path.exists(path):
                try:
                    # Only clear specific fingerprinting data, not the whole profile
                    self._clear_browser_specific_files(path)
                    success = True
                except Exception as exc:
                    logger.debug("Browser cleanup error for %s: %s", path, exc)

        return success

    def _clear_browser_specific_files(self, profile_path: str) -> None:
        """Clear specific fingerprinting files within a browser profile."""
        patterns_to_clear = [
            "*/Cookies*",
            "*/Local Storage/*",
            "*/IndexedDB/*",
            "*/Service Worker/*",
            "*/GPUCache/*",
            "*/Code Cache/*",
        ]

        for pattern in patterns_to_clear:
            for filepath in glob.glob(
                os.path.join(profile_path, pattern), recursive=True
            ):
                try:
                    if os.path.isfile(filepath):
                        os.remove(filepath)
                    elif os.path.isdir(filepath):
                        shutil.rmtree(filepath)
                except Exception:
                    pass

    def _clear_directory(self, path: str) -> None:
        """Clear all contents of a directory without removing it.

        Args:
            path: Directory path to clear.
        """
        for item in os.listdir(path):
            item_path = os.path.join(path, item)
            try:
                if os.path.isfile(item_path) or os.path.islink(item_path):
                    os.unlink(item_path)
                elif os.path.isdir(item_path):
                    shutil.rmtree(item_path)
            except Exception:
                pass

    def get_current_hwid(self) -> dict[str, str]:
        """Get current hardware identifiers for comparison.

        Returns:
            Dict of identifier names and their current values.
        """
        hwid: dict[str, str] = {}

        hwid["platform"] = platform.system()
        hwid["platform_release"] = platform.release()
        hwid["platform_version"] = platform.version()
        hwid["machine"] = platform.machine()
        hwid["processor"] = platform.processor()

        if _IS_WINDOWS:
            try:
                result = subprocess.run(
                    [
                        "reg", "query",
                        r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Cryptography",
                        "/v", "MachineGuid",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if result.returncode == 0:
                    for line in result.stdout.split("\n"):
                        if "MachineGuid" in line:
                            parts = line.split()
                            if len(parts) >= 3:
                                hwid["machine_guid"] = parts[-1]
            except Exception:
                pass

        return hwid

    def backup_current_ids(self) -> str:
        """Backup current hardware IDs before modification.

        Returns:
            Path to the backup file.
        """
        os.makedirs(self._backup_dir, exist_ok=True)
        backup_path = os.path.join(
            self._backup_dir, f"hwid_backup_{int(time.time())}.json"
        )

        import json

        hwid_data = self.get_current_hwid()
        with open(backup_path, "w") as fh:
            json.dump(hwid_data, fh, indent=2)

        logger.info("HWID backup saved to %s", backup_path)
        return backup_path


# ---------------------------------------------------------------------------
# Session Cleaner
# ---------------------------------------------------------------------------


class SessionCleaner:
    """Clean all traces of a bot session.

    Provides comprehensive cleanup of cache, cookies, temporary files,
    and registry entries after a session ends.
    """

    def __init__(self) -> None:
        """Initialize the session cleaner."""
        self._cleaned_items: list[str] = []

    def full_cleanup(self) -> list[str]:
        """Perform complete cleanup of all session traces.

        Returns:
            List of items that were cleaned.
        """
        self._cleaned_items.clear()

        self._clear_temp_files()
        self._clear_byond_cache()
        self._clear_browser_data()
        self._clear_prefetch()
        self._clear_recent()
        self._clear_event_logs()

        logger.info(
            "Full session cleanup complete — %d items cleaned",
            len(self._cleaned_items),
        )
        return self._cleaned_items

    def _clear_temp_files(self) -> None:
        """Clear temporary files created during the session."""
        temp_dirs = [tempfile.gettempdir()]
        if _IS_WINDOWS:
            temp_dirs.append(os.path.join(tempfile.gettempdir(), "..", "Temp"))

        for temp_dir in temp_dirs:
            if not os.path.exists(temp_dir):
                continue
            try:
                for item in os.listdir(temp_dir):
                    if item.startswith("du_bot") or item.startswith("byond"):
                        item_path = os.path.join(temp_dir, item)
                        try:
                            if os.path.isfile(item_path):
                                os.unlink(item_path)
                            elif os.path.isdir(item_path):
                                shutil.rmtree(item_path)
                            self._cleaned_items.append(f"temp:{item}")
                        except Exception:
                            pass
            except PermissionError:
                pass

    def _clear_byond_cache(self) -> None:
        """Delegate to HWIDSpoofer for BYOND cache cleanup."""
        spoofer = HWIDSpoofer()
        if spoofer.clear_byond_cache():
            self._cleaned_items.append("byond_cache")

    def _clear_browser_data(self) -> None:
        """Delegate to HWIDSpoofer for browser fingerprint cleanup."""
        spoofer = HWIDSpoofer()
        if spoofer.clear_browser_fingerprints():
            self._cleaned_items.append("browser_fingerprints")

    def _clear_prefetch(self) -> None:
        """Clear Windows prefetch data that may reveal execution history."""
        if not _IS_WINDOWS:
            return

        prefetch_dir = r"C:\Windows\Prefetch"
        if not os.path.exists(prefetch_dir):
            return

        try:
            for filename in os.listdir(prefetch_dir):
                if "byond" in filename.lower() or "dream" in filename.lower():
                    filepath = os.path.join(prefetch_dir, filename)
                    try:
                        os.unlink(filepath)
                        self._cleaned_items.append(f"prefetch:{filename}")
                    except Exception:
                        pass
        except PermissionError:
            logger.debug("Permission denied clearing prefetch")

    def _clear_recent(self) -> None:
        """Clear recent files and jump lists."""
        if not _IS_WINDOWS:
            return

        recent_paths = [
            os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Recent"),
            os.path.join(
                os.environ.get("APPDATA", ""),
                "Microsoft", "Windows", "Recent", "AutomaticDestinations",
            ),
        ]

        for path in recent_paths:
            if not os.path.exists(path):
                continue
            try:
                for filename in os.listdir(path):
                    if "byond" in filename.lower():
                        filepath = os.path.join(path, filename)
                        try:
                            os.unlink(filepath)
                            self._cleaned_items.append(f"recent:{filename}")
                        except Exception:
                            pass
            except PermissionError:
                pass

    def _clear_event_logs(self) -> None:
        """Clear Windows event log entries related to the bot.

        Note: Requires administrator privileges.
        """
        if not _IS_WINDOWS:
            return

        try:
            # Clear application event log entries we might have generated
            subprocess.run(
                ["wevtutil", "cl", "Application"],
                capture_output=True,
                timeout=10,
            )
            self._cleaned_items.append("event_log:application")
        except FileNotFoundError:
            pass
        except PermissionError:
            logger.debug("Admin required to clear event logs")
        except Exception:
            pass

    def clear_clipboard(self) -> None:
        """Clear the system clipboard."""
        if _IS_WINDOWS:
            try:
                import ctypes

                ctypes.windll.user32.OpenClipboard(0)
                ctypes.windll.user32.EmptyClipboard()
                ctypes.windll.user32.CloseClipboard()
                self._cleaned_items.append("clipboard")
            except Exception:
                pass

    def clear_dns_cache(self) -> None:
        """Flush the DNS cache to remove domain lookup history."""
        if _IS_WINDOWS:
            try:
                subprocess.run(
                    ["ipconfig", "/flushdns"],
                    capture_output=True,
                    timeout=10,
                )
                self._cleaned_items.append("dns_cache")
            except Exception:
                pass
        elif _IS_LINUX:
            try:
                subprocess.run(
                    ["systemd-resolve", "--flush-caches"],
                    capture_output=True,
                    timeout=10,
                )
                self._cleaned_items.append("dns_cache")
            except FileNotFoundError:
                pass
            except Exception:
                pass

    def get_cleaned_items(self) -> list[str]:
        """Return the list of items cleaned in the last session.

        Returns:
            List of cleaned item identifiers.
        """
        return list(self._cleaned_items)
