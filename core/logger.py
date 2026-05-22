"""
Structured logging setup for Dragon Universe AI Automation System.

Provides file + console logging with timestamps, log levels, and module names.
Creates a new log file for each session in a configurable log directory.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
_DEFAULT_LOG_DIR: str = "logs"
_DEFAULT_LOG_LEVEL: str = "INFO"
_DEFAULT_MAX_FILES: int = 10

_LOG_FORMAT: str = "%(asctime)s | %(levelname)-7s | %(name)-15s | %(message)s"
_DATE_FORMAT: str = "%Y-%m-%d %H:%M:%S"


# ---------------------------------------------------------------------------
# Logger setup
# ---------------------------------------------------------------------------
def setup_logging(
    log_dir: str = _DEFAULT_LOG_DIR,
    level: str = _DEFAULT_LOG_LEVEL,
    max_log_files: int = _DEFAULT_MAX_FILES,
    console: bool = True,
) -> logging.Logger:
    """Configure structured logging for the DU AI Automation System.

    Creates a log directory if it doesn't exist, sets up a rotating file
    handler for the current session, and optionally a console handler.

    Args:
        log_dir: Directory for log files.
        level: Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL).
        max_log_files: Maximum number of session log files to keep.
        console: Whether to also log to stdout.

    Returns:
        The root logger for the application.
    """
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    # Create a unique log filename per session
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = log_path / f"du_bot_{timestamp}.log"

    # Determine numeric log level
    numeric_level = getattr(logging, level.upper(), logging.INFO)

    # Create formatter
    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)

    # Root logger for our application
    logger = logging.getLogger("du_bot")
    logger.setLevel(numeric_level)

    # Avoid duplicate handlers if called multiple times
    if logger.handlers:
        logger.handlers.clear()

    # File handler — session-based log file
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # Console handler
    if console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(numeric_level)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    # Clean up old log files
    _cleanup_old_logs(log_path, max_log_files)

    logger.info("Logging initialized — level=%s, file=%s", level, log_file)
    return logger


def _cleanup_old_logs(log_dir: Path, max_files: int) -> None:
    """Remove oldest log files if the count exceeds max_files.

    Args:
        log_dir: Directory containing log files.
        max_files: Maximum number of log files to retain.
    """
    try:
        log_files = sorted(
            log_dir.glob("du_bot_*.log"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old_file in log_files[max_files:]:
            try:
                old_file.unlink()
            except OSError:
                pass
    except Exception:
        pass


def get_logger(name: str) -> logging.Logger:
    """Get a child logger under the ``du_bot`` namespace.

    Args:
        name: Sub-module name (e.g., ``input.controller``).

    Returns:
        A configured logger instance.
    """
    return logging.getLogger(f"du_bot.{name}")
