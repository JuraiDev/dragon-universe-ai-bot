"""
Swarm Orchestrator for the DU Bot System.

Coordinates multiple bot instances as a unified swarm, providing:
- Instance lifecycle management (spawn, kill, pause, resume)
- Strategy distribution across the swarm
- Shared intelligence between all instances
- Centralized command and control
- State persistence and recovery

The orchestrator maintains a collection of BotInstance objects, each
representing an independent bot connected to a DU server. It uses
StrategyDistributor to assign strategies and SharedIntelligence to
aggregate and disseminate information.

Usage:
    >>> from coordinator.orchestrator import SwarmOrchestrator
    >>> orch = SwarmOrchestrator()
    >>> orch.start()
    >>> iid = orch.spawn_instance(strategy="scout")
    >>> orch.broadcast_command("cheat_on", {"mode": "speed"})
    >>> stats = orch.get_swarm_stats()
    >>> orch.save_state("swarm_state.json")
    >>> orch.stop()
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger("du_bot.coordinator.orchestrator")

# ---------------------------------------------------------------------------
# BotInstance
# ---------------------------------------------------------------------------


class BotInstance:
    """A single bot instance running in the swarm.

    Represents one bot connection to a DU server with its own
    account, character, strategy, and runtime state.

    Attributes:
        instance_id: Unique identifier for this instance.
        account: Account dictionary (username, password, etc.).
        character: Character dictionary (name, race, build, etc.).
        strategy: Current strategy name.
        status: Runtime status (idle, running, paused, banned, error).
        stats: Runtime statistics dictionary.
        created_at: Unix timestamp when instance was created.
        config: Instance-specific configuration.
    """

    VALID_STATUSES = {"idle", "running", "paused", "banned", "error", "stopped"}

    def __init__(
        self,
        instance_id: str,
        account: Dict[str, Any],
        character: Dict[str, Any],
        strategy: str,
        config: Dict[str, Any],
    ) -> None:
        self.instance_id = instance_id
        self.account = account
        self.character = character
        self.strategy = strategy
        self.status = "idle"
        self.stats: Dict[str, Any] = {
            "commands_sent": 0,
            "messages_received": 0,
            "training_cycles": 0,
            "battles_won": 0,
            "battles_lost": 0,
            "items_collected": 0,
            "bp_gained": 0,
            "deaths": 0,
            "play_time_seconds": 0,
            "last_active": time.time(),
        }
        self.config = config
        self.created_at = time.time()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._error_count = 0
        self._max_errors = config.get("max_errors", 10)
        self._strategy_history: List[Dict[str, Any]] = []

    def start(self) -> None:
        """Start the bot instance.

        Transitions from idle/running to running state and begins
        the main execution loop.
        """
        if self.status == "banned":
            logger.warning("Instance %s is banned, cannot start", self.instance_id)
            return
        if self.status == "running":
            logger.debug("Instance %s already running", self.instance_id)
            return

        self.status = "running"
        self._stop_event.clear()
        self._pause_event.clear()
        self._error_count = 0
        logger.info("Instance %s started with strategy '%s'", self.instance_id, self.strategy)

    def stop(self) -> None:
        """Stop the bot instance.

        Signals the execution loop to terminate and transitions
        to stopped state.
        """
        self._stop_event.set()
        self.status = "stopped"
        self.stats["last_active"] = time.time()
        logger.info("Instance %s stopped", self.instance_id)

    def pause(self) -> None:
        """Pause the bot instance.

        The instance remains connected but stops executing its
        strategy until resume() is called.
        """
        self._pause_event.set()
        if self.status == "running":
            self.status = "paused"
        logger.info("Instance %s paused", self.instance_id)

    def resume(self) -> None:
        """Resume a paused bot instance.

        Transitions from paused back to running state.
        """
        self._pause_event.clear()
        if self.status == "paused":
            self.status = "running"
        logger.info("Instance %s resumed", self.instance_id)

    def set_strategy(self, strategy: str) -> None:
        """Change the instance's strategy.

        Args:
            strategy: New strategy name.
        """
        old_strategy = self.strategy
        self.strategy = strategy
        self._strategy_history.append({
            "from": old_strategy,
            "to": strategy,
            "timestamp": time.time(),
        })
        logger.info(
            "Instance %s strategy changed: %s -> %s",
            self.instance_id,
            old_strategy,
            strategy,
        )

    def get_status(self) -> Dict[str, Any]:
        """Get comprehensive status of this instance.

        Returns:
            Dictionary with all instance state information.
        """
        return {
            "instance_id": self.instance_id,
            "account": self.account.get("username", "unknown"),
            "character": self.character.get("name", "unknown"),
            "strategy": self.strategy,
            "status": self.status,
            "stats": self.stats.copy(),
            "created_at": self.created_at,
            "uptime_seconds": time.time() - self.created_at,
            "error_count": self._error_count,
            "max_errors": self._max_errors,
            "strategy_history": self._strategy_history.copy(),
        }

    def record_error(self, error: str) -> None:
        """Record an error occurrence.

        If errors exceed the threshold, the instance transitions
        to error state.

        Args:
            error: Error description.
        """
        self._error_count += 1
        logger.warning(
            "Instance %s error %d/%d: %s",
            self.instance_id,
            self._error_count,
            self._max_errors,
            error,
        )
        if self._error_count >= self._max_errors:
            self.status = "error"
            logger.error(
                "Instance %s reached max errors, status=error",
                self.instance_id,
            )

    def increment_stat(self, key: str, amount: int = 1) -> None:
        """Increment a statistic counter.

        Args:
            key: Statistic key name.
            amount: Amount to increment by (default 1).
        """
        if key in self.stats:
            self.stats[key] += amount
        else:
            self.stats[key] = amount
        self.stats["last_active"] = time.time()

    def is_active(self) -> bool:
        """Check if the instance is actively running.

        Returns:
            True if status is 'running'.
        """
        return self.status == "running"

    def is_paused(self) -> bool:
        """Check if the instance is paused.

        Returns:
            True if status is 'paused'.
        """
        return self.status == "paused"

    def to_dict(self) -> Dict[str, Any]:
        """Serialize instance to dictionary for persistence.

        Returns:
            Dictionary representation of the instance.
        """
        return {
            "instance_id": self.instance_id,
            "account": self.account,
            "character": self.character,
            "strategy": self.strategy,
            "status": self.status,
            "stats": self.stats,
            "config": self.config,
            "created_at": self.created_at,
            "error_count": self._error_count,
            "strategy_history": self._strategy_history,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BotInstance":
        """Restore instance from dictionary.

        Args:
            data: Dictionary from to_dict().

        Returns:
            Reconstructed BotInstance.
        """
        instance = cls(
            instance_id=data["instance_id"],
            account=data.get("account", {}),
            character=data.get("character", {}),
            strategy=data.get("strategy", "mixed"),
            config=data.get("config", {}),
        )
        instance.status = data.get("status", "idle")
        instance.stats = data.get("stats", instance.stats)
        instance.created_at = data.get("created_at", time.time())
        instance._error_count = data.get("error_count", 0)
        instance._strategy_history = data.get("strategy_history", [])
        return instance


# ---------------------------------------------------------------------------
# StrategyDistributor
# ---------------------------------------------------------------------------


class StrategyDistributor:
    """Distribute strategies across the swarm.

    Manages strategy assignment, determines optimal strategies based
    on server conditions, and ensures the swarm has a balanced
    distribution of capabilities.

    Attributes:
        STRATEGIES: Dictionary of available strategy names to descriptions.
    """

    STRATEGIES: Dict[str, str] = {
        "afk_train": "AFK training with evasion",
        "power_level": "Active power leveling with AI",
        "pvp": "PvP hunting and combat",
        "scout": "Server scouting and intel gathering",
        "exploit": "Active exploitation of server vulnerabilities",
        "leech": "Leech BP from stronger players",
        "social": "Social manipulation and alliance building",
        "mixed": "Adaptive strategy based on conditions",
    }

    # Optimal distribution ratios for a balanced swarm
    BALANCE_RATIOS: Dict[str, float] = {
        "scout": 0.15,
        "afk_train": 0.25,
        "power_level": 0.20,
        "pvp": 0.15,
        "exploit": 0.10,
        "leech": 0.05,
        "social": 0.05,
        "mixed": 0.05,
    }

    def assign_strategy(self, instance: BotInstance, strategy: str) -> None:
        """Assign a strategy to a bot instance.

        Args:
            instance: Target BotInstance.
            strategy: Strategy name from STRATEGIES.

        Raises:
            ValueError: If strategy is not recognized.
        """
        if strategy not in self.STRATEGIES and strategy != "auto":
            raise ValueError(
                f"Unknown strategy '{strategy}'. "
                f"Available: {list(self.STRATEGIES.keys())}"
            )

        if strategy == "auto":
            strategy = self.get_optimal_strategy({})

        instance.set_strategy(strategy)
        logger.info(
            "Assigned strategy '%s' to instance %s",
            strategy,
            instance.instance_id,
        )

    def get_optimal_strategy(self, server_state: Dict[str, Any]) -> str:
        """Determine the best strategy based on server conditions.

        Analyzes server state to recommend the most effective strategy.

        Args:
            server_state: Dictionary with server conditions (player_count,
                admin_online, event_active, etc.).

        Returns:
            Strategy name string.
        """
        player_count = server_state.get("player_count", 0)
        admin_online = server_state.get("admin_online", False)
        event_active = server_state.get("event_active", False)
        pvp_danger = server_state.get("pvp_danger", 0.0)

        # If admins are online, use safer strategies
        if admin_online:
            if pvp_danger > 0.7:
                return "afk_train"  # Hide and train quietly
            return "scout"  # Gather intel without drawing attention

        # If PvP danger is high
        if pvp_danger > 0.8:
            return "leech"  # Leech from stronger players

        # If event is active
        if event_active:
            return "power_level"  # Power level during events

        # If few players online, safe to train
        if player_count < 10:
            return "power_level"

        # If many players, PvP or social
        if player_count > 30:
            return "pvp" if pvp_danger < 0.5 else "social"

        # Default balanced approach
        return "mixed"

    def balance_strategies(self, instances: List[BotInstance]) -> None:
        """Ensure swarm has good strategy distribution.

        Reassigns strategies to achieve the target balance ratios.

        Args:
            instances: List of BotInstance objects to balance.
        """
        if not instances:
            return

        total = len(instances)
        current_counts: Dict[str, int] = {}
        for inst in instances:
            s = inst.strategy
            current_counts[s] = current_counts.get(s, 0) + 1

        # Calculate target counts
        target_counts: Dict[str, int] = {}
        for strategy, ratio in self.BALANCE_RATIOS.items():
            target_counts[strategy] = max(1, int(total * ratio))

        # Reassign excess instances
        for strategy, current in current_counts.items():
            target = target_counts.get(strategy, 1)
            if current > target:
                excess = current - target
                for inst in instances:
                    if excess <= 0:
                        break
                    if inst.strategy == strategy and inst.status == "idle":
                        # Find an underrepresented strategy
                        for new_strategy, new_target in target_counts.items():
                            new_current = current_counts.get(new_strategy, 0)
                            if new_current < new_target:
                                inst.set_strategy(new_strategy)
                                current_counts[strategy] -= 1
                                current_counts[new_strategy] = current_counts.get(new_strategy, 0) + 1
                                excess -= 1
                                break

        logger.info(
            "Strategy balance: %s",
            {s: sum(1 for i in instances if i.strategy == s) for s in self.STRATEGIES},
        )

    def get_strategy_description(self, strategy: str) -> str:
        """Get human-readable description of a strategy.

        Args:
            strategy: Strategy name.

        Returns:
            Description string, or empty if unknown.
        """
        return self.STRATEGIES.get(strategy, "")

    def list_strategies(self) -> Dict[str, str]:
        """Get all available strategies with descriptions.

        Returns:
            Dictionary of strategy names to descriptions.
        """
        return self.STRATEGIES.copy()


# ---------------------------------------------------------------------------
# SharedIntelligence
# ---------------------------------------------------------------------------


class SharedIntelligence:
    """Share intelligence between all bot instances.

    Maintains a centralized knowledge base that all instances can
    contribute to and query. Includes server state, player intel,
    admin activity tracking, and event logging.

    This class is thread-safe for concurrent access from multiple
    bot instances.
    """

    def __init__(self) -> None:
        self.server_state: Dict[str, Any] = {}
        self.player_intel: Dict[str, Dict[str, Any]] = {}
        self.admin_schedule: Dict[str, List[Dict[str, Any]]] = {}
        self.event_log: List[Dict[str, Any]] = []
        self._lock = threading.RLock()
        self._max_log_entries = 10000
        self._session_start = time.time()

    def share_server_state(self, instance_id: str, state: Dict[str, Any]) -> None:
        """Share server state observations from an instance.

        Args:
            instance_id: ID of the reporting instance.
            state: Server state dictionary.
        """
        with self._lock:
            self.server_state[instance_id] = {
                "state": state,
                "timestamp": time.time(),
            }
            self._prune_old_state()

    def get_shared_server_state(self) -> Dict[str, Any]:
        """Get the aggregated server state from all instances.

        Returns:
            Merged server state dictionary with the most recent data.
        """
        with self._lock:
            if not self.server_state:
                return {}

            # Merge states, preferring most recent
            merged: Dict[str, Any] = {}
            latest_ts = 0.0
            for instance_id, data in self.server_state.items():
                if data["timestamp"] > latest_ts:
                    latest_ts = data["timestamp"]
                    merged.update(data["state"])
            return merged

    def report_player(self, instance_id: str, ckey: str, intel: Dict[str, Any]) -> None:
        """Report intelligence about a player.

        Args:
            instance_id: ID of the reporting instance.
            ckey: Player ckey.
            intel: Intelligence dictionary (bp, race, location, etc.).
        """
        with self._lock:
            if ckey not in self.player_intel:
                self.player_intel[ckey] = {
                    "first_seen": time.time(),
                    "reports": [],
                    "latest": {},
                }

            report = {
                "instance_id": instance_id,
                "timestamp": time.time(),
                "intel": intel,
            }
            self.player_intel[ckey]["reports"].append(report)
            self.player_intel[ckey]["latest"] = intel

            # Prune old reports
            max_reports = 100
            if len(self.player_intel[ckey]["reports"]) > max_reports:
                self.player_intel[ckey]["reports"] = self.player_intel[ckey]["reports"][-max_reports:]

    def get_player_intel(self, ckey: str) -> Dict[str, Any]:
        """Get all intelligence about a specific player.

        Args:
            ckey: Player ckey to look up.

        Returns:
            Intelligence dictionary, or empty dict if unknown.
        """
        with self._lock:
            return self.player_intel.get(ckey, {}).get("latest", {})

    def get_all_player_intel(self) -> Dict[str, Dict[str, Any]]:
        """Get intelligence on all known players.

        Returns:
            Dictionary mapping ckey to latest intel.
        """
        with self._lock:
            return {
                ckey: data.get("latest", {})
                for ckey, data in self.player_intel.items()
            }

    def report_admin_activity(
        self,
        instance_id: str,
        admin: str,
        action: str,
    ) -> None:
        """Report admin activity observation.

        Args:
            instance_id: ID of the reporting instance.
            admin: Admin ckey.
            action: Action observed (e.g., "banned PlayerX").
        """
        with self._lock:
            if admin not in self.admin_schedule:
                self.admin_schedule[admin] = []

            entry = {
                "instance_id": instance_id,
                "timestamp": time.time(),
                "action": action,
                "hour": datetime.utcnow().hour,
            }
            self.admin_schedule[admin].append(entry)

            # Prune old entries
            max_entries = 500
            if len(self.admin_schedule[admin]) > max_entries:
                self.admin_schedule[admin] = self.admin_schedule[admin][-max_entries:]

            # Also log the event
            self._log_event("admin_activity", {
                "admin": admin,
                "action": action,
                "instance_id": instance_id,
            })

    def get_admin_schedule(self) -> Dict[str, Any]:
        """Get admin online patterns and activity history.

        Returns:
            Dictionary with admin activity statistics.
        """
        with self._lock:
            schedule: Dict[str, Any] = {}
            for admin, entries in self.admin_schedule.items():
                if not entries:
                    continue

                # Calculate hourly distribution
                hours: Dict[int, int] = {}
                for entry in entries:
                    h = entry.get("hour", 0)
                    hours[h] = hours.get(h, 0) + 1

                # Find most active hours
                sorted_hours = sorted(hours.items(), key=lambda x: x[1], reverse=True)
                peak_hours = [h for h, _ in sorted_hours[:3]]

                schedule[admin] = {
                    "total_observations": len(entries),
                    "first_seen": entries[0]["timestamp"],
                    "last_seen": entries[-1]["timestamp"],
                    "peak_hours": sorted(peak_hours),
                    "recent_actions": [e["action"] for e in entries[-10:]],
                }
            return schedule

    def get_best_training_window(self) -> Dict[str, Any]:
        """Based on all intel, determine the safest training window.

        Analyzes admin activity patterns and player counts to
        recommend optimal training times.

        Returns:
            Dictionary with recommended training window.
        """
        with self._lock:
            admin_sched = self.get_admin_schedule()

            # Find hours with least admin activity
            all_hours = list(range(24))
            admin_active_hours: set[int] = set()
            for admin_data in admin_sched.values():
                admin_active_hours.update(admin_data.get("peak_hours", []))

            safe_hours = [h for h in all_hours if h not in admin_active_hours]
            if not safe_hours:
                # Fallback: find least active hours
                hour_counts: Dict[int, int] = {}
                for admin_data in admin_sched.values():
                    for h in admin_data.get("peak_hours", []):
                        hour_counts[h] = hour_counts.get(h, 0) + 1
                sorted_hours = sorted(all_hours, key=lambda h: hour_counts.get(h, 0))
                safe_hours = sorted_hours[:6]

            return {
                "safe_hours_utc": sorted(safe_hours),
                "safe_hours_local": sorted((h % 24) for h in safe_hours),
                "admin_count": len(admin_sched),
                "most_active_admins": list(admin_sched.keys())[:5],
                "recommendation": (
                    f"Train during UTC hours {sorted(safe_hours)[:3]} "
                    f"when admin activity is lowest."
                ),
                "confidence": "high" if len(admin_sched) > 5 else "medium",
            }

    def _log_event(self, event_type: str, data: Dict[str, Any]) -> None:
        """Add an entry to the event log.

        Args:
            event_type: Type of event.
            data: Event data dictionary.
        """
        entry = {
            "type": event_type,
            "timestamp": time.time(),
            "data": data,
        }
        self.event_log.append(entry)

        # Prune old entries
        if len(self.event_log) > self._max_log_entries:
            self.event_log = self.event_log[-self._max_log_entries:]

    def get_event_log(
        self,
        event_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Get recent events from the log.

        Args:
            event_type: Filter by event type (optional).
            limit: Maximum number of entries to return.

        Returns:
            List of event entries.
        """
        with self._lock:
            events = self.event_log
            if event_type:
                events = [e for e in events if e["type"] == event_type]
            return events[-limit:]

    def _prune_old_state(self, max_age_seconds: float = 300.0) -> None:
        """Remove stale server state entries.

        Args:
            max_age_seconds: Maximum age before pruning.
        """
        cutoff = time.time() - max_age_seconds
        stale = [
            iid for iid, data in self.server_state.items()
            if data["timestamp"] < cutoff
        ]
        for iid in stale:
            del self.server_state[iid]

    def to_dict(self) -> Dict[str, Any]:
        """Serialize intelligence to dictionary.

        Returns:
            Dictionary with all intelligence data.
        """
        with self._lock:
            return {
                "server_state": self.server_state,
                "player_intel": self.player_intel,
                "admin_schedule": self.admin_schedule,
                "event_log": self.event_log[-1000:],  # Limit serialized log
                "session_start": self._session_start,
            }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SharedIntelligence":
        """Restore intelligence from dictionary.

        Args:
            data: Dictionary from to_dict().

        Returns:
            Reconstructed SharedIntelligence.
        """
        intel = cls()
        intel.server_state = data.get("server_state", {})
        intel.player_intel = data.get("player_intel", {})
        intel.admin_schedule = data.get("admin_schedule", {})
        intel.event_log = data.get("event_log", [])
        intel._session_start = data.get("session_start", time.time())
        return intel


