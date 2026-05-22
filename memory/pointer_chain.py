"""
pointer_chain.py — Multi-level pointer chains for Dragon Universe AI Bot V3.

BYOND/Dream Seeker stores game state through nested pointer structures.
This module defines *pointer chains* (base_address -> offset1 -> offset2 -> ... -> value)
and a resolver that walks them to extract typed game data from process memory.

Typical chain for DU health::
    dreamseeker.exe+0x0 -> [0x10] -> [0x28] -> [0x30] -> +0x0 = health_current

Example::
    chain = DEFAULT_CHAINS["health_current"]
    value = chain.read(scanner)   # int or None
"""

from __future__ import annotations

import json
import logging
import os
import struct
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

# Avoid circular import at runtime — we only need type hints
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from memory.process_scanner import ProcessScanner

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Value type helpers
# ---------------------------------------------------------------------------

_READ_FUNCS: dict[str, str] = {
    "int8": "read_int8",
    "uint8": "read_uint8",
    "int16": "read_int16",
    "uint16": "read_uint16",
    "int32": "read_int32",
    "uint32": "read_uint32",
    "int64": "read_int64",
    "uint64": "read_uint64",
    "float": "read_float",
    "double": "read_double",
    "bool": "read_bool",
    "pointer": "read_pointer",
    "string": "read_string",
    "wstring": "read_wstring",
}

_VALUE_SIZES: dict[str, int] = {
    "int8": 1,
    "uint8": 1,
    "int16": 2,
    "uint16": 2,
    "int32": 4,
    "uint32": 4,
    "int64": 8,
    "uint64": 8,
    "float": 4,
    "double": 8,
    "bool": 1,
    "pointer": 0,  # determined at runtime by architecture
    "string": 0,  # variable
    "wstring": 0,  # variable
}


# ---------------------------------------------------------------------------
# PointerChain dataclass
# ---------------------------------------------------------------------------


