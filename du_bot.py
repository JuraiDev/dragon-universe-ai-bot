#!/usr/bin/env python3
"""
Dragon Universe AI Automation System -- Entry Point (V3).

V3 reads game state directly from process memory instead of screenshots.
No CV, no OCR, no image capture — just direct memory access for exact values.

Usage:
    python du_bot.py [--config PATH] [--debug] [--no-llm] [--calibration PATH]

Arguments:
    --config PATH       Path to the YAML configuration file (default: config.yaml)
    --debug             Enable debug-level logging
    --no-llm            Disable LLM strategic decisions (rule-based only)
    --dashboard         Auto-launch the Streamlit dashboard
    --calibration PATH  Path to a saved memory offset calibration JSON file

Examples:
    python du_bot.py
    python du_bot.py --config my_config.yaml --debug
    python du_bot.py --no-llm                    # Run without LLM calls
    python du_bot.py --calibration offsets.json  # Use saved calibration
"""

from __future__ import annotations

import argparse
import logging
import sys


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------
def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments.

    Args:
        argv: Argument list. Defaults to sys.argv[1:].

    Returns:
        Parsed namespace object.
    """
    parser = argparse.ArgumentParser(
        prog="du_bot",
        description=(
            "Dragon Universe AI Automation System V3 — "
            "Memory-based game state reading (no screenshots)"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python du_bot.py                           # Run with defaults
  python du_bot.py --debug                   # Enable verbose debug output
  python du_bot.py --config alt.yaml         # Use alternate configuration
  python du_bot.py --no-llm                  # Disable LLM (rule-based only)
  python du_bot.py --calibration offsets.json  # Load saved memory offsets
        """,
    )
    parser.add_argument(
        "--config",
        type=str,
        default="config.yaml",
        help="Path to the YAML configuration file (default: config.yaml)",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug-level logging (verbose output)",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Disable LLM strategic decisions (rule-based mode only)",
    )
    parser.add_argument(
        "--dashboard",
        action="store_true",
        help="Auto-launch the Streamlit dashboard on startup",
    )
    parser.add_argument(
        "--calibration",
        type=str,
        default=None,
        help=(
            "Path to a saved memory offset calibration JSON file. "
            "Generate one with: python tools/find_offsets.py"
        ),
    )
    return parser.parse_args(argv)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    """Main entry point for the DU AI Automation System V3.

    Args:
        argv: Optional argument list for testing.

    Returns:
        Exit code (0 for success, 1 for error).
    """
    args = _parse_args(argv)

    # Import here so that --help works even if dependencies are missing
    try:
        from core.orchestrator import DUOrchestrator
    except ImportError as exc:
        print(f"ERROR: Failed to import core modules: {exc}", file=sys.stderr)
        print("Ensure all dependencies are installed: pip install -r requirements.txt", file=sys.stderr)
        return 1

    # Override log level if --debug
    log_level = "DEBUG" if args.debug else None

    try:
        orchestrator = DUOrchestrator(
            config_path=args.config,
            dashboard=args.dashboard,
            calibration_path=args.calibration,
        )
    except Exception as exc:
        print(f"ERROR: Failed to initialize orchestrator: {exc}", file=sys.stderr)
        return 1

    # Apply --no-llm override
    if args.no_llm:
        orchestrator.llm_strategist = None
        orchestrator.logger.info("LLM strategist disabled via --no-llm flag")

    # Override log level post-init if requested
    if log_level:
        orchestrator.logger.setLevel(getattr(logging, log_level))
        for handler in orchestrator.logger.handlers:
            handler.setLevel(getattr(logging, log_level))
        orchestrator.logger.info("Debug logging enabled")

    # Run
    try:
        orchestrator.start()
    except KeyboardInterrupt:
        orchestrator.logger.info("Interrupted by user")
    except Exception as exc:
        orchestrator.logger.critical("Fatal error: %s", exc, exc_info=True)
        return 1
    finally:
        orchestrator.stop()

    return 0


# ---------------------------------------------------------------------------
# Script entry
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    sys.exit(main())
