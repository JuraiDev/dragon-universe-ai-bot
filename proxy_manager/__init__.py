"""
Proxy Manager package for DU AI Bot.

Manages SOCKS5/HTTP proxies for multi-account operation with health
checking, latency measurement, account binding, and automatic rotation.

Example::

    from proxy_manager import ProxyManager, ProxyRotator

    pm = ProxyManager("data/proxies.db")
    pm.add_proxy("127.0.0.1", 1080, "user", "pass")
    proxy = pm.get_proxy("my_account")
    rotator = ProxyRotator(pm, strategy="least_used")
"""

from proxy_manager.manager import ProxyEntry, ProxyManager, ProxyRotator

__all__ = [
    "ProxyEntry",
    "ProxyManager",
    "ProxyRotator",
]
