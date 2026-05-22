# API Reference

> Complete module API reference for the Dragon Universe AI Bot V3.

## Table of Contents

- [Core Module](#core-module)
- [Memory Module](#memory-module)
- [Brain Module](#brain-module)
- [Knowledge Module](#knowledge-module)
- [Input Module](#input-module)
- [Server Intel Module](#server-intel-module)
- [Entry Point](#entry-point)
- [Configuration Reference](#configuration-reference)

---

## Core Module

### `core.orchestrator` — DUOrchestrator

The main orchestrator that coordinates all modules.

```python
from core.orchestrator import DUOrchestrator

# Initialize with default config
orchestrator = DUOrchestrator(config_path="config.yaml")

# Initialize with calibration file (V3)
orchestrator = DUOrchestrator(
    config_path="config.yaml",
    calibration_path="offsets.json",
)

# Start the main loop (blocks until interrupted)
orchestrator.start()

# Stop gracefully
orchestrator.stop()

# Get current status
status = orchestrator.get_status()
print(status)
```

#### `DUOrchestrator(config_path, dashboard, calibration_path)`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `config_path` | `str` | `"config.yaml"` | Path to YAML configuration file |
| `dashboard` | `bool` | `False` | Auto-launch Streamlit dashboard |
| `calibration_path` | `str \| None` | `None` | Path to saved calibration JSON |

**V3 Startup Sequence:**

1. Load configuration
2. Setup logging
3. Initialize telemetry & plugins
4. Initialize input controller
5. Initialize server intel
6. **Initialize memory reader** (find process, open handle, load calibration)
7. Initialize brain modules (GameState, StateMachine, LLM)
8. Initialize decision router

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `config` | `Config` | Configuration manager |
| `logger` | `logging.Logger` | Structured logger |
| `input_controller` | `InputController` | Human-like input handler |
| `server_querier` | `TopicQuerier` | BYOND server intelligence |
| `process_scanner` | `ProcessScanner` | Windows process memory reader (V3) |
| `state_extractor` | `StateExtractor` | Game state from memory (V3) |
| `chain_resolver` | `ChainResolver` | Pointer chain batch resolver (V3) |
| `game_state` | `GameState` | Current game state |
| `state_machine` | `GameStateMachine` | Finite state machine |
| `llm_strategist` | `LLMStrategist` | LLM advisor |
| `decision_router` | `DecisionRouter` | Combines FSM + LLM decisions |

**Methods:**

| Method | Returns | Description |
|--------|---------|-------------|
| `start()` | `None` | Start the main automation loop |
| `stop()` | `None` | Gracefully shut down all modules |
| `get_status()` | `dict` | Return system status with stats, config, and module availability |

---

### `core.config` — Config

Configuration management with YAML loading and dot-notation access.

```python
from core.config import Config

# Load config
cfg = Config("config.yaml")

# Get values (supports dot notation)
fps = cfg.get("fps", 30)
threshold = cfg.get("detection_thresholds.template", 0.8)
model = cfg.llm_model  # Property accessor

# Set values
cfg.set("fps", 60)
cfg.set("api_keys.anthropic", "sk-ant-...")

# Get full config as dict
full = cfg.to_dict()
```

---

### `core.logger` — setup_logging, get_logger

Structured logging with file and console output.

```python
from core.logger import setup_logging, get_logger

# Setup root logger
logger = setup_logging(
    log_dir="logs",
    level="INFO",
    max_log_files=10,
    console=True,
)

# Get child logger
mod_logger = get_logger("memory.scanner")
mod_logger.info("Process opened")
```

---

### `core.telemetry` — Telemetry

Performance tracking and status export.

```python
from core.telemetry import Telemetry

telemetry = Telemetry(
    ring_capacity=1000,
    status_json_path="status.json",
    csv_log_path="metrics.csv",
    auto_export_interval_s=1.0,
)

telemetry.on_frame(frame_time_ms=2.5, state="COMBAT",
                   decision_source="llm", decision_latency_ms=150)
telemetry.record_memory_read()
telemetry.record_memory_latency(1.2)
telemetry.record_state_transition("IDLE", "COMBAT")
telemetry.record_decision({"action": "combat", "priority": 8})
```

---

## Memory Module

### `memory.process_scanner` — ProcessScanner

```python
from memory.process_scanner import ProcessScanner

scanner = ProcessScanner()

# Find the BYOND process
pid = scanner.find_process("dreamseeker.exe")  # int or None

# Open for memory reading
handle = scanner.open_process(pid)  # int or None

# Read typed values
health = scanner.read_int32(address)       # int or None
pos_x = scanner.read_float(address)        # float or None
location = scanner.read_string(address)    # str or None
raw = scanner.read_memory(address, 16)     # bytes or None

# Get module base address
base = scanner.get_module_base("dreamseeker.exe")  # int or None

# Clean up
scanner.close_process(handle)
```

**Constructor:** `ProcessScanner()`

**Methods:**

| Method | Parameters | Returns | Description |
|--------|-----------|---------|-------------|
| `find_process(name)` | `str` | `int \| None` | Find process by name, return PID |
| `open_process(pid)` | `int` | `int \| None` | Open process handle for memory access |
| `close_process(handle)` | `int` | `None` | Close process handle |
| `read_memory(address, size)` | `int, int` | `bytes \| None` | Read raw bytes from memory |
| `read_int32(address)` | `int` | `int \| None` | Read 32-bit signed integer |
| `read_float(address)` | `int` | `float \| None` | Read 32-bit float |
| `read_string(address, max_length)` | `int, int` | `str \| None` | Read null-terminated string |
| `get_module_base(module_name)` | `str` | `int \| None` | Get module base address |

---

### `memory.pointer_chain` — PointerChain, ChainResolver

```python
from memory.pointer_chain import PointerChain, ChainResolver

# Define a pointer chain
health_chain = PointerChain(
    name="health_current",
    description="Current player health",
    base_module="dreamseeker.exe",
    base_offset=0x1A2B3C,
    offsets=[0x10, 0x20, 0x8],
    value_type="int32",
)

# Resolve to final address
address = health_chain.resolve(process_scanner)  # int or None

# Read typed value
value = health_chain.read(process_scanner)  # typed value or None

# Batch resolve
resolver = ChainResolver(process_scanner)
resolver.register(health_chain)
resolver.register(ki_chain)
resolver.register(bp_chain)
results = resolver.resolve_all()  # {"health_current": 850, ...}

# Resolve single
bp = resolver.resolve("bp")  # typed value or None
```

**PointerChain constructor:** `PointerChain(name, description, base_module, base_offset, offsets, value_type)`

| Parameter | Type | Description |
|-----------|------|-------------|
| `name` | `str` | Unique identifier for this chain |
| `description` | `str` | Human-readable description |
| `base_module` | `str` | Module name (e.g., "dreamseeker.exe") |
| `base_offset` | `int` | Offset from module base |
| `offsets` | `list[int]` | List of dereference offsets |
| `value_type` | `str` | `"int32"`, `"float"`, or `"string"` |

**ChainResolver methods:**

| Method | Returns | Description |
|--------|---------|-------------|
| `register(chain)` | `None` | Register a PointerChain |
| `resolve_all()` | `dict[str, any]` | Resolve and read all registered chains |
| `resolve(name)` | `any` | Resolve and read a single chain by name |

---

### `memory.signature_scanner` — SignatureScanner

```python
from memory.signature_scanner import SignatureScanner

scanner = SignatureScanner(process_scanner)

# Scan for a byte pattern (mask format: ?? = wildcard)
addresses = scanner.scan("48 8B ?? ?? 89 ?? ?? E8", module="dreamseeker.exe")

# Find unique match
addr = scanner.scan_unique("89 ?? ?? ?? ?? ?? 8B 05", module="dreamseeker.exe")
```

**Constructor:** `SignatureScanner(process: ProcessScanner)`

**Methods:**

| Method | Returns | Description |
|--------|---------|-------------|
| `scan(pattern, module)` | `list[int]` | Find all matches for a byte pattern |
| `scan_unique(pattern, module)` | `int \| None` | Find single unique match |

---

### `memory.state_extractor` — StateExtractor, CalibrationResult

```python
from memory.state_extractor import StateExtractor, CalibrationResult

extractor = StateExtractor(process=process_scanner, config=None)

# Auto-calibrate (find all offsets)
result = extractor.calibrate()
print(f"Found {result.found}/{result.total} offsets")
print(f"Failed: {result.failed}")
print(f"Success rate: {result.success_rate:.0%}")

# Save/load calibration
extractor.save_calibration("offsets.json")
extractor.load_calibration("offsets.json")

# Check calibration status
if extractor.is_calibrated():
    state = extractor.get_player_state()  # Full state dict
    health = extractor.get_health()       # (current, max) or None
    ki = extractor.get_ki()               # (current, max) or None
    bp = extractor.get_bp()               # int or None
    tier = extractor.get_tier()           # int or None
```

**StateExtractor constructor:** `StateExtractor(process, config=None)`

**Methods:**

| Method | Returns | Description |
|--------|---------|-------------|
| `calibrate()` | `CalibrationResult` | Auto-find all memory offsets |
| `is_calibrated()` | `bool` | Whether calibration is loaded |
| `load_calibration(path)` | `bool` | Load offsets from JSON file |
| `save_calibration(path)` | `None` | Save offsets to JSON file |
| `get_player_state()` | `dict` | Complete player state from memory |
| `get_health()` | `tuple \| None` | (current_hp, max_hp) |
| `get_ki()` | `tuple \| None` | (current_ki, max_ki) |
| `get_bp()` | `int \| None` | Battle power |
| `get_tier()` | `int \| None` | Player tier |
| `get_stats()` | `dict \| None` | All stat values |
| `get_location()` | `dict \| None` | Location dict |
| `is_in_combat()` | `bool` | Combat flag |
| `get_nearby_entities()` | `list[dict]` | Nearby entities list |
| `get_chat_messages(count)` | `list[str]` | Recent chat messages |
| `is_menu_open()` | `bool` | Menu open flag |
| `is_flying()` | `bool` | Flying flag |

**CalibrationResult:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `total` | `int` | Total pointer chains attempted |
| `found` | `int` | Successfully resolved |
| `failed` | `list[str]` | Names of failed chains |
| `details` | `dict[str, bool]` | Per-chain results |
| `success_rate` | `float` | `found / total` |

---

## Brain Module

### `brain.game_state` — GameState, Entity, CombatDecision, Action

```python
from brain import GameState, Entity, CombatDecision, Action

# Create game state
gs = GameState(
    health=(850, 1000),
    energy=(400, 500),
    location="Earth",
    tier=15,
    bp=2_500_000,
    race="Saiyan",
    combat_active=True,
)

# V3: Update from memory-extracted state
gs.update_from_memory(
    health=(800, 1000),
    energy=(350, 500),
    bp=2_600_000,
    tier=15,
    location="Earth",
    combat_active=True,
    nearby_entities=[
        Entity(name="Goblin", type_="enemy", distance=5.0, health_pct=0.6),
    ],
)
```

---

## Entry Point

### `du_bot.py`

```bash
# Run with defaults
python du_bot.py

# With calibration
python du_bot.py --calibration offsets.json

# Debug mode
python du_bot.py --calibration offsets.json --debug

# Rule-based only (no LLM)
python du_bot.py --calibration offsets.json --no-llm

# With dashboard
python du_bot.py --calibration offsets.json --dashboard

# Custom config
python du_bot.py --config my_config.yaml --calibration offsets.json
```

| Flag | Description |
|------|-------------|
| `--config PATH` | YAML configuration file path |
| `--debug` | Enable debug-level logging |
| `--no-llm` | Disable LLM strategist (rule-based only) |
| `--dashboard` | Auto-launch Streamlit dashboard |
| `--calibration PATH` | Load saved memory offset calibration |

---

## Configuration Reference

### V3 Key Configuration Options

```yaml
# Core
fps: 30
llm_model: "claude-sonnet-4-20250514"
human_likeness: "high"
training_preference: "auto"

# Memory (V3)
memory:
  process_name: "dreamseeker.exe"
  calibration_file: "offsets.json"

# Brain
brain:
  llm_strategy_interval_seconds: 5
  combat_health_threshold: 0.3

# Safety
emergency_stop_key: "f12"
afk_timeout_minutes: 5

# API Keys
api_keys:
  anthropic: "sk-ant-..."
  openai: "sk-..."

# Logging
logging:
  level: "INFO"
  log_dir: "logs"
  max_log_files: 10
```
