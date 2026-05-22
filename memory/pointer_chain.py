"""
Pointer chain resolution for BYOND memory structures.

Provides a high-level interface for defining and resolving multi-level
pointer chains commonly found in BYOND/Dream Seeker games.

Example::

    chain = PointerChain(
        module="dreamseeker.exe",
        base_offset=0x1A3B40,
        offsets=[0x10, 0x28, 0x30, 0x0],
        value_type="int32",
    )
    resolver = ChainResolver(scanner)
    value = resolver.resolve(chain)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from memory.process_scanner import ProcessScanner


# ---------------------------------------------------------------------------
# Pointer chain data class
# ---------------------------------------------------------------------------

@dataclass
class PointerChain:
    """A pointer chain definition.

    Describes how to traverse from a module base address through a
    series of pointer dereferences + offsets to reach a final value.
    """

    module: str
    base: int
    offsets: List[int]
    type: str = "int32"
    name: str = ""
    description: str = ""

    def __repr__(self) -> str:
        chain_str = " -> ".join(f"0x{o:X}" for o in self.offsets)
        return f"PointerChain({self.module}+0x{self.base:X} -> {chain_str})"

    def to_dict(self) -> dict:
        """Serialize to a dictionary."""
        return {
            "module": self.module,
            "base": self.base,
            "offsets": self.offsets,
            "type": self.type,
        }

    @classmethod
    def from_dict(cls, data: dict, name: str = "") -> "PointerChain":
        """Deserialize from a dictionary."""
        return cls(
            module=data.get("module", ""),
            base=data.get("base", 0),
            offsets=data.get("offsets", []),
            type=data.get("type", "int32"),
            name=name,
            description=data.get("description", ""),
        )


# ---------------------------------------------------------------------------
# Chain resolver
# ---------------------------------------------------------------------------

class ChainResolver:
    """Resolves pointer chains against a live process.

    Takes a :class:`PointerChain` definition and a :class:`ProcessScanner`,
    and follows the chain to read the final value.
    """

    def __init__(self, scanner: ProcessScanner) -> None:
        self.scanner = scanner

    def resolve(
        self, chain: PointerChain
    ) -> Tuple[bool, Optional[Union[int, float, str]], Optional[int]]:
        """Resolve a pointer chain and read the final value.

        Args:
            chain: The pointer chain to resolve.

        Returns:
            A tuple of ``(success, value, final_address)``.
        """
        if not self.scanner.is_open:
            return False, None, None

        # Get module base address
        module_base = self.scanner.get_module_base(chain.module)
        if module_base is None:
            return False, None, None

        current_address = module_base + chain.base

        # Follow offsets
        for i, offset in enumerate(chain.offsets):
            ptr = self.scanner.read_pointer(current_address)
            if ptr is None:
                return False, None, None
            current_address = ptr + offset

        # Read final value
        value = self.scanner.read_value(current_address, chain.type)
        return value is not None, value, current_address

    def resolve_address(self, chain: PointerChain) -> Optional[int]:
        """Resolve only the final address (without reading the value).

        Args:
            chain: The pointer chain to resolve.

        Returns:
            The final memory address, or ``None`` if resolution failed.
        """
        if not self.scanner.is_open:
            return None

        module_base = self.scanner.get_module_base(chain.module)
        if module_base is None:
            return None

        current_address = module_base + chain.base

        for offset in chain.offsets:
            ptr = self.scanner.read_pointer(current_address)
            if ptr is None:
                return None
            current_address = ptr + offset

        return current_address

    def resolve_batch(
        self, chains: List[PointerChain]
    ) -> List[Tuple[bool, Optional[Union[int, float, str]], Optional[int]]]:
        """Resolve multiple chains at once.

        Args:
            chains: List of pointer chains to resolve.

        Returns:
            List of ``(success, value, final_address)`` tuples.
        """
        return [self.resolve(chain) for chain in chains]

    def test_chain(self, chain: PointerChain, expected_value: Any) -> bool:
        """Test whether a chain resolves to an expected value.

        Args:
            chain: The pointer chain to test.
            expected_value: The expected value at the final address.

        Returns:
            ``True`` if the chain resolves and matches.
        """
        success, value, _ = self.resolve(chain)
        if not success or value is None:
            return False
        return value == expected_value

    def is_valid(self, chain: PointerChain) -> bool:
        """Quick check: can the chain be resolved at all?

        Args:
            chain: The pointer chain to validate.

        Returns:
            ``True`` if all pointer dereferences succeed.
        """
        return self.resolve_address(chain) is not None


# ---------------------------------------------------------------------------
# Calibration file I/O
# ---------------------------------------------------------------------------

class CalibrationStore:
    """Load and save calibration data (pointer chains) to JSON.

    The JSON format::

        {
            "chains": {
                "health_current": {
                    "module": "dreamseeker.exe",
                    "base": 0x1A3B40,
                    "offsets": [0x10, 0x28, 0x30, 0x0],
                    "type": "int32"
                },
                ...
            },
            "signatures": {},
            "discovered_at": "2025-05-22T14:30:00",
            "game_version": "35.9.5"
        }
    """

    def __init__(self, path: Union[str, Path] = "calibration.json") -> None:
        self.path = Path(path)
        self.chains: Dict[str, PointerChain] = {}
        self.metadata: Dict[str, Any] = {}

    def load(self) -> bool:
        """Load calibration from the JSON file.

        Returns:
            ``True`` if the file was loaded successfully.
        """
        if not self.path.exists():
            return False

        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            return False

        self.chains = {}
        for name, chain_data in data.get("chains", {}).items():
            self.chains[name] = PointerChain.from_dict(chain_data, name=name)

        self.metadata = {
            "signatures": data.get("signatures", {}),
            "discovered_at": data.get("discovered_at", ""),
            "game_version": data.get("game_version", ""),
        }
        return True

    def save(self) -> bool:
        """Save calibration to the JSON file.

        Returns:
            ``True`` if the file was written successfully.
        """
        data = {
            "chains": {
                name: chain.to_dict()
                for name, chain in self.chains.items()
            },
            "signatures": self.metadata.get("signatures", {}),
            "discovered_at": self.metadata.get("discovered_at", ""),
            "game_version": self.metadata.get("game_version", ""),
        }

        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            return True
        except OSError:
            return False

    def get_chain(self, name: str) -> Optional[PointerChain]:
        """Get a pointer chain by name."""
        return self.chains.get(name)

    def set_chain(self, name: str, chain: PointerChain) -> None:
        """Set (or overwrite) a pointer chain."""
        chain.name = name
        self.chains[name] = chain

    def remove_chain(self, name: str) -> bool:
        """Remove a pointer chain by name.

        Returns:
            ``True`` if the chain existed and was removed.
        """
        if name in self.chains:
            del self.chains[name]
            return True
        return False

    def __len__(self) -> int:
        return len(self.chains)

    def __contains__(self, name: str) -> bool:
        return name in self.chains

    def __iter__(self):
        return iter(self.chains.items())
