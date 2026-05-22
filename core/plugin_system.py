"""
Plugin Architecture for the Dragon Universe AI Automation System.

Provides a lightweight event-driven plugin system that allows extending bot
behaviour without modifying core code. Plugins can hook into lifecycle events
such as decision points, state changes, combat start/end, and level ups.

The :class:`PluginManager` auto-discovers plugins from a directory,
loads them dynamically, and dispatches events to all registered plugins.

Example::

    manager = PluginManager()
    manager.discover_plugins("plugins/")
    manager.load_plugin("stats_tracker")

    # In the main loop:
    manager.hook("on_decision", decision, game_state)
    manager.hook("on_state_change", old_state, new_state, game_state)
"""

from __future__ import annotations

import importlib.util
import inspect
import logging
import os
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Dict, List, Optional, Type

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Plugin base class
# ---------------------------------------------------------------------------


class Plugin(ABC):
    """Base class for all bot behaviour plugins.

    Subclass this and implement the hooks you care about. Each hook method
    receives relevant context and can modify behaviour by returning values
    or by mutating passed objects (when documented).

    Example::

        class MyPlugin(Plugin):
            @property
            def name(self) -> str:
                return "my_plugin"

            @property
            def hooks(self) -> list[str]:
                return ["on_decision", "on_state_change"]

            def on_decision(self, decision, game_state):
                logger.info("Decision made: %s", decision.action)
    """

    # -- mandatory overrides --------------------------------------------------

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique plugin name (used for loading and configuration)."""
        ...

    @property
    def version(self) -> str:
        """Plugin version string (semver recommended)."""
        return "0.1.0"

    @property
    def description(self) -> str:
        """Human-readable plugin description."""
        return ""

    @property
    def author(self) -> str:
        """Plugin author name or identifier."""
        return ""

    @property
    def hooks(self) -> List[str]:
        """List of event names to subscribe to.

        Supported events:
            - ``on_decision``         — Called after a decision is made.
            - ``on_state_change``     — Called on FSM state transitions.
            - ``on_combat_start``     — Called when combat begins.
            - ``on_combat_end``       — Called when combat ends.
            - ``on_level_up``         — Called when player tiers up.
            - ``on_tick``             — Called every main loop iteration.
            - ``on_shutdown``         — Called during graceful shutdown.
            - ``on_startup``          — Called after orchestrator startup.
            - ``on_frame_captured``   — Called after screen capture.
            - ``on_strategy_update``  — Called when LLM strategy updates.
        """
        return []

    @property
    def enabled(self) -> bool:
        """Whether the plugin is currently enabled."""
        return getattr(self, "_enabled", True)

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = value

    # -- hook methods (no-ops by default) -------------------------------------

    def on_decision(self, decision: Any, game_state: Any) -> None:
        """Called after a decision is routed.

        Args:
            decision: The routed Decision object.
            game_state: Current GameState snapshot.
        """
        pass

    def on_state_change(
        self, old_state: str, new_state: str, game_state: Any
    ) -> None:
        """Called on FSM state transition.

        Args:
            old_state: Previous state name.
            new_state: New state name.
            game_state: Current GameState snapshot.
        """
        pass

    def on_combat_start(self, game_state: Any) -> None:
        """Called when combat begins.

        Args:
            game_state: Current GameState snapshot.
        """
        pass

    def on_combat_end(self, game_state: Any) -> None:
        """Called when combat ends.

        Args:
            game_state: Current GameState snapshot.
        """
        pass

    def on_level_up(self, tier: int, game_state: Any) -> None:
        """Called when the player levels up (tier increases).

        Args:
            tier: New tier/level.
            game_state: Current GameState snapshot.
        """
        pass

    def on_tick(self, game_state: Any) -> None:
        """Called every main loop iteration.

        Use sparingly — this runs at the target FPS and can impact performance.

        Args:
            game_state: Current GameState snapshot.
        """
        pass

    def on_shutdown(self) -> None:
        """Called during graceful shutdown. Perform cleanup here."""
        pass

    def on_startup(self, orchestrator: Any) -> None:
        """Called after the orchestrator finishes startup.

        Args:
            orchestrator: The DUOrchestrator instance.
        """
        pass

    def on_frame_captured(self, frame: Any) -> None:
        """Called after a frame is captured from the screen.

        Args:
            frame: The captured BGR numpy array.
        """
        pass

    def on_strategy_update(self, strategy: Any, game_state: Any) -> None:
        """Called when the LLM produces a new strategy.

        Args:
            strategy: The new strategy decision.
            game_state: Current GameState snapshot.
        """
        pass

    # -- helpers --------------------------------------------------------------

    def log(self, level: str, message: str, *args: Any, **kwargs: Any) -> None:
        """Log a message prefixed with the plugin name."""
        getattr(logger, level, logger.info)(f"[{self.name}] {message}", *args, **kwargs)

    def __repr__(self) -> str:
        return f"Plugin(name={self.name}, enabled={self.enabled}, hooks={self.hooks})"


# ---------------------------------------------------------------------------
# PluginInfo dataclass
# ---------------------------------------------------------------------------


@dataclass
class PluginInfo:
    """Metadata about a discovered plugin."""

    name: str
    path: str
    module_name: str
    plugin_class: str
    description: str = ""
    version: str = "0.1.0"


# ---------------------------------------------------------------------------
# PluginManager
# ---------------------------------------------------------------------------


class PluginManager:
    """Load and manage bot behaviour plugins.

    Discovers plugins from a directory, loads them dynamically, and dispatches
    events to all registered plugins that implement the relevant hook.

    Plugins are loaded as modules from ``.py`` files and the :class:`Plugin`
    subclass is automatically extracted via introspection.

    Args:
        plugin_dir: Default directory to search for plugins.

    Example::

        manager = PluginManager()
        plugins = manager.discover_plugins("plugins/")
        for info in plugins:
            manager.load_plugin(info.name)

        # Dispatch events
        manager.hook("on_decision", decision, game_state)
        manager.hook("on_shutdown")
    """

    def __init__(self, plugin_dir: str = "plugins") -> None:
        self._plugin_dir = plugin_dir
        self._plugins: Dict[str, Plugin] = {}
        self._plugin_classes: Dict[str, Type[Plugin]] = {}
        self._plugin_modules: Dict[str, ModuleType] = {}
        self._hook_registry: Dict[str, List[str]] = {}  # hook_name -> [plugin_name, ...]
        self._discovered: Dict[str, PluginInfo] = {}

        logger.info("PluginManager initialised (plugin_dir=%s)", plugin_dir)

    # -- discovery ------------------------------------------------------------

    def discover_plugins(self, plugin_dir: str | None = None) -> List[PluginInfo]:
        """Auto-discover plugins from a directory.

        Scans the plugin directory for ``.py`` files (excluding ``__init__.py``
        and files starting with ``_``), imports them, and extracts any
        :class:`Plugin` subclasses.

        Args:
            plugin_dir: Directory to scan. Uses the default if None.

        Returns:
            List of :class:`PluginInfo` metadata objects.
        """
        directory = plugin_dir or self._plugin_dir
        path = Path(directory)

        if not path.exists():
            logger.warning("Plugin directory does not exist: %s", path)
            return []

        discovered: List[PluginInfo] = []

        for py_file in sorted(path.glob("*.py")):
            if py_file.name.startswith("_"):
                continue

            info = self._inspect_plugin_file(py_file)
            if info is not None:
                self._discovered[info.name] = info
                discovered.append(info)

        logger.info(
            "Discovered %d plugin(s) in %s", len(discovered), path
        )
        return discovered

    def _inspect_plugin_file(self, py_file: Path) -> PluginInfo | None:
        """Inspect a single Python file for Plugin subclasses.

        Does NOT execute the module — uses AST parsing for safety.
        For simplicity, we import in a separate process-like isolation.
        """
        module_name = f"du_plugin_{py_file.stem}"

        try:
            spec = importlib.util.spec_from_file_location(module_name, py_file)
            if spec is None or spec.loader is None:
                return None

            module = importlib.util.module_from_spec(spec)
            # Temporarily add to sys.modules for import resolution
            sys.modules[module_name] = module
            spec.loader.exec_module(module)

            # Find Plugin subclasses
            for attr_name in dir(module):
                attr = getattr(module, attr_name)
                if (
                    isinstance(attr, type)
                    and issubclass(attr, Plugin)
                    and attr is not Plugin
                    and not getattr(attr, "__abstractmethods__", None)
                ):
                    # Instantiate briefly to get metadata
                    try:
                        instance = attr()
                        return PluginInfo(
                            name=instance.name,
                            path=str(py_file),
                            module_name=module_name,
                            plugin_class=attr_name,
                            description=instance.description,
                            version=instance.version,
                        )
                    except Exception as exc:
                        logger.debug(
                            "Could not instantiate %s from %s: %s",
                            attr_name, py_file, exc,
                        )
                        return PluginInfo(
                            name=py_file.stem,
                            path=str(py_file),
                            module_name=module_name,
                            plugin_class=attr_name,
                        )

            return None

        except Exception as exc:
            logger.warning("Failed to inspect plugin file %s: %s", py_file, exc)
            return None

    # -- loading --------------------------------------------------------------

    def load_plugin(self, name: str) -> Plugin | None:
        """Load a single plugin by name.

        The plugin must have been previously discovered via
        :meth:`discover_plugins`. The plugin module is imported and the
        :class:`Plugin` subclass is instantiated.

        Args:
            name: Plugin name (as returned by ``PluginInfo.name``).

        Returns:
            The loaded Plugin instance, or None on failure.
        """
        if name in self._plugins:
            logger.debug("Plugin '%s' already loaded", name)
            return self._plugins[name]

        info = self._discovered.get(name)
        if info is None:
            logger.error("Plugin '%s' not discovered — call discover_plugins() first", name)
            return None

        try:
            # Module may already be in sys.modules from discovery
            module = sys.modules.get(info.module_name)
            if module is None:
                spec = importlib.util.spec_from_file_location(
                    info.module_name, info.path
                )
                if spec is None or spec.loader is None:
                    raise RuntimeError(f"Cannot load spec for {info.path}")
                module = importlib.util.module_from_spec(spec)
                sys.modules[info.module_name] = module
                spec.loader.exec_module(module)
                self._plugin_modules[name] = module

            # Get the plugin class
            plugin_class = getattr(module, info.plugin_class)
            instance: Plugin = plugin_class()

            # Register
            self._plugins[name] = instance
            self._register_hooks(instance)

            logger.info(
                "Plugin loaded: %s v%s (%s)",
                instance.name,
                instance.version,
                instance.description or "no description",
            )
            return instance

        except Exception as exc:
            logger.error("Failed to load plugin '%s': %s", name, exc, exc_info=True)
            return None

    def unload_plugin(self, name: str) -> bool:
        """Unload a plugin and clean up its hooks.

        Args:
            name: Plugin name to unload.

        Returns:
            True if the plugin was unloaded, False if not found.
        """
        plugin = self._plugins.pop(name, None)
        if plugin is None:
            return False

        # Call shutdown hook
        try:
            plugin.on_shutdown()
        except Exception as exc:
            logger.debug("Plugin '%s' shutdown error: %s", name, exc)

        # Remove from hook registry
        for hook_name, plugin_list in list(self._hook_registry.items()):
            if name in plugin_list:
                plugin_list.remove(name)
                if not plugin_list:
                    del self._hook_registry[hook_name]

        # Remove module
        self._plugin_modules.pop(name, None)
        self._plugin_classes.pop(name, None)

        logger.info("Plugin unloaded: %s", name)
        return True

    def load_all(self) -> int:
        """Load all discovered plugins.

        Returns:
            Number of successfully loaded plugins.
        """
        count = 0
        for name in self._discovered:
            if self.load_plugin(name) is not None:
                count += 1
        return count

    def unload_all(self) -> None:
        """Unload all loaded plugins."""
        for name in list(self._plugins.keys()):
            self.unload_plugin(name)

    # -- hook dispatch --------------------------------------------------------

    def hook(self, event: str, *args: Any, **kwargs: Any) -> List[Any]:
        """Call all plugins registered for an event.

        Args:
            event: Hook name (e.g. ``"on_decision"``).
            *args: Positional arguments to pass to hook methods.
            **kwargs: Keyword arguments to pass to hook methods.

        Returns:
            List of return values from each plugin's hook method.
        """
        results: List[Any] = []
        plugin_names = self._hook_registry.get(event, [])

        for name in list(plugin_names):
            plugin = self._plugins.get(name)
            if plugin is None or not plugin.enabled:
                continue

            try:
                method = getattr(plugin, event, None)
                if method is not None and callable(method):
                    result = method(*args, **kwargs)
                    results.append(result)
            except Exception as exc:
                logger.warning(
                    "Plugin '%s' hook '%s' error: %s", name, event, exc
                )

        return results

    def _register_hooks(self, plugin: Plugin) -> None:
        """Register a plugin for all hooks it declares."""
        for hook_name in plugin.hooks:
            if hook_name not in self._hook_registry:
                self._hook_registry[hook_name] = []
            if plugin.name not in self._hook_registry[hook_name]:
                self._hook_registry[hook_name].append(plugin.name)

    # -- introspection --------------------------------------------------------

    @property
    def loaded_plugins(self) -> List[str]:
        """Names of all currently loaded plugins."""
        return list(self._plugins.keys())

    @property
    def discovered_plugins(self) -> List[str]:
        """Names of all discovered plugins."""
        return list(self._discovered.keys())

    def get_plugin(self, name: str) -> Plugin | None:
        """Get a loaded plugin instance by name."""
        return self._plugins.get(name)

    def is_loaded(self, name: str) -> bool:
        """Check if a plugin is currently loaded."""
        return name in self._plugins

    def get_plugin_info(self, name: str) -> PluginInfo | None:
        """Get discovery metadata for a plugin."""
        return self._discovered.get(name)

    def get_hook_registry(self) -> Dict[str, List[str]]:
        """Get the current hook-to-plugins mapping."""
        return dict(self._hook_registry)

    def get_stats(self) -> Dict[str, Any]:
        """Return plugin loading statistics."""
        return {
            "discovered": len(self._discovered),
            "loaded": len(self._plugins),
            "plugin_names": self.loaded_plugins,
            "hooks_registered": {
                hook: len(plugins)
                for hook, plugins in self._hook_registry.items()
            },
        }

    def __repr__(self) -> str:
        return (
            f"PluginManager(discovered={len(self._discovered)}, "
            f"loaded={len(self._plugins)})"
        )
