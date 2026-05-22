"""
Account Manager package for DU AI Bot.

Provides encrypted credential storage, account lifecycle management,
BYOND registration automation, and Dragon Ball themed name generation.

Example::

    from account_manager import AccountManager

    manager = AccountManager("data/accounts.vault")
    acc = manager.create_account()
    print(acc["username"], acc["password"])
"""

from account_manager.manager import AccountManager, AccountVault
from account_manager.name_generator import NameGenerator

__all__ = [
    "AccountManager",
    "AccountVault",
    "NameGenerator",
]
