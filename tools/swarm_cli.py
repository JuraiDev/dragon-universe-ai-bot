#!/usr/bin/env python3
"""
Swarm CLI -- Command-line interface for managing the bot swarm.

Provides a comprehensive CLI for controlling the DU Bot Swarm including:
- Instance lifecycle (spawn, kill, status)
- Command broadcasting (pause, resume, stop, afk control)
- Statistics and intelligence queries
- Cheat management
- State persistence

Usage:
    python tools/swarm_cli.py status              # Show all instances
    python tools/swarm_cli.py spawn --account abc --strategy pvp
    python tools/swarm_cli.py kill <instance_id>
    python tools/swarm_cli.py broadcast --cmd pause
    python tools/swarm_cli.py stats
    python tools/swarm_cli.py intel              # Show shared intelligence
    python tools/swarm_cli.py intel --admin      # Show admin schedule
    python tools/swarm_cli.py save --file state.json
    python tools/swarm_cli.py load --file state.json
    python tools/swarm_cli.py report --file report.json

Environment:
    DU_SWARM_CONFIG: Path to swarm configuration file (optional).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("du_bot.tools.swarm_cli")

# ---------------------------------------------------------------------------
# Orchestrator import with fallback
# ---------------------------------------------------------------------------

try:
    from coordinator.orchestrator import (
        BotInstance,
        SharedIntelligence,
        StrategyDistributor,
        SwarmOrchestrator,
    )
    _HAS_ORCHESTRATOR = True
except ImportError:
    _HAS_ORCHESTRATOR = False
    logger.warning("Orchestrator module not available. Running in mock mode.")


# ---------------------------------------------------------------------------
# Global orchestrator instance (lazy-initialized)
# ---------------------------------------------------------------------------

_orch: Optional[Any] = None


def get_orchestrator() -> Any:
    """Get or create the global SwarmOrchestrator instance."""
    global _orch
    if _orch is None:
        if not _HAS_ORCHESTRATOR:
            print("ERROR: Orchestrator module is not available.", file=sys.stderr)
            sys.exit(1)

        config_path = os.environ.get("DU_SWARM_CONFIG")
        config: Dict[str, Any] = {}
        if config_path and os.path.exists(config_path):
            with open(config_path) as f:
                config = json.load(f)

        _orch = SwarmOrchestrator(config=config)
        _orch.start()
    return _orch


# ---------------------------------------------------------------------------
# Status display
# ---------------------------------------------------------------------------


def show_status() -> None:
    """Display a beautiful status table of all instances."""
    orch = get_orchestrator()
    status = orch.get_instance_status()

    instances = status.get("instances", {})
    if not instances:
        print("No instances running.")
        return

    # Header
    print()
    print(f"{'Instance ID':<16} {'Account':<16} {'Character':<16} {'Strategy':<14} {'Status':<10} {'Uptime'}")
    print("-" * 90)

    total = 0
    running = 0
    for iid, inst in sorted(instances.items()):
        total += 1
        if inst.get("status") == "running":
            running += 1
        uptime = inst.get("uptime_seconds", 0)
        uptime_str = f"{int(uptime // 3600)}h{int((uptime % 3600) // 60)}m"

        print(
            f"{iid:<16} "
            f"{inst.get('account', 'N/A'):<16} "
            f"{inst.get('character', 'N/A'):<16} "
            f"{inst.get('strategy', 'N/A'):<14} "
            f"{inst.get('status', 'N/A'):<10} "
            f"{uptime_str}"
        )

    print("-" * 90)
    print(f"Total: {total} instances ({running} running, {total - running} other)")
    print()


# ---------------------------------------------------------------------------
# Spawn
# ---------------------------------------------------------------------------


def spawn_instance(args: argparse.Namespace) -> None:
    """Spawn a new bot instance."""
    orch = get_orchestrator()

    strategy = args.strategy
    if strategy == "auto":
        strategy = "mixed"

    instance_id = orch.spawn_instance(
        account=args.account,
        character=args.character,
        strategy=strategy,
        server_ip=args.server,
    )

    print(f"Spawned instance: {instance_id}")
    print(f"  Strategy: {strategy}")
    if args.account:
        print(f"  Account: {args.account}")
    if args.character:
        print(f"  Character: {args.character}")


# ---------------------------------------------------------------------------
# Kill
# ---------------------------------------------------------------------------


def kill_instance(args: argparse.Namespace) -> None:
    """Kill a bot instance."""
    orch = get_orchestrator()
    try:
        orch.kill_instance(args.instance_id)
        print(f"Killed instance: {args.instance_id}")
    except KeyError:
        print(f"ERROR: Instance '{args.instance_id}' not found.", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# Pause / Resume
# ---------------------------------------------------------------------------


def pause_all(args: argparse.Namespace) -> None:
    """Pause all running instances."""
    orch = get_orchestrator()
    results = orch.broadcast_command("pause")
    paused = sum(1 for r in results.values() if r == "paused")
    print(f"Paused {paused} instances.")


def resume_all(args: argparse.Namespace) -> None:
    """Resume all paused instances."""
    orch = get_orchestrator()
    results = orch.broadcast_command("resume")
    resumed = sum(1 for r in results.values() if r == "resumed")
    print(f"Resumed {resumed} instances.")


# ---------------------------------------------------------------------------
# Broadcast
# ---------------------------------------------------------------------------


def broadcast_command(args: argparse.Namespace) -> None:
    """Broadcast a command to all or selected instances."""
    orch = get_orchestrator()
    params = {}

    if args.cmd == "set_strategy" and hasattr(args, "strategy"):
        params["strategy"] = args.strategy

    results = orch.broadcast_command(args.cmd, params=params)

    success = sum(1 for r in results.values() if "error" not in r)
    failed = len(results) - success

    print(f"Command '{args.cmd}' sent to {len(results)} instances.")
    print(f"  Success: {success}, Failed: {failed}")

    if failed > 0:
        for iid, result in results.items():
            if "error" in result:
                print(f"  {iid}: {result}")


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------


def show_stats(args: argparse.Namespace) -> None:
    """Show aggregate swarm statistics."""
    orch = get_orchestrator()
    stats = orch.get_swarm_stats()

    print()
    print("=" * 50)
    print("           S W A R M   S T A T S")
    print("=" * 50)

    print(f"\nInstances: {stats.get('instance_count', 0)}")
    uptime = stats.get('uptime_seconds', 0)
    if uptime:
        print(f"Uptime: {int(uptime // 3600)}h {int((uptime % 3600) // 60)}m {int(uptime % 60)}s")

    # Status distribution
    status_dist = stats.get("status_distribution", {})
    if status_dist:
        print(f"\nStatus Distribution:")
        for status, count in sorted(status_dist.items()):
            bar = "█" * count
            print(f"  {status:<12} {count:>3} {bar}")

    # Strategy distribution
    strat_dist = stats.get("strategy_distribution", {})
    if strat_dist:
        print(f"\nStrategy Distribution:")
        for strategy, count in sorted(strat_dist.items(), key=lambda x: -x[1]):
            bar = "█" * count
            print(f"  {strategy:<14} {count:>3} {bar}")

    # Aggregate stats
    agg = stats.get("aggregate_stats", {})
    if agg:
        print(f"\nAggregate Statistics:")
        print(f"  Commands Sent:    {agg.get('total_commands_sent', 0):,}")
        print(f"  Battles Won:      {agg.get('total_battles_won', 0):,}")
        print(f"  Battles Lost:     {agg.get('total_battles_lost', 0):,}")
        print(f"  Win Rate:         {agg.get('win_rate_percent', 0)}%")
        print(f"  BP Gained:        {agg.get('total_bp_gained', 0):,}")
        print(f"  Training Cycles:  {agg.get('total_training_cycles', 0):,}")
        print(f"  Play Time:        {agg.get('total_play_time_hours', 0)}h")

    # Intelligence
    intel = stats.get("intelligence", {})
    if intel:
        print(f"\nIntelligence:")
        print(f"  Known Players:    {intel.get('known_players', 0)}")
        print(f"  Observed Admins:  {intel.get('observed_admins', 0)}")
        print(f"  Event Count:      {intel.get('event_count', 0)}")

    print()


# ---------------------------------------------------------------------------
# Intel
# ---------------------------------------------------------------------------


def show_intel(args: argparse.Namespace) -> None:
    """Show shared intelligence data."""
    orch = get_orchestrator()
    intel = orch.get_shared_intel()

    if args.player:
        player_data = intel.get_player_intel(args.player)
        if player_data:
            print(f"\nPlayer Intel: {args.player}")
            print(json.dumps(player_data, indent=2, default=str))
        else:
            print(f"No intelligence on player '{args.player}'.")
        return

    if args.admin:
        schedule = intel.get_admin_schedule()
        if schedule:
            print(f"\nAdmin Schedule ({len(schedule)} admins observed):")
            print("-" * 50)
            for admin, data in sorted(schedule.items()):
                print(f"\n  {admin}:")
                print(f"    Total observations: {data.get('total_observations', 0)}")
                print(f"    Peak hours (UTC): {data.get('peak_hours', [])}")
                recent = data.get("recent_actions", [])
                if recent:
                    print(f"    Recent actions:")
                    for action in recent[-5:]:
                        print(f"      - {action}")
        else:
            print("No admin activity observed yet.")
        return

    if args.training:
        window = intel.get_best_training_window()
        print(f"\nBest Training Window:")
        print(f"  Safe Hours (UTC): {window.get('safe_hours_utc', [])}")
        print(f"  Admin Count: {window.get('admin_count', 0)}")
        print(f"  Confidence: {window.get('confidence', 'unknown')}")
        print(f"  {window.get('recommendation', '')}")
        return

    # Default: show summary
    print(f"\nShared Intelligence Summary:")
    print(f"  Known Players: {len(intel.player_intel)}")
    print(f"  Observed Admins: {len(intel.admin_schedule)}")
    print(f"  Total Events: {len(intel.event_log)}")

    recent_events = intel.get_event_log(limit=10)
    if recent_events:
        print(f"\nRecent Events:")
        for event in recent_events:
            ts = event.get("timestamp", 0)
            print(f"  [{ts:.0f}] {event.get('type', 'unknown')}: {event.get('data', {})}")

    print()


# ---------------------------------------------------------------------------
# Cheat
# ---------------------------------------------------------------------------


def manage_cheats(args: argparse.Namespace) -> None:
    """Manage cheat modes on instances."""
    orch = get_orchestrator()

    target_instances = None
    if args.instance:
        target_instances = [args.instance]

    if args.enable:
        for cheat in args.enable:
            results = orch.broadcast_command(
                "cheat_on",
                params={"mode": cheat},
                instance_ids=target_instances,
            )
            print(f"Enabled '{cheat}' on {len(results)} instances.")

    if args.disable:
        for cheat in args.disable:
            if cheat == "all":
                # Disable all known cheats
                for c in ["god_mode", "speed", "no_cooldown", "one_shot", "max_stats"]:
                    results = orch.broadcast_command(
                        "cheat_off",
                        params={"mode": c},
                        instance_ids=target_instances,
                    )
                print("Disabled all cheats.")
                break
            else:
                results = orch.broadcast_command(
                    "cheat_off",
                    params={"mode": cheat},
                    instance_ids=target_instances,
                )
                print(f"Disabled '{cheat}' on {len(results)} instances.")


# ---------------------------------------------------------------------------
# Strategy
# ---------------------------------------------------------------------------


def show_strategies(args: argparse.Namespace) -> None:
    """List all available strategies."""
    dist = StrategyDistributor()
    strategies = dist.list_strategies()

    print(f"\nAvailable Strategies ({len(strategies)}):")
    print("-" * 50)
    for name, desc in sorted(strategies.items()):
        print(f"  {name:<16} - {desc}")
    print()


def set_strategy(args: argparse.Namespace) -> None:
    """Set strategy for one or all instances."""
    orch = get_orchestrator()

    if args.instance:
        # Set for specific instance
        orch.broadcast_command(
            "set_strategy",
            params={"strategy": args.strategy},
            instance_ids=[args.instance],
        )
        print(f"Set strategy '{args.strategy}' for instance {args.instance}.")
    else:
        # Distribute across all instances
        orch.distribute_strategy(args.strategy, args.count)
        print(f"Distributed strategy '{args.strategy}' to {args.count} instances.")


# ---------------------------------------------------------------------------
# Save / Load
# ---------------------------------------------------------------------------


def save_state(args: argparse.Namespace) -> None:
    """Save swarm state to a file."""
    orch = get_orchestrator()
    filepath = args.file or "swarm_state.json"
    orch.save_state(filepath)
    print(f"Swarm state saved to {filepath}")


def load_state(args: argparse.Namespace) -> None:
    """Load swarm state from a file."""
    orch = get_orchestrator()
    filepath = args.file or "swarm_state.json"
    if not os.path.exists(filepath):
        print(f"ERROR: File not found: {filepath}", file=sys.stderr)
        sys.exit(1)
    orch.load_state(filepath)
    print(f"Swarm state loaded from {filepath}")


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def export_report(args: argparse.Namespace) -> None:
    """Export comprehensive swarm report."""
    orch = get_orchestrator()
    filepath = args.file or "swarm_report.json"
    orch.export_report(filepath)
    print(f"Swarm report exported to {filepath}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    """Main CLI entry point with argument parsing."""
    parser = argparse.ArgumentParser(
        description="DU Bot Swarm CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s status
  %(prog)s spawn --account player1 --strategy pvp
  %(prog)s kill bot-a1b2c3d4
  %(prog)s broadcast --cmd pause
  %(prog)s broadcast --cmd set_strategy --strategy afk_train
  %(prog)s stats
  %(prog)s intel --admin
  %(prog)s intel --training
  %(prog)s strategies
  %(prog)s set-strategy --strategy scout --count 3
  %(prog)s save --file swarm_state.json
  %(prog)s load --file swarm_state.json
  %(prog)s report --file swarm_report.json
        """,
    )
    subparsers = parser.add_subparsers(dest="command", help="Command to execute")

    # status
    subparsers.add_parser("status", help="Show swarm status")

    # spawn
    spawn_parser = subparsers.add_parser("spawn", help="Spawn new instance")
    spawn_parser.add_argument("--account", help="Account username")
    spawn_parser.add_argument("--character", help="Character name")
    spawn_parser.add_argument(
        "--strategy",
        default="auto",
        choices=[
            "afk_train",
            "power_level",
            "pvp",
            "scout",
            "exploit",
            "leech",
            "social",
            "mixed",
            "auto",
        ],
        help="Strategy for the new instance",
    )
    spawn_parser.add_argument("--server", help="Target server IP")

    # kill
    kill_parser = subparsers.add_parser("kill", help="Kill instance")
    kill_parser.add_argument("instance_id", help="Instance ID to kill")

    # pause
    subparsers.add_parser("pause", help="Pause all instances")

    # resume
    subparsers.add_parser("resume", help="Resume all instances")

    # broadcast
    broadcast_parser = subparsers.add_parser("broadcast", help="Send command to all")
    broadcast_parser.add_argument(
        "--cmd",
        required=True,
        choices=[
            "pause",
            "resume",
            "stop",
            "start",
            "cheat_on",
            "cheat_off",
            "afk_start",
            "afk_stop",
            "set_strategy",
        ],
        help="Command to broadcast",
    )

    # stats
    subparsers.add_parser("stats", help="Show aggregate stats")

    # intel
    intel_parser = subparsers.add_parser("intel", help="Show shared intelligence")
    intel_parser.add_argument("--player", help="Get intel on specific player")
    intel_parser.add_argument("--admin", action="store_true", help="Show admin schedule")
    intel_parser.add_argument(
        "--training", action="store_true", help="Show best training windows"
    )

    # cheat
    cheat_parser = subparsers.add_parser("cheat", help="Cheat commands")
    cheat_parser.add_argument("--instance", help="Target specific instance")
    cheat_parser.add_argument(
        "--enable",
        nargs="+",
        choices=["god_mode", "speed", "no_cooldown", "one_shot", "max_stats"],
        help="Enable cheats",
    )
    cheat_parser.add_argument(
        "--disable",
        nargs="+",
        choices=["all", "god_mode", "speed", "no_cooldown", "one_shot", "max_stats"],
        help="Disable cheats",
    )

    # strategies
    subparsers.add_parser("strategies", help="List available strategies")

    # set-strategy
    set_strat_parser = subparsers.add_parser("set-strategy", help="Set strategy")
    set_strat_parser.add_argument("--strategy", required=True, help="Strategy name")
    set_strat_parser.add_argument("--instance", help="Target specific instance")
    set_strat_parser.add_argument(
        "--count", type=int, default=1, help="Number of instances"
    )

    # save
    save_parser = subparsers.add_parser("save", help="Save swarm state")
    save_parser.add_argument("--file", help="State file path")

    # load
    load_parser = subparsers.add_parser("load", help="Load swarm state")
    load_parser.add_argument("--file", help="State file path")

    # report
    report_parser = subparsers.add_parser("report", help="Export swarm report")
    report_parser.add_argument("--file", help="Report file path")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    # Route to handler
    if args.command == "status":
        show_status()
    elif args.command == "spawn":
        spawn_instance(args)
    elif args.command == "kill":
        kill_instance(args)
    elif args.command == "pause":
        pause_all(args)
    elif args.command == "resume":
        resume_all(args)
    elif args.command == "broadcast":
        broadcast_command(args)
    elif args.command == "stats":
        show_stats(args)
    elif args.command == "intel":
        show_intel(args)
    elif args.command == "cheat":
        manage_cheats(args)
    elif args.command == "strategies":
        show_strategies(args)
    elif args.command == "set-strategy":
        set_strategy(args)
    elif args.command == "save":
        save_state(args)
    elif args.command == "load":
        load_state(args)
    elif args.command == "report":
        export_report(args)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
