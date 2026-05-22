"""
Core module for Dragon Universe AI Automation System.

Provides the main orchestrator, configuration management, and logging
infrastructure that ties together all other modules.
"""

from core.config import Config, DEFAULT_CONFIG
from core.logger import get_logger, setup_logging
from core.orchestrator import DUOrchestrator
from core.plugin_system import Plugin, PluginManager
from core.telemetry import Telemetry

__all__ = [
    "Config",
    "DEFAULT_CONFIG",
    "DUOrchestrator",
    "Plugin",
    "PluginManager",
    "Telemetry",
    "get_logger",
    "setup_logging",
]
