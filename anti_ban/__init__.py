"""
Anti-Ban package for DU AI Bot.

Provides comprehensive ban evasion and detection avoidance including
behavioral randomization, timing jitter, human-like input patterns,
HWID spoofing, and session cleanup.

Example::

    from anti_ban import AntiBanManager, HWIDSpoofer, SessionCleaner

    # Behavioral evasion
    anti_ban = AntiBanManager()
    delay = anti_ban.randomize_timing(1.0)
    path = anti_ban.generate_human_mouse_path((0, 0), (500, 300))

    # Hardware ID spoofing
    spoofer = HWIDSpoofer()
    spoofer.spoof_registry_ids()
    spoofer.spoof_mac_address()

    # Session cleanup
    cleaner = SessionCleaner()
    cleaner.full_cleanup()
"""

from anti_ban.manager import AntiBanManager, BehaviorRandomizer
from anti_ban.hwid_spoofer import HWIDSpoofer, SessionCleaner

__all__ = [
    "AntiBanManager",
    "BehaviorRandomizer",
    "HWIDSpoofer",
    "SessionCleaner",
]
