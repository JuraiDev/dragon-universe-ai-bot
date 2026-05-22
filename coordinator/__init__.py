"""
Coordinator module for the DU Bot Swarm.

Manages multiple bot instances as a coordinated swarm with shared
intelligence, strategy distribution, and centralized command.

Modules:
    orchestrator: SwarmOrchestrator, BotInstance, StrategyDistributor,
                  SharedIntelligence

Example:
    >>> from coordinator import SwarmOrchestrator
    >>> orch = SwarmOrchestrator()
    >>> orch.start()
    >>> iid = orch.spawn_instance(strategy="scout")
    >>> orch.broadcast_command("pause")
    >>> stats = orch.get_swarm_stats()
    >>> orch.stop()
"""

from coordinator.orchestrator import (
    BotInstance,
    SharedIntelligence,
    StrategyDistributor,
    SwarmOrchestrator,
)

__all__ = [
    "SwarmOrchestrator",
    "BotInstance",
    "StrategyDistributor",
    "SharedIntelligence",
]
