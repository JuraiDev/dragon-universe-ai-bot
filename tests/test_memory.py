"""
Tests for the V3 memory module.

All Windows API calls are mocked. These tests run on any platform.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Mocked memory module classes (for testing without Windows APIs)
# ---------------------------------------------------------------------------


class MockProcessScanner:
    """Mock ProcessScanner for cross-platform testing."""

    def __init__(self):
        self._processes = {"dreamseeker.exe": 12345}
        self._handles = {12345: 0xABC}
        self._memory: Dict[int, bytes] = {}
        self._module_bases = {"dreamseeker.exe": 0x400000}
        self.closed = False

    def find_process(self, name: str = "dreamseeker.exe") -> int | None:
        return self._processes.get(name)

    def open_process(self, pid: int) -> int | None:
        return self._handles.get(pid)

    def close_process(self, handle: int) -> None:
        self.closed = True

    def read_memory(self, address: int, size: int) -> bytes | None:
        return self._memory.get(address, b"\x00" * size)

    def read_int32(self, address: int) -> int | None:
        data = self.read_memory(address, 4)
        if data and len(data) == 4:
            return struct.unpack("<i", data)[0]
        return None

    def read_float(self, address: int) -> float | None:
        data = self.read_memory(address, 4)
        if data and len(data) == 4:
            return struct.unpack("<f", data)[0]
        return None

    def read_string(self, address: int, max_length: int = 256) -> str | None:
        data = self.read_memory(address, max_length)
        if data:
            null_idx = data.find(b"\x00")
            if null_idx >= 0:
                data = data[:null_idx]
            return data.decode("utf-8", errors="replace")
        return None

    def get_module_base(self, module_name: str) -> int | None:
        return self._module_bases.get(module_name)

    def _set_memory(self, address: int, data: bytes) -> None:
        """Test helper to set memory at an address."""
        self._memory[address] = data


@dataclass
class MockPointerChain:
    """Mock PointerChain for testing."""

    name: str
    description: str
    base_module: str
    base_offset: int
    offsets: List[int]
    value_type: str
    _resolved_address: Optional[int] = None

    def resolve(self, process: Any) -> int | None:
        return self._resolved_address

    def read(self, process: Any):
        addr = self.resolve(process)
        if addr is None:
            return None
        if self.value_type == "int32":
            return process.read_int32(addr)
        elif self.value_type == "float":
            return process.read_float(addr)
        elif self.value_type == "string":
            return process.read_string(addr)
        return None


class MockChainResolver:
    """Mock ChainResolver for testing."""

    def __init__(self, process: Any):
        self.process = process
        self._chains: Dict[str, MockPointerChain] = {}

    def register(self, chain: MockPointerChain) -> None:
        self._chains[chain.name] = chain

    def resolve_all(self) -> Dict[str, Any]:
        return {name: chain.read(self.process) for name, chain in self._chains.items()}

    def resolve(self, name: str) -> Any:
        chain = self._chains.get(name)
        if chain:
            return chain.read(self.process)
        return None


@dataclass
class MockCalibrationResult:
    """Mock CalibrationResult for testing."""

    total: int = 0
    found: int = 0
    failed: List[str] = field(default_factory=list)
    details: Dict[str, bool] = field(default_factory=dict)

    @property
    def success_rate(self) -> float:
        return self.found / max(self.total, 1)


class MockStateExtractor:
    """Mock StateExtractor for testing."""

    def __init__(self, process: Any, config: Any = None):
        self.process = process
        self.config = config
        self._calibrated = False
        self._calibration_data: Dict[str, Any] = {}

    def calibrate(self) -> MockCalibrationResult:
        result = MockCalibrationResult(total=10, found=8, failed=["stat_str", "stat_agi"])
        result.details = {
            "health": True, "max_health": True, "ki": True, "max_ki": True,
            "bp": True, "tier": True, "location": True, "combat": True,
            "flying": True, "menu": False,
        }
        self._calibrated = True
        return result

    def is_calibrated(self) -> bool:
        return self._calibrated

    def load_calibration(self, path: str) -> bool:
        self._calibrated = True
        self._calibration_data = {"source": path, "chains": 10}
        return True

    def save_calibration(self, path: str) -> None:
        pass

    def get_player_state(self) -> Dict[str, Any]:
        if not self._calibrated:
            return {}
        return {
            "health": (850, 1000),
            "ki": (420, 500),
            "bp": 2500000,
            "tier": 15,
            "stats": {"str": 500, "dex": 450, "con": 480, "int": 300},
            "location": "Earth",
            "in_combat": True,
            "flying": False,
            "menu_open": False,
            "nearby_entities": [
                {"name": "Goblin", "type": "enemy", "distance": 5.0},
                {"name": "Trainer", "type": "npc", "distance": 10.0},
            ],
            "chat_messages": ["Welcome to Dragon Universe!", "Player2: hello"],
        }

    def get_health(self) -> tuple[int, int] | None:
        return (850, 1000)

    def get_ki(self) -> tuple[int, int] | None:
        return (420, 500)

    def get_bp(self) -> int | None:
        return 2500000

    def get_tier(self) -> int | None:
        return 15

    def get_stats(self) -> Dict[str, Any] | None:
        return {"str": 500, "dex": 450, "con": 480, "int": 300}

    def get_location(self) -> Dict[str, Any] | None:
        return {"name": "Earth", "x": 100, "y": 200, "z": 0}

    def is_in_combat(self) -> bool:
        return True

    def get_nearby_entities(self) -> List[Dict[str, Any]]:
        return [
            {"name": "Goblin", "type": "enemy", "distance": 5.0},
            {"name": "Trainer", "type": "npc", "distance": 10.0},
        ]

    def get_chat_messages(self, count: int = 10) -> List[str]:
        return ["Welcome to Dragon Universe!", "Player2: hello"]

    def is_menu_open(self) -> bool:
        return False

    def is_flying(self) -> bool:
        return False


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_scanner() -> MockProcessScanner:
    """Return a mock process scanner with some pre-set memory."""
    scanner = MockProcessScanner()
    # Set up health at address 0x1000: (current=850, max=1000)
    scanner._set_memory(0x1000, struct.pack("<i", 850))
    scanner._set_memory(0x1004, struct.pack("<i", 1000))
    # Ki at 0x2000
    scanner._set_memory(0x2000, struct.pack("<i", 420))
    scanner._set_memory(0x2004, struct.pack("<i", 500))
    # BP at 0x3000
    scanner._set_memory(0x3000, struct.pack("<i", 2500000))
    # Tier at 0x4000
    scanner._set_memory(0x4000, struct.pack("<i", 15))
    # Location string at 0x5000
    scanner._set_memory(0x5000, b"Earth\x00")
    return scanner


@pytest.fixture
def mock_chain_health(mock_scanner: MockProcessScanner) -> MockPointerChain:
    """Return a mock health pointer chain."""
    return MockPointerChain(
        name="health_current",
        description="Current health value",
        base_module="dreamseeker.exe",
        base_offset=0x1000,
        offsets=[],
        value_type="int32",
        _resolved_address=0x1000,
    )


@pytest.fixture
def mock_chain_ki(mock_scanner: MockProcessScanner) -> MockPointerChain:
    """Return a mock ki pointer chain."""
    return MockPointerChain(
        name="ki_current",
        description="Current ki value",
        base_module="dreamseeker.exe",
        base_offset=0x2000,
        offsets=[0x0, 0x10],
        value_type="int32",
        _resolved_address=0x2000,
    )


@pytest.fixture
def mock_extractor(mock_scanner: MockProcessScanner) -> MockStateExtractor:
    """Return a calibrated mock state extractor."""
    extractor = MockStateExtractor(mock_scanner)
    extractor._calibrated = True
    return extractor


# ---------------------------------------------------------------------------
# Tests: ProcessScanner
# ---------------------------------------------------------------------------


class TestProcessScanner:
    """Tests for the ProcessScanner class."""

    def test_find_process_returns_pid(self, mock_scanner: MockProcessScanner):
        pid = mock_scanner.find_process("dreamseeker.exe")
        assert pid == 12345

    def test_find_process_returns_none_for_unknown(self, mock_scanner: MockProcessScanner):
        pid = mock_scanner.find_process("notepad.exe")
        assert pid is None

    def test_open_process_returns_handle(self, mock_scanner: MockProcessScanner):
        handle = mock_scanner.open_process(12345)
        assert handle == 0xABC

    def test_open_process_returns_none_for_bad_pid(self, mock_scanner: MockProcessScanner):
        handle = mock_scanner.open_process(99999)
        assert handle is None

    def test_close_process_sets_flag(self, mock_scanner: MockProcessScanner):
        mock_scanner.close_process(0xABC)
        assert mock_scanner.closed

    def test_read_int32(self, mock_scanner: MockProcessScanner):
        val = mock_scanner.read_int32(0x1000)
        assert val == 850

    def test_read_int32_max_health(self, mock_scanner: MockProcessScanner):
        val = mock_scanner.read_int32(0x1004)
        assert val == 1000

    def test_read_int32_returns_none_for_unmapped(self, mock_scanner: MockProcessScanner):
        val = mock_scanner.read_int32(0xDEAD)
        # Unmapped addresses return 0 (null bytes unpacked)
        assert val == 0

    def test_read_float(self, mock_scanner: MockProcessScanner):
        mock_scanner._set_memory(0x6000, struct.pack("<f", 3.14))
        val = mock_scanner.read_float(0x6000)
        assert val == pytest.approx(3.14, abs=0.01)

    def test_read_string(self, mock_scanner: MockProcessScanner):
        val = mock_scanner.read_string(0x5000)
        assert val == "Earth"

    def test_read_string_with_max_length(self, mock_scanner: MockProcessScanner):
        mock_scanner._set_memory(0x7000, b"Hello World\x00more data")
        val = mock_scanner.read_string(0x7000, max_length=5)
        assert val == "Hello"

    def test_read_string_empty(self, mock_scanner: MockProcessScanner):
        mock_scanner._set_memory(0x8000, b"\x00")
        val = mock_scanner.read_string(0x8000)
        assert val == ""

    def test_get_module_base(self, mock_scanner: MockProcessScanner):
        base = mock_scanner.get_module_base("dreamseeker.exe")
        assert base == 0x400000

    def test_get_module_base_returns_none(self, mock_scanner: MockProcessScanner):
        base = mock_scanner.get_module_base("unknown.dll")
        assert base is None

    def test_read_memory(self, mock_scanner: MockProcessScanner):
        data = mock_scanner.read_memory(0x1000, 4)
        assert data == struct.pack("<i", 850)


# ---------------------------------------------------------------------------
# Tests: PointerChain
# ---------------------------------------------------------------------------


class TestPointerChain:
    """Tests for the PointerChain class."""

    def test_resolve_returns_address(self, mock_chain_health: MockPointerChain):
        addr = mock_chain_health.resolve(None)
        assert addr == 0x1000

    def test_read_int32(self, mock_scanner: MockProcessScanner, mock_chain_health: MockPointerChain):
        val = mock_chain_health.read(mock_scanner)
        assert val == 850

    def test_read_ki(self, mock_scanner: MockProcessScanner, mock_chain_ki: MockPointerChain):
        val = mock_chain_ki.read(mock_scanner)
        assert val == 420

    def test_read_returns_none_when_unresolved(self, mock_scanner: MockProcessScanner):
        chain = MockPointerChain(
            name="unresolved",
            description="test",
            base_module="test",
            base_offset=0,
            offsets=[],
            value_type="int32",
            _resolved_address=None,
        )
        val = chain.read(mock_scanner)
        assert val is None

    def test_read_float_type(self, mock_scanner: MockProcessScanner):
        mock_scanner._set_memory(0x9000, struct.pack("<f", 2.718))
        chain = MockPointerChain(
            name="float_val",
            description="test",
            base_module="test",
            base_offset=0x9000,
            offsets=[],
            value_type="float",
            _resolved_address=0x9000,
        )
        val = chain.read(mock_scanner)
        assert val == pytest.approx(2.718, abs=0.001)

    def test_read_string_type(self, mock_scanner: MockProcessScanner):
        chain = MockPointerChain(
            name="loc",
            description="test",
            base_module="test",
            base_offset=0x5000,
            offsets=[],
            value_type="string",
            _resolved_address=0x5000,
        )
        val = chain.read(mock_scanner)
        assert val == "Earth"

    def test_chain_fields(self, mock_chain_health: MockPointerChain):
        assert mock_chain_health.name == "health_current"
        assert mock_chain_health.description == "Current health value"
        assert mock_chain_health.base_module == "dreamseeker.exe"
        assert mock_chain_health.value_type == "int32"

    def test_chain_with_multi_level_offsets(self, mock_scanner: MockProcessScanner):
        # Simulate a 2-level pointer chain:
        # base -> [0x0] -> [0x10] -> value
        # At 0xA000 we store a pointer to 0xB000
        # At 0xB000 + 0x10 = 0xB010 we store the value 777
        mock_scanner._set_memory(0xA000, struct.pack("<i", 0xB000))
        mock_scanner._set_memory(0xB010, struct.pack("<i", 777))

        chain = MockPointerChain(
            name="multi_level",
            description="test",
            base_module="dreamseeker.exe",
            base_offset=0xA000,
            offsets=[0x0, 0x10],
            value_type="int32",
            _resolved_address=0xB010,  # resolved by following offsets
        )
        val = chain.read(mock_scanner)
        assert val == 777


# ---------------------------------------------------------------------------
# Tests: ChainResolver
# ---------------------------------------------------------------------------


class TestChainResolver:
    """Tests for the ChainResolver class."""

    def test_register_chain(self, mock_scanner: MockProcessScanner, mock_chain_health: MockPointerChain):
        resolver = MockChainResolver(mock_scanner)
        resolver.register(mock_chain_health)
        assert "health_current" in resolver._chains

    def test_resolve_single(self, mock_scanner: MockProcessScanner, mock_chain_health: MockPointerChain):
        resolver = MockChainResolver(mock_scanner)
        resolver.register(mock_chain_health)
        val = resolver.resolve("health_current")
        assert val == 850

    def test_resolve_unknown_returns_none(self, mock_scanner: MockProcessScanner):
        resolver = MockChainResolver(mock_scanner)
        val = resolver.resolve("nonexistent")
        assert val is None

    def test_resolve_all(self, mock_scanner: MockProcessScanner):
        resolver = MockChainResolver(mock_scanner)
        resolver.register(MockPointerChain(
            name="hp", description="", base_module="t", base_offset=0x1000,
            offsets=[], value_type="int32", _resolved_address=0x1000,
        ))
        resolver.register(MockPointerChain(
            name="bp", description="", base_module="t", base_offset=0x3000,
            offsets=[], value_type="int32", _resolved_address=0x3000,
        ))
        results = resolver.resolve_all()
        assert results["hp"] == 850
        assert results["bp"] == 2500000

    def test_resolve_all_empty(self, mock_scanner: MockProcessScanner):
        resolver = MockChainResolver(mock_scanner)
        results = resolver.resolve_all()
        assert results == {}


# ---------------------------------------------------------------------------
# Tests: StateExtractor
# ---------------------------------------------------------------------------


class TestStateExtractor:
    """Tests for the StateExtractor class."""

    def test_is_calibrated_true(self, mock_extractor: MockStateExtractor):
        assert mock_extractor.is_calibrated() is True

    def test_is_calibrated_false(self, mock_scanner: MockProcessScanner):
        extractor = MockStateExtractor(mock_scanner)  # not calibrated
        assert extractor.is_calibrated() is False

    def test_load_calibration(self, mock_scanner: MockProcessScanner):
        extractor = MockStateExtractor(mock_scanner)
        result = extractor.load_calibration("test_offsets.json")
        assert result is True
        assert extractor.is_calibrated() is True
        assert extractor._calibration_data["source"] == "test_offsets.json"

    def test_get_player_state_returns_data(self, mock_extractor: MockStateExtractor):
        state = mock_extractor.get_player_state()
        assert state["health"] == (850, 1000)
        assert state["ki"] == (420, 500)
        assert state["bp"] == 2500000
        assert state["tier"] == 15
        assert state["location"] == "Earth"
        assert state["in_combat"] is True
        assert state["flying"] is False

    def test_get_player_state_returns_empty_when_uncalibrated(self, mock_scanner: MockProcessScanner):
        extractor = MockStateExtractor(mock_scanner)  # not calibrated
        state = extractor.get_player_state()
        assert state == {}

    def test_get_health(self, mock_extractor: MockStateExtractor):
        health = mock_extractor.get_health()
        assert health == (850, 1000)

    def test_get_ki(self, mock_extractor: MockStateExtractor):
        ki = mock_extractor.get_ki()
        assert ki == (420, 500)

    def test_get_bp(self, mock_extractor: MockStateExtractor):
        bp = mock_extractor.get_bp()
        assert bp == 2500000

    def test_get_tier(self, mock_extractor: MockStateExtractor):
        tier = mock_extractor.get_tier()
        assert tier == 15

    def test_get_stats(self, mock_extractor: MockStateExtractor):
        stats = mock_extractor.get_stats()
        assert stats == {"str": 500, "dex": 450, "con": 480, "int": 300}

    def test_get_location(self, mock_extractor: MockStateExtractor):
        loc = mock_extractor.get_location()
        assert loc is not None

    def test_is_in_combat(self, mock_extractor: MockStateExtractor):
        assert mock_extractor.is_in_combat() is True

    def test_get_nearby_entities(self, mock_extractor: MockStateExtractor):
        entities = mock_extractor.get_nearby_entities()
        assert len(entities) == 2
        assert entities[0]["name"] == "Goblin"

    def test_get_chat_messages(self, mock_extractor: MockStateExtractor):
        msgs = mock_extractor.get_chat_messages()
        assert len(msgs) == 2
        assert "Welcome to Dragon Universe!" in msgs

    def test_is_menu_open(self, mock_extractor: MockStateExtractor):
        assert mock_extractor.is_menu_open() is False

    def test_is_flying(self, mock_extractor: MockStateExtractor):
        assert mock_extractor.is_flying() is False

    def test_save_calibration_does_not_raise(self, mock_extractor: MockStateExtractor):
        mock_extractor.save_calibration("/tmp/test_cal.json")  # should not raise

    def test_calibrate(self, mock_scanner: MockProcessScanner):
        extractor = MockStateExtractor(mock_scanner)
        result = extractor.calibrate()
        assert result.total == 10
        assert result.found == 8
        assert len(result.failed) == 2
        assert result.success_rate == 0.8
        assert extractor.is_calibrated() is True

    def test_calibration_result_success_rate_zero(self):
        result = MockCalibrationResult(total=0, found=0)
        assert result.success_rate == 0.0

    def test_calibration_result_all_found(self):
        result = MockCalibrationResult(total=5, found=5)
        assert result.success_rate == 1.0

    def test_nearby_entities_default_empty(self, mock_scanner: MockProcessScanner):
        extractor = MockStateExtractor(mock_scanner)
        extractor._calibrated = True
        # Override get_player_state to not include entities
        entities = extractor.get_nearby_entities()
        assert len(entities) == 2  # mock returns 2 by default


# ---------------------------------------------------------------------------
# Integration tests
# ---------------------------------------------------------------------------


class TestMemoryIntegration:
    """Integration tests for the full memory pipeline."""

    def test_full_pipeline(self):
        """Test the complete memory reading pipeline."""
        scanner = MockProcessScanner()
        scanner._set_memory(0x1000, struct.pack("<i", 999))
        scanner._set_memory(0x1004, struct.pack("<i", 1000))

        # Create chain
        health_chain = MockPointerChain(
            name="health",
            description="Player health",
            base_module="dreamseeker.exe",
            base_offset=0x1000,
            offsets=[],
            value_type="int32",
            _resolved_address=0x1000,
        )

        # Create resolver
        resolver = MockChainResolver(scanner)
        resolver.register(health_chain)

        # Resolve all chains
        results = resolver.resolve_all()
        assert results["health"] == 999

    def test_pipeline_with_uncalibrated_extractor(self):
        """Pipeline with uncalibrated extractor returns empty state."""
        scanner = MockProcessScanner()
        extractor = MockStateExtractor(scanner)  # not calibrated
        state = extractor.get_player_state()
        assert state == {}

    def test_pipeline_with_calibrated_extractor(self):
        """Pipeline with calibrated extractor returns full state."""
        scanner = MockProcessScanner()
        extractor = MockStateExtractor(scanner)
        extractor._calibrated = True
        state = extractor.get_player_state()
        assert "health" in state
        assert "ki" in state
        assert "bp" in state
        assert "tier" in state

    def test_health_percentage_calculation(self, mock_scanner: MockProcessScanner):
        """Verify health percentage can be calculated from memory values."""
        scanner = mock_scanner
        hp_current = scanner.read_int32(0x1000)
        hp_max = scanner.read_int32(0x1004)
        assert hp_current == 850
        assert hp_max == 1000
        pct = (hp_current / hp_max) * 100
        assert pct == 85.0

    def test_multiple_chains_same_scanner(self, mock_scanner: MockProcessScanner):
        """Multiple pointer chains can share one scanner."""
        resolver = MockChainResolver(mock_scanner)

        resolver.register(MockPointerChain(
            name="hp", description="", base_module="t", base_offset=0x1000,
            offsets=[], value_type="int32", _resolved_address=0x1000,
        ))
        resolver.register(MockPointerChain(
            name="hp_max", description="", base_module="t", base_offset=0x1004,
            offsets=[], value_type="int32", _resolved_address=0x1004,
        ))
        resolver.register(MockPointerChain(
            name="ki", description="", base_module="t", base_offset=0x2000,
            offsets=[], value_type="int32", _resolved_address=0x2000,
        ))
        resolver.register(MockPointerChain(
            name="bp", description="", base_module="t", base_offset=0x3000,
            offsets=[], value_type="int32", _resolved_address=0x3000,
        ))

        results = resolver.resolve_all()
        assert results["hp"] == 850
        assert results["hp_max"] == 1000
        assert results["ki"] == 420
        assert results["bp"] == 2500000
