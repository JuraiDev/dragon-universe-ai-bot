"""
Server Intelligence module for Dragon Universe AI Automation System.

Queries BYOND game servers via the world.Topic() protocol to discover
servers, track player counts, and monitor server popularity.  Includes
continuous monitoring, persistent storage, event detection, and
reconnaissance tooling.
"""

from server_intel.topic_query import (
    ServerInfo,
    TopicQuerier,
    TopicCommandBuilder,
    quick_status,
    quick_player_list,
    quick_snapshot,
)
from server_intel.server_monitor import (
    EventType,
    ServerEvent,
    StatusSnapshot,
    ServerMonitor,
    ServerEventDetector,
)
from server_intel.server_persistence import (
    ServerPersistence,
)

__all__ = [
    # Topic querying
    "ServerInfo",
    "TopicQuerier",
    "TopicCommandBuilder",
    "quick_status",
    "quick_player_list",
    "quick_snapshot",
    # Monitoring
    "EventType",
    "ServerEvent",
    "StatusSnapshot",
    "ServerMonitor",
    "ServerEventDetector",
    # Persistence
    "ServerPersistence",
]