@dataclass
class PointerChain:
    """Defines a multi-level pointer chain to a memory value.

    A pointer chain describes how to reach a specific game value from a known
    base module.  The chain is walked by repeatedly dereferencing pointers and
    adding offsets until the final address is reached.

    Attributes:
        name: Short machine-friendly identifier (e.g. ``"health_current"``).
        description: Human-readable description.
        base_module: Name of the module (e.g. ``"dreamseeker.exe"``).
        base_offset: Static offset from the module's base load address.
        offsets: Ordered list of offsets.  All *except the last* are treated
            as pointer dereferences; the last is added to the final address.
        value_type: Type string — one of ``"int32"``, ``"int64"``, ``"float"``,
            ``"double"``, ``"string"``, ``"bool"``, ``"pointer"``, etc.
        value_size: Extra parameter for string reads (max length) or array
            element size.  Defaults to 4.
        enabled: If ``False``, the chain is skipped during bulk resolution.
        last_good_address: Cached final address from last successful resolve.
        last_good_time: Timestamp of last successful resolve.
        fail_count: Consecutive resolution failures (for health monitoring).
    """

    name: str
    description: str
    base_module: str
    base_offset: int
    offsets: list[int]
    value_type: str
    value_size: int = 4
    enabled: bool = True
    last_good_address: int | None = field(default=None, repr=False)
    last_good_time: float = field(default=0.0, repr=False)
    fail_count: int = field(default=0, repr=False)

    # ── Validation ──

    def __post_init__(self) -> None:
        if self.value_type not in _READ_FUNCS:
            known = ", ".join(sorted(_READ_FUNCS.keys()))
            raise ValueError(
                f"PointerChain '{self.name}': unknown value_type "
                f"'{self.value_type}'. Known: {known}"
            )
        if not isinstance(self.offsets, list):
            object.__setattr__(self, "offsets", list(self.offsets))

    # ── Core resolution ──

    def resolve(self, process: ProcessScanner) -> int | None:
        """Walk the pointer chain and return the **final memory address**.

        The algorithm::
            addr = module_base + base_offset
            for each offset in offsets[:-1]:
                addr = read_pointer(addr + offset)
            final = addr + offsets[-1]   (last offset is added, not dereferenced)

        Args:
            process: An attached :class:`ProcessScanner`.

        Returns:
            The final absolute memory address, or ``None`` if the chain
            is disabled, the module is missing, or any dereference fails.
        """
        if not self.enabled:
            return None

        # Get module base address
        module_base = process.get_module_base(self.base_module)
        if module_base is None:
            self.fail_count += 1
            logger.debug(
                "Chain '%s': module '%s' not found", self.name, self.base_module
            )
            return None

        base_address = module_base + self.base_offset

        # Walk offsets
        addr = base_address
        if not self.offsets:
            final = addr
        else:
            for off in self.offsets[:-1]:
                next_addr = process.read_pointer(addr + off)
                if next_addr is None or next_addr == 0:
                    self.fail_count += 1
                    logger.debug(
                        "Chain '%s' broke at dereference: "
                        "0x%X + 0x%X => 0x%X",
                        self.name,
                        addr,
                        off,
                        next_addr or 0,
                    )
                    return None
                addr = next_addr
            final = addr + self.offsets[-1]

        self.last_good_address = final
        self.last_good_time = logging.time if hasattr(logging, "time") else 0.0
        self.fail_count = 0
        logger.debug("Chain '%s' resolved to 0x%X", self.name, final)
        return final

    def read(self, process: ProcessScanner) -> Any:
        """Resolve the chain and read the typed value.

        Args:
            process: An attached :class:`ProcessScanner`.

        Returns:
            The typed value (``int``, ``float``, ``str``, ``bool``, etc.),
            or ``None`` on failure.
        """
        final_addr = self.resolve(process)
        if final_addr is None:
            return None

        read_method_name = _READ_FUNCS.get(self.value_type)
        if read_method_name is None:
            logger.error("Chain '%s': no read method for type '%s'", self.name, self.value_type)
            return None

        read_method: Callable[..., Any] = getattr(process, read_method_name)

        try:
            if self.value_type in ("string", "wstring"):
                max_len = self.value_size if self.value_size > 0 else 256
                result = read_method(final_addr, max_len)
            elif self.value_type == "pointer":
                result = read_method(final_addr)
            else:
                result = read_method(final_addr)
        except Exception as exc:
            logger.debug("Chain '%s' read failed at 0x%X: %s", self.name, final_addr, exc)
            self.fail_count += 1
            return None

        if result is None:
            self.fail_count += 1
        else:
            self.fail_count = 0
        return result

    def read_safe(self, process: ProcessScanner, default: Any = None) -> Any:
        """Like :meth:`read` but returns *default* instead of ``None``."""
        result = self.read(process)
        return default if result is None else result

    def is_valid(self, process: ProcessScanner) -> bool:
        """Return ``True`` if the chain resolves to a readable address."""
        final_addr = self.resolve(process)
        if final_addr is None:
            return False
        return process.is_valid_address(final_addr)

    def get_expected_size(self, process: ProcessScanner) -> int:
        """Return the expected byte size for this chain's value type."""
        if self.value_type == "pointer":
            return process.pointer_size
        return _VALUE_SIZES.get(self.value_type, self.value_size)

    # ── Serialization ──

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-friendly dict."""
        return {
            "name": self.name,
            "description": self.description,
            "base_module": self.base_module,
            "base_offset": self.base_offset,
            "offsets": self.offsets,
            "value_type": self.value_type,
            "value_size": self.value_size,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PointerChain:
        """Deserialize from a dict (e.g. loaded JSON calibration)."""
        # Filter to only known fields
        known = {f.name for f in cls.__dataclass_fields__.values()}
        kwargs = {k: v for k, v in data.items() if k in known}
        return cls(**kwargs)

    def copy(self) -> PointerChain:
        """Return an independent copy of this chain."""
        return deepcopy(self)

    def __repr__(self) -> str:
        offs = " -> ".join(f"0x{o:X}" for o in self.offsets)
        return (
            f"PointerChain({self.name!r}, type={self.value_type}, "
            f"{self.base_module}+0x{self.base_offset:X} -> [{offs}])"
        )

    def __hash__(self) -> int:
        return hash((self.name, self.base_module, self.base_offset, tuple(self.offsets)))


# ---------------------------------------------------------------------------
# ChainResolver — manage many chains
# ---------------------------------------------------------------------------


class ChainResolver:
    """Manages and resolves a collection of :class:`PointerChain` objects.

    This is the primary interface for reading game state — register chains
    once, then call :meth:`resolve_all` each frame to get a snapshot of
    every tracked value.

    Example::
        resolver = ChainResolver(scanner)
        for chain in DEFAULT_CHAINS.values():
            resolver.register(chain)
        state = resolver.resolve_all()
    """

    def __init__(self, process: ProcessScanner) -> None:
        self.process = process
        self.chains: dict[str, PointerChain] = {}
        self._stats: dict[str, dict[str, Any]] = {}
        self._resolve_hooks: list[Callable[[str, Any], None]] = []
        logger.info("ChainResolver created (process=%s)", process)

    # ── Registration ──

    def register(self, chain: PointerChain) -> None:
        """Register a :class:`PointerChain` under its ``name``."""
        self.chains[chain.name] = chain
        self._stats.setdefault(chain.name, {"reads": 0, "fails": 0, "last_value": None})
        logger.debug("Registered chain '%s' (%s)", chain.name, chain.description)

    def register_many(self, chains: dict[str, PointerChain] | list[PointerChain]) -> None:
        """Bulk-register chains from a dict or list."""
        if isinstance(chains, dict):
            for ch in chains.values():
                self.register(ch)
        else:
            for ch in chains:
                self.register(ch)

    def unregister(self, name: str) -> PointerChain | None:
        """Remove a chain by name.  Returns the removed chain or ``None``."""
        return self.chains.pop(name, None)

    def get(self, name: str) -> PointerChain | None:
        """Return the registered chain by name."""
        return self.chains.get(name)

    def has(self, name: str) -> bool:
        """Check if a chain is registered."""
        return name in self.chains

    # ── Resolution ──

    def resolve(self, name: str) -> Any:
        """Resolve a single chain by name and return its value.

        Returns:
            The typed value, or ``None`` if the chain is unknown / failed.
        """
        chain = self.chains.get(name)
        if chain is None:
            logger.warning("resolve: unknown chain '%s'", name)
            return None
        value = chain.read(self.process)
        self._update_stats(name, value)
        return value

    def resolve_all(self) -> dict[str, Any]:
        """Resolve **all** registered chains and return their values.

        Returns:
            Dict mapping chain name -> value (or ``None`` on failure).
        """
        results: dict[str, Any] = {}
        for name, chain in self.chains.items():
            value = chain.read(self.process)
            results[name] = value
            self._update_stats(name, value)
        return results

    def resolve_batch(self, names: list[str]) -> dict[str, Any]:
        """Resolve a subset of chains by name."""
        return {n: self.resolve(n) for n in names}

    def resolve_group(self, prefix: str) -> dict[str, Any]:
        """Resolve all chains whose name starts with *prefix*."""
        return {n: self.resolve(n) for n in self.chains if n.startswith(prefix)}

    def validate_chains(self) -> dict[str, bool]:
        """Check which chains are currently valid (resolve to readable memory).

        Returns:
            Dict mapping chain name -> ``True``/``False``.
        """
        return {name: chain.is_valid(self.process) for name, chain in self.chains.items()}

    def validate_group(self, names: list[str]) -> dict[str, bool]:
        """Validate a specific group of chains."""
        return {n: self.chains[n].is_valid(self.process) for n in names if n in self.chains}

    # ── Statistics ──

    def _update_stats(self, name: str, value: Any) -> None:
        st = self._stats.setdefault(name, {"reads": 0, "fails": 0, "last_value": None})
        st["reads"] += 1
        if value is None:
            st["fails"] += 1
        else:
            st["last_value"] = value

    def get_stats(self) -> dict[str, dict[str, Any]]:
        """Return per-chain read statistics."""
        return deepcopy(self._stats)

    def get_failure_rates(self) -> dict[str, float]:
        """Return failure rate (0.0–1.0) per chain."""
        rates: dict[str, float] = {}
        for name, st in self._stats.items():
            reads = st.get("reads", 0)
            rates[name] = st.get("fails", 0) / reads if reads > 0 else 0.0
        return rates

    def reset_stats(self) -> None:
        """Clear all accumulated statistics."""
        self._stats.clear()
        logger.debug("ChainResolver stats reset")

    # ── Hooks ──

    def add_resolve_hook(self, hook: Callable[[str, Any], None]) -> None:
        """Add a callback fired after every successful chain resolution.

        Signature: ``hook(chain_name, value) -> None``
        """
        self._resolve_hooks.append(hook)

    def remove_resolve_hook(self, hook: Callable[[str, Any], None]) -> None:
        """Remove a previously added hook."""
        if hook in self._resolve_hooks:
            self._resolve_hooks.remove(hook)

    # ── Persistence ──

    def save_to_json(self, path: str) -> None:
        """Save all registered chains to a JSON file."""
        data = {name: chain.to_dict() for name, chain in self.chains.items()}
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        logger.info("Saved %d chains to %s", len(data), path)

    def load_from_json(self, path: str) -> int:
        """Load chains from a JSON file, replacing any with the same name.

        Returns:
            Number of chains loaded.
        """
        if not os.path.isfile(path):
            logger.warning("Chain JSON not found: %s", path)
            return 0
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        count = 0
        for name, chain_dict in data.items():
            try:
                chain = PointerChain.from_dict(chain_dict)
                self.register(chain)
                count += 1
            except (ValueError, TypeError) as exc:
                logger.warning("Failed to load chain '%s': %s", name, exc)
        logger.info("Loaded %d chains from %s", count, path)
        return count

    # ── Introspection ──

    @property
    def count(self) -> int:
        """Number of registered chains."""
        return len(self.chains)

    @property
    def names(self) -> list[str]:
        """List of registered chain names."""
        return list(self.chains.keys())

    @property
    def enabled_chains(self) -> dict[str, PointerChain]:
        """Subset of chains that are currently enabled."""
        return {n: c for n, c in self.chains.items() if c.enabled}

    @property
    def disabled_chains(self) -> dict[str, PointerChain]:
        """Subset of chains that are currently disabled."""
        return {n: c for n, c in self.chains.items() if not c.enabled}

    def enable(self, name: str) -> None:
        """Enable a chain by name."""
        if name in self.chains:
            self.chains[name].enabled = True

    def disable(self, name: str) -> None:
        """Disable a chain by name."""
        if name in self.chains:
            self.chains[name].enabled = False

    def __repr__(self) -> str:
        return f"ChainResolver(chains={len(self.chains)}, process={self.process!r})"

    def __len__(self) -> int:
        return len(self.chains)

    def __contains__(self, name: str) -> bool:
        return name in self.chains

    def __getitem__(self, name: str) -> PointerChain:
        return self.chains[name]


# ---------------------------------------------------------------------------
# Pre-defined Dragon Universe pointer chains
# ---------------------------------------------------------------------------
#
# These offsets are ESTIMATES based on common BYOND/Dream Seeker memory
# layouts.  Real offsets differ per game version and session.  Use the
# calibration system (or tools/find_offsets.py) to discover actual values,
# then load them via ChainResolver.load_from_json().
# ---------------------------------------------------------------------------

DEFAULT_CHAINS: dict[str, PointerChain] = {
    # ---- Health / Ki -------------------------------------------------------
    "health_current": PointerChain(
        name="health_current",
        description="Player current health",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x30, 0x0],
        value_type="int32",
    ),
    "health_max": PointerChain(
        name="health_max",
        description="Player maximum health",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x30, 0x4],
        value_type="int32",
    ),
    "ki_current": PointerChain(
        name="ki_current",
        description="Player current ki / energy",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x38, 0x0],
        value_type="int32",
    ),
    "ki_max": PointerChain(
        name="ki_max",
        description="Player maximum ki",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x38, 0x4],
        value_type="int32",
    ),
    # ---- Battle Power / Tier -----------------------------------------------
    "bp": PointerChain(
        name="bp",
        description="Battle Power",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x40, 0x0],
        value_type="int64",
    ),
    "tier": PointerChain(
        name="tier",
        description="Power Tier (level)",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x48, 0x0],
        value_type="int32",
    ),
    # ---- Combat Stats ------------------------------------------------------
    "strength": PointerChain(
        name="strength",
        description="Strength stat",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x50, 0x0],
        value_type="int32",
    ),
    "durability": PointerChain(
        name="durability",
        description="Durability stat",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x50, 0x4],
        value_type="int32",
    ),
    "force": PointerChain(
        name="force",
        description="Force stat",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x50, 0x8],
        value_type="int32",
    ),
    "resistance": PointerChain(
        name="resistance",
        description="Resistance stat",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x50, 0xC],
        value_type="int32",
    ),
    "speed": PointerChain(
        name="speed",
        description="Speed stat",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x50, 0x10],
        value_type="int32",
    ),
    "offense": PointerChain(
        name="offense",
        description="Offense stat",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x50, 0x14],
        value_type="int32",
    ),
    "defense": PointerChain(
        name="defense",
        description="Defense stat",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x50, 0x18],
        value_type="int32",
    ),
    # ---- Location ----------------------------------------------------------
    "location_x": PointerChain(
        name="location_x",
        description="X coordinate",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x60, 0x0],
        value_type="int32",
    ),
    "location_y": PointerChain(
        name="location_y",
        description="Y coordinate",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x60, 0x4],
        value_type="int32",
    ),
    "location_z": PointerChain(
        name="location_z",
        description="Z coordinate / layer",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x60, 0x8],
        value_type="int32",
    ),
    "area_name": PointerChain(
        name="area_name",
        description="Current area / zone name",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x68, 0x0],
        value_type="string",
        value_size=64,
    ),
    # ---- Identity / Transformation -----------------------------------------
    "race": PointerChain(
        name="race",
        description="Player race (Saiyan, Human, etc.)",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x70, 0x0],
        value_type="string",
        value_size=32,
    ),
    "transformation": PointerChain(
        name="transformation",
        description="Current transformation state",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x78, 0x0],
        value_type="string",
        value_size=32,
    ),
    # ---- State Flags -------------------------------------------------------
    "is_flying": PointerChain(
        name="is_flying",
        description="Whether the player is currently flying",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x80, 0x0],
        value_type="bool",
    ),
    "is_combat": PointerChain(
        name="is_combat",
        description="Whether the player is in combat",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x80, 0x1],
        value_type="bool",
    ),
    "is_ko": PointerChain(
        name="is_ko",
        description="Whether the player is knocked out",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x80, 0x2],
        value_type="bool",
    ),
    # ---- Target Info -------------------------------------------------------
    "target_name": PointerChain(
        name="target_name",
        description="Current target entity name",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x88, 0x0],
        value_type="string",
        value_size=32,
    ),
    "target_health_pct": PointerChain(
        name="target_health_pct",
        description="Target health percentage (0-100)",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x88, 0x20],
        value_type="int32",
    ),
    "target_distance": PointerChain(
        name="target_distance",
        description="Distance to current target",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x88, 0x24],
        value_type="float",
    ),
    # ---- Zenkai / Training -------------------------------------------------
    "zenkai_timer": PointerChain(
        name="zenkai_timer",
        description="Zenkai cooldown timer (seconds)",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x90, 0x0],
        value_type="int32",
    ),
    "training_multiplier": PointerChain(
        name="training_multiplier",
        description="Current training BP multiplier",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x90, 0x4],
        value_type="float",
    ),
    # ---- Inventory / Resources ---------------------------------------------
    "zenni": PointerChain(
        name="zenni",
        description="Current zenni (money)",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x98, 0x0],
        value_type="int32",
    ),
    "resource_tokens": PointerChain(
        name="resource_tokens",
        description="Special resource tokens",
        base_module="dreamseeker.exe",
        base_offset=0x0,
        offsets=[0x10, 0x28, 0x98, 0x4],
        value_type="int32",
    ),
}

# Aliases for common chain groups
PLAYER_STAT_CHAINS = [
    "health_current", "health_max", "ki_current", "ki_max",
    "bp", "tier", "strength", "durability", "force",
    "resistance", "speed", "offense", "defense",
]
LOCATION_CHAINS = ["location_x", "location_y", "location_z", "area_name"]
IDENTITY_CHAINS = ["race", "transformation"]
STATE_CHAINS = ["is_flying", "is_combat", "is_ko"]
TARGET_CHAINS = ["target_name", "target_health_pct", "target_distance"]
RESOURCE_CHAINS = ["zenni", "resource_tokens"]
ZENKAI_CHAINS = ["zenkai_timer", "training_multiplier"]

ALL_CHAIN_GROUPS: dict[str, list[str]] = {
    "player": PLAYER_STAT_CHAINS,
    "location": LOCATION_CHAINS,
    "identity": IDENTITY_CHAINS,
    "state": STATE_CHAINS,
    "target": TARGET_CHAINS,
    "resources": RESOURCE_CHAINS,
    "zenkai": ZENKAI_CHAINS,
}


def create_resolver_with_defaults(process: ProcessScanner) -> ChainResolver:
    """Convenience factory: create a ChainResolver and register all DEFAULT_CHAINS.

    Args:
        process: An attached ProcessScanner.

    Returns:
        A ChainResolver with all Dragon Universe default chains registered.
    """
    resolver = ChainResolver(process)
    resolver.register_many(DEFAULT_CHAINS)
    logger.info("Default resolver created with %d chains", resolver.count)
    return resolver