# ---------------------------------------------------------------------------
# SwarmOrchestrator
# ---------------------------------------------------------------------------


class SwarmOrchestrator:
    """Coordinate multiple bot instances as a swarm.

    Central management hub for the bot swarm. Handles instance
    lifecycle, strategy distribution, shared intelligence, and
    state persistence.

    Attributes:
        instances: Dictionary mapping instance_id to BotInstance.
        strategies: StrategyDistributor for strategy management.
        shared_intel: SharedIntelligence for cross-instance knowledge.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        self.config = config or {}
        self.instances: Dict[str, BotInstance] = {}
        self.strategies = StrategyDistributor()
        self.shared_intel = SharedIntelligence()
        self._lock = threading.RLock()
        self._running = False
        self._orchestrator_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._command_queue: List[Dict[str, Any]] = []
        self._start_time: float = 0.0

    # ===================================================================
    # Lifecycle
    # ===================================================================

    def start(self) -> None:
        """Start the orchestrator.

        Initializes the orchestrator thread and begins processing
        the command queue.
        """
        if self._running:
            logger.warning("Orchestrator already running")
            return

        self._running = True
        self._stop_event.clear()
        self._start_time = time.time()

        # Start all existing idle instances
        with self._lock:
            for instance in self.instances.values():
                if instance.status == "idle":
                    instance.start()

        logger.info("Swarm orchestrator started with %d instances", len(self.instances))

    def stop(self) -> None:
        """Stop the orchestrator and all instances.

        Gracefully shuts down all bot instances and the orchestrator.
        """
        self._stop_event.set()
        self._running = False

        with self._lock:
            for instance in list(self.instances.values()):
                instance.stop()

        logger.info("Swarm orchestrator stopped")

    # ===================================================================
    # Instance Management
    # ===================================================================

    def spawn_instance(
        self,
        account: Optional[str] = None,
        character: Optional[str] = None,
        strategy: str = "auto",
        server_ip: Optional[str] = None,
    ) -> str:
        """Spawn a new bot instance.

        Creates a new BotInstance with a unique ID and starts it.

        Args:
            account: Account username (optional).
            character: Character name (optional).
            strategy: Strategy name or "auto" (default).
            server_ip: Target server IP (optional).

        Returns:
            The new instance_id string.
        """
        instance_id = f"bot-{uuid.uuid4().hex[:8]}"

        account_dict: Dict[str, Any] = {"username": account or f"user_{instance_id[-4:]}"}
        character_dict: Dict[str, Any] = {"name": character or f"char_{instance_id[-4:]}"}
        instance_config = self.config.get("instance", {})

        instance = BotInstance(
            instance_id=instance_id,
            account=account_dict,
            character=character_dict,
            strategy=strategy,
            config=instance_config,
        )

        with self._lock:
            self.instances[instance_id] = instance

        # Assign strategy
        if strategy == "auto":
            strategy = self.strategies.get_optimal_strategy(
                self.shared_intel.get_shared_server_state()
            )
        self.strategies.assign_strategy(instance, strategy)

        # Auto-start if orchestrator is running
        if self._running:
            instance.start()

        logger.info(
            "Spawned instance %s (strategy=%s, account=%s)",
            instance_id,
            instance.strategy,
            account_dict["username"],
        )
        return instance_id

    def kill_instance(self, instance_id: str) -> None:
        """Kill a bot instance.

        Stops and removes the instance from the swarm.

        Args:
            instance_id: ID of the instance to kill.

        Raises:
            KeyError: If instance_id does not exist.
        """
        with self._lock:
            if instance_id not in self.instances:
                raise KeyError(f"Instance {instance_id} not found")

            instance = self.instances[instance_id]
            instance.stop()
            del self.instances[instance_id]

        logger.info("Killed instance %s", instance_id)

    def get_instance_status(self, instance_id: Optional[str] = None) -> Dict[str, Any]:
        """Get status of one or all instances.

        Args:
            instance_id: Specific instance ID, or None for all.

        Returns:
            Dictionary with status information.
        """
        with self._lock:
            if instance_id:
                if instance_id not in self.instances:
                    return {"error": f"Instance {instance_id} not found"}
                return self.instances[instance_id].get_status()

            return {
                "instance_count": len(self.instances),
                "instances": {
                    iid: inst.get_status() for iid, inst in self.instances.items()
                },
            }

    # ===================================================================
    # Command & Control
    # ===================================================================

    def broadcast_command(
        self,
        command: str,
        params: Optional[Dict[str, Any]] = None,
        instance_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Send a command to all or selected instances.

        Args:
            command: Command string (pause, resume, stop, etc.).
            params: Optional parameters dictionary.
            instance_ids: Specific instance IDs, or None for all.

        Returns:
            Dictionary with command results per instance.
        """
        params = params or {}
        results: Dict[str, str] = {}

        with self._lock:
            targets = (
                {iid: self.instances[iid] for iid in instance_ids if iid in self.instances}
                if instance_ids
                else dict(self.instances)
            )

        for iid, instance in targets.items():
            try:
                if command == "pause":
                    instance.pause()
                    results[iid] = "paused"
                elif command == "resume":
                    instance.resume()
                    results[iid] = "resumed"
                elif command == "stop":
                    instance.stop()
                    results[iid] = "stopped"
                elif command == "start":
                    instance.start()
                    results[iid] = "started"
                elif command == "cheat_on":
                    results[iid] = f"cheats_enabled: {params.get('mode', 'all')}"
                elif command == "cheat_off":
                    results[iid] = "cheats_disabled"
                elif command == "afk_start":
                    instance.set_strategy("afk_train")
                    results[iid] = "afk_started"
                elif command == "afk_stop":
                    instance.set_strategy("mixed")
                    results[iid] = "afk_stopped"
                elif command == "set_strategy":
                    new_strategy = params.get("strategy", "mixed")
                    instance.set_strategy(new_strategy)
                    results[iid] = f"strategy_set:{new_strategy}"
                else:
                    results[iid] = f"unknown_command: {command}"
            except Exception as exc:
                results[iid] = f"error: {exc}"
                logger.error("Command '%s' failed on %s: %s", command, iid, exc)

        logger.info(
            "Broadcast command '%s' to %d instances",
            command,
            len(results),
        )
        return results

    def distribute_strategy(self, strategy: str, target_count: int) -> None:
        """Distribute a strategy across N instances.

        Assigns the specified strategy to up to target_count idle
        or running instances.

        Args:
            strategy: Strategy name to distribute.
            target_count: Maximum number of instances to assign.
        """
        assigned = 0
        with self._lock:
            for instance in self.instances.values():
                if assigned >= target_count:
                    break
                if instance.status in ("idle", "running"):
                    self.strategies.assign_strategy(instance, strategy)
                    assigned += 1

        logger.info(
            "Distributed strategy '%s' to %d instances",
            strategy,
            assigned,
        )

    # ===================================================================
    # Statistics & Intelligence
    # ===================================================================

    def get_swarm_stats(self) -> Dict[str, Any]:
        """Aggregate statistics from all instances.

        Returns:
            Dictionary with swarm-wide statistics.
        """
        with self._lock:
            total_instances = len(self.instances)
            if total_instances == 0:
                return {"instance_count": 0, "status": "no_instances"}

            status_counts: Dict[str, int] = {}
            strategy_counts: Dict[str, int] = {}
            total_commands = 0
            total_battles_won = 0
            total_battles_lost = 0
            total_bp_gained = 0
            total_training_cycles = 0
            total_play_time = 0.0

            for instance in self.instances.values():
                status_counts[instance.status] = status_counts.get(instance.status, 0) + 1
                strategy_counts[instance.strategy] = strategy_counts.get(instance.strategy, 0) + 1
                stats = instance.stats
                total_commands += stats.get("commands_sent", 0)
                total_battles_won += stats.get("battles_won", 0)
                total_battles_lost += stats.get("battles_lost", 0)
                total_bp_gained += stats.get("bp_gained", 0)
                total_training_cycles += stats.get("training_cycles", 0)
                total_play_time += stats.get("play_time_seconds", 0)

            win_rate = 0.0
            total_battles = total_battles_won + total_battles_lost
            if total_battles > 0:
                win_rate = (total_battles_won / total_battles) * 100

            return {
                "instance_count": total_instances,
                "uptime_seconds": time.time() - self._start_time if self._start_time else 0,
                "status_distribution": status_counts,
                "strategy_distribution": strategy_counts,
                "aggregate_stats": {
                    "total_commands_sent": total_commands,
                    "total_battles_won": total_battles_won,
                    "total_battles_lost": total_battles_lost,
                    "total_battles": total_battles,
                    "win_rate_percent": round(win_rate, 1),
                    "total_bp_gained": total_bp_gained,
                    "total_training_cycles": total_training_cycles,
                    "total_play_time_hours": round(total_play_time / 3600, 1),
                },
                "intelligence": {
                    "known_players": len(self.shared_intel.player_intel),
                    "observed_admins": len(self.shared_intel.admin_schedule),
                    "event_count": len(self.shared_intel.event_log),
                },
            }

    def get_shared_intel(self) -> SharedIntelligence:
        """Get the shared intelligence object.

        Returns:
            The SharedIntelligence instance.
        """
        return self.shared_intel

    # ===================================================================
    # Persistence
    # ===================================================================

    def save_state(self, path: str) -> None:
        """Save the full orchestrator state to a JSON file.

        Args:
            path: File path to save to.
        """
        with self._lock:
            state = {
                "version": 1,
                "timestamp": time.time(),
                "running": self._running,
                "config": self.config,
                "instances": {
                    iid: inst.to_dict() for iid, inst in self.instances.items()
                },
                "intelligence": self.shared_intel.to_dict(),
            }

        try:
            with open(path, "w") as f:
                json.dump(state, f, indent=2, default=str)
            logger.info("Swarm state saved to %s", path)
        except Exception as exc:
            logger.error("Failed to save state to %s: %s", path, exc)
            raise

    def load_state(self, path: str) -> None:
        """Load orchestrator state from a JSON file.

        Args:
            path: File path to load from.
        """
        try:
            with open(path, "r") as f:
                state = json.load(f)
        except Exception as exc:
            logger.error("Failed to load state from %s: %s", path, exc)
            raise

        with self._lock:
            self.config = state.get("config", {})
            self._running = state.get("running", False)

            # Restore instances
            self.instances.clear()
            for iid, inst_data in state.get("instances", {}).items():
                try:
                    instance = BotInstance.from_dict(inst_data)
                    self.instances[iid] = instance
                except Exception as exc:
                    logger.warning("Failed to restore instance %s: %s", iid, exc)

            # Restore intelligence
            if "intelligence" in state:
                self.shared_intel = SharedIntelligence.from_dict(state["intelligence"])

        logger.info(
            "Swarm state loaded from %s: %d instances restored",
            path,
            len(self.instances),
        )

    def export_report(self, path: str) -> None:
        """Export a comprehensive swarm report to a JSON file.

        Args:
            path: File path to export to.
        """
        report = {
            "generated_at": datetime.utcnow().isoformat() + "Z",
            "swarm_stats": self.get_swarm_stats(),
            "instance_details": [
                inst.get_status() for inst in self.instances.values()
            ],
            "admin_schedule": self.shared_intel.get_admin_schedule(),
            "best_training_window": self.shared_intel.get_best_training_window(),
            "recent_events": self.shared_intel.get_event_log(limit=50),
        }

        try:
            with open(path, "w") as f:
                json.dump(report, f, indent=2, default=str)
            logger.info("Swarm report exported to %s", path)
        except Exception as exc:
            logger.error("Failed to export report to %s: %s", path, exc)
            raise
