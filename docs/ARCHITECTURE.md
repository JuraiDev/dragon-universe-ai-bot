# Architecture Documentation

> Deep-dive into how the Dragon Universe AI Bot V3 works under the hood.

## Table of Contents

- [System Overview](#system-overview)
- [Memory Module](#memory-module)
- [Brain Module](#brain-module)
- [Knowledge Module](#knowledge-module)
- [Input Module](#input-module)
- [Server Intel Module](#server-intel-module)
- [Data Flow](#data-flow)
- [Decision Flow](#decision-flow-rule-based-vs-llm)

---

## System Overview

The Dragon Universe AI Bot V3 is organized into six loosely-coupled modules coordinated by a central orchestrator. Each module has a single responsibility and communicates through well-defined data structures.

V3 replaces the V2 vision pipeline (screen capture + template matching + OCR) with a direct memory reader. This eliminates image processing overhead, OCR errors, and visual dependencies.

```
+---------------------------------------------------------------------+
|                         DUOrchestrator V3                           |
|                        ================                             |
|  - Loads config (core/config.py)                                    |
|  - Sets up logging (core/logger.py)                                 |
|  - Initialises all modules                                          |
|  - Runs the main loop at target FPS                                 |
|  - Coordinates data flow between modules                            |
+---------------------------+-----------------------------------------+
                            |
     +----------------------+----------------------+
     |                      |                      |
     v                      v                      v
+---------+          +------------+          +----------+
| Memory  |          |   Brain    |          |  Input   |
| Module  |=========>|  Module    |=========>| Module   |
+---------+          +------------+          +----------+
     |                      |                      |
     | ProcessScanner         | GameStateMachine     | InputController
     | StateExtractor         | LLMStrategist        |
     | ChainResolver          | GameState dataclass  |
     | SignatureScanner       |                      |
     |                      |                      |
     v                      v                      v
+---------+          +------------+          +-------------+
|Knowledge|          |   Server   |          |   Core      |
| Module  |          |   Intel    |          | (Config,   |
|         |          |  Module    |          |  Logger,   |
+---------+          +------------+          |  Telemetry)|
                                             +-------------+
```

**Key design principles:**

1. **Direct memory access** — no screenshots, no CV, no OCR. Exact values only.
2. **Graceful degradation** — every module has a placeholder fallback if its dependencies are missing
3. **Non-blocking LLM** — the strategist runs asynchronously via a thread pool
4. **Pure lookups in hot path** — game database calls have zero side effects
5. **Human-like input** — all actions are randomized to mimic real players

---

## Memory Module

The Memory Module is the bot's eyes in V3. It reads game state directly from the BYOND client's process memory using Windows APIs. No screenshots, no image processing, no OCR.

```
+----------------+     +----------------+     +----------------+
|  Process       |     |   Pointer      |     |    State       |
|  Scanner       |     |   Chain        |     |    Extractor   |
|  ========      |     |   =========    |     |    ==========  |
|                |     |                |     |                |
| Find process   |     | Base module +  |     | Calibration    |
| (by name)      |     | offset         |     | management     |
|                |     |                |     |                |
| Open handle    |     | Multi-level    |     | Read all       |
| (Win32 API)    |     | offsets        |     | player values  |
|                |     |                |     |                |
| Read memory    |     | Resolve to     |     | Health/Ki/BP   |
| (ReadProcess-  |     | final address  |     | Tier/Stats     |
|  Memory)       |     |                |     | Location       |
|                |     | Read typed     |     | Combat state   |
| Read int32     |     | values         |     | Entities       |
| Read float     |     | (int/float/    |     | Chat           |
| Read string    |     |  string)       |     | Menu/Flying    |
| Get module base|     |                |     |                |
+----------------+     +----------------+     +----------------+
        |                       |                       |
        |                       |                       |
        v                       v                       v
+-------------------------------------------------------------+
|                    Memory Read Results                       |
|  health: (current_hp, max_hp) or None                       |
|  ki: (current_ki, max_ki) or None                           |
|  bp: 2500000 or None                                        |
|  tier: 15 or None                                           |
|  stats: {"str": 500, ...} or None                           |
|  location: "Earth" or None                                  |
|  in_combat: True/False                                      |
|  nearby_entities: [{"name": "...", ...}]                    |
|  chat_messages: ["msg1", "msg2"]                            |
|  flying: True/False                                         |
|  menu_open: True/False                                      |
+-------------------------------------------------------------+
```

### Process Scanner (`memory/process_scanner.py`)

| Class | Purpose |
|-------|---------|
| `ProcessScanner` | Windows API wrapper for process enumeration and memory reading |

**Key methods:**

```python
scanner = ProcessScanner()
pid = scanner.find_process("dreamseeker.exe")    # Find BYOND process
handle = scanner.open_process(pid)                # Open for memory access

# Read typed values
health = scanner.read_int32(address)              # Read 32-bit integer
position_x = scanner.read_float(address)          # Read float
location = scanner.read_string(address)           # Read null-terminated string
raw = scanner.read_memory(address, size)          # Read raw bytes

scanner.close_process(handle)                     # Clean up
```

### Pointer Chain (`memory/pointer_chain.py`)

| Class | Purpose |
|-------|---------|
| `PointerChain` | Defines a multi-level pointer path from module base to target value |
| `ChainResolver` | Resolves and reads multiple pointer chains in batch |

**Pointer chain structure:**

A pointer chain describes how to find a value in memory by following a series of offsets:

```
Module base (dreamseeker.exe) + base_offset
  -> [dereference] -> + offset[0]
    -> [dereference] -> + offset[1]
      -> ... final address -> read value
```

**Key methods:**

```python
from memory.pointer_chain import PointerChain, ChainResolver

# Define a pointer chain for health
health_chain = PointerChain(
    name="health_current",
    description="Current player health",
    base_module="dreamseeker.exe",
    base_offset=0x1A2B3C,
    offsets=[0x10, 0x20, 0x8],
    value_type="int32",
)

# Resolve and read
address = health_chain.resolve(process_scanner)   # Follow chain to final address
value = health_chain.read(process_scanner)        # Read typed value

# Batch resolution
resolver = ChainResolver(process_scanner)
resolver.register(health_chain)
resolver.register(ki_chain)
resolver.register(bp_chain)
results = resolver.resolve_all()                  # {"health_current": 850, ...}
```

### Signature Scanner (`memory/signature_scanner.py`)

| Class | Purpose |
|-------|---------|
| `SignatureScanner` | Finds memory addresses by matching byte patterns |

Used during calibration to locate game values without knowing fixed addresses:

```python
from memory.signature_scanner import SignatureScanner

scanner = SignatureScanner(process_scanner)

# Find health pointer using a byte pattern
health_addrs = scanner.scan("48 8B ?? ?? 89 ?? ?? E8 ?? ?? ?? ??", module="dreamseeker.exe")
health_base = scanner.scan_unique("89 ?? ?? ?? ?? ?? 8B 05", module="dreamseeker.exe")
```

### State Extractor (`memory/state_extractor.py`)

| Class | Purpose |
|-------|---------|
| `StateExtractor` | High-level state extraction combining all memory reads |
| `CalibrationResult` | Result of the calibration/offset-finding process |

**Key methods:**

```python
from memory.state_extractor import StateExtractor

extractor = StateExtractor(process=process_scanner, config=None)

# Calibration
cal_result = extractor.calibrate()                # Auto-find all offsets
extractor.save_calibration("offsets.json")        # Save for reuse
extractor.load_calibration("offsets.json")        # Load saved offsets

# Read state (all values at once)
state = extractor.get_player_state()              # Complete player state dict

# Read individual values
health = extractor.get_health()                   # (current, max) or None
ki = extractor.get_ki()                           # (current, max) or None
bp = extractor.get_bp()                           # int or None
tier = extractor.get_tier()                       # int or None
stats = extractor.get_stats()                     # dict or None
location = extractor.get_location()               # dict or None
in_combat = extractor.is_in_combat()              # bool
nearby = extractor.get_nearby_entities()          # list of dicts
chat = extractor.get_chat_messages(count=10)      # list of strings
```

**CalibrationResult:**

```python
@dataclass
class CalibrationResult:
    total: int          # Total number of pointer chains attempted
    found: int          # Number successfully resolved
    failed: list[str]   # Names of chains that failed
    details: dict       # Per-chain success/failure details

    @property
    def success_rate(self) -> float  # found / total
```

---

## Brain Module

The Brain Module is the bot's decision-making center. It combines a fast rule-based state machine for reflexes with an LLM strategist for deep strategic planning.

V3 Enhancement: The LLM receives exact memory-extracted values (health, ki, bp, tier, stats) instead of visual descriptions, enabling more precise strategic reasoning.

```
+-------------------------------------------------------------+
|                      Brain Module                            |
|                      ============                            |
|                                                             |
|  +-------------------+     +---------------------------+    |
|  |  GameState        |     |   GameStateMachine        |    |
|  |  (dataclass)      |     |   (transitions library)   |    |
|  |                   |     |                           |    |
|  | - health          |     | States: IDLE, EXPLORING,  |    |
|  | - energy          |     |   TRAINING, COMBAT,       |    |
|  | - location        |     |   FLEEING, RECOVERING,    |    |
|  | - entities        |     |   MENU, DEAD              |    |
|  | - chat            |     |                           |    |
|  | - combat_active   |     | Transitions evaluated     |    |
|  | - current_state   |     | every frame (sub-10ms)    |    |
|  +--------+----------+     +------------+--------------+    |
|           ^                             |                   |
|           |                             v                   |
|           |                +---------------------------+    |
|           |                |   LLMStrategist V3        |    |
|           |                |   (Claude / GPT)          |    |
|           |                |                           |    |
|           |                | - Exact memory values     |    |
|           |                |   in every prompt         |    |
|           |                | - Async calls (threading) |    |
|           |                | - Cache (TTL 15s)         |    |
|           |                | - Anthropic -> OpenAI     |    |
|           |                |   fallback                |    |
|           |                | - Rich system prompt with |    |
|           |                |   game knowledge          |    |
|           |                +---------------------------+    |
|           |                             |                   |
|           |                             v                   |
|           |                +---------------------------+    |
|           |                |   StrategyDecision        |    |
|           |                |   -> Action               |    |
|           +----------------+                           |    |
|                            +---------------------------+    |
+-------------------------------------------------------------+
```

### GameState (`brain/game_state.py`)

A dataclass that holds the current game state. In V3, it is populated from memory-extracted values rather than vision detections.

**Key attributes:**

| Attribute | Type | Source (V3) |
|-----------|------|-------------|
| `health` | `(int, int)` | `state_extractor.get_health()` |
| `energy` | `(int, int)` | `state_extractor.get_ki()` |
| `bp` | `int` | `state_extractor.get_bp()` |
| `tier` | `int` | `state_extractor.get_tier()` |
| `stats` | `dict` | `state_extractor.get_stats()` |
| `location` | `str` | `state_extractor.get_location()` |
| `race` | `str` | `state_extractor.get_player_state()` |
| `combat_active` | `bool` | `state_extractor.is_in_combat()` |
| `nearby_entities` | `list[Entity]` | `state_extractor.get_nearby_entities()` |
| `chat_messages` | `list[str]` | `state_extractor.get_chat_messages()` |
| `in_menu` | `bool` | `state_extractor.is_menu_open()` |
| `is_flying` | `bool` | `state_extractor.is_flying()` |

---

## Knowledge Module

Static game knowledge embedded directly in the codebase for fast, zero-dependency lookups.

| File | Contents |
|------|----------|
| `knowledge/game_db.py` | Race stats, transformations, training formulas, skill multipliers, build efficiency |
| `knowledge/strategies.py` | Build orders, combat tactics, training schedules, transformation timing |

Both modules are pure Python with no external dependencies and no side effects — safe to call every frame.

---

## Input Module

Human-like input automation using PyDirectInput + Win32 API.

| Class | Purpose |
|-------|---------|
| `InputController` | Sends keyboard/mouse input with randomized timing |

**Key features:**

- Bezier-curve mouse movement (human-like paths)
- Randomized keypress duration (±15% jitter)
- Variable typing speed
- Safety checks (emergency stop, window focus)
- Combo support with realistic timing

---

## Server Intel Module

BYOND Topic protocol queries for server monitoring.

| Class | Purpose |
|-------|---------|
| `TopicQuerier` | Queries BYOND servers via Topic() protocol |

---

## Data Flow

### V3 Frame Pipeline (~33ms @ 30 FPS)

```
Frame Start
  |
  v
+----------------------------------------+
| 1. Memory Read (state_extractor)       |
|    - get_player_state()                 |
|    - < 1ms latency                      |
+----------------------------------------+
  |
  v
+----------------------------------------+
| 2. Update GameState                    |
|    - _update_game_state_from_memory()   |
|    - Copy exact values to dataclass     |
+----------------------------------------+
  |
  v
+----------------------------------------+
| 3. Update State Machine                |
|    - Evaluate transitions               |
|    - Check combat/flee/recover rules   |
+----------------------------------------+
  |
  v
+----------------------------------------+
| 4. Route Decision                      |
|    - FSM reflex (fast path)             |
|    - LLM strategy (async, cached)      |
+----------------------------------------+
  |
  v
+----------------------------------------+
| 5. Execute Actions                     |
|    - InputController.send()             |
|    - Plugin on_action hooks            |
+----------------------------------------+
  |
  v
+----------------------------------------+
| 6. Telemetry & Plugins                 |
|    - Export metrics                     |
|    - Plugin on_tick hooks              |
+----------------------------------------+
  |
  v
Frame End (sleep to maintain target FPS)
```

### V3 vs V2 Performance Comparison

| Stage | V2 (Vision) | V3 (Memory) | Improvement |
|-------|-------------|-------------|-------------|
| State acquisition | ~50-200ms (capture + OCR) | ~0.5-2ms (memory read) | **25-400x faster** |
| Health reading | PaddleOCR (~100ms) | ReadInt32 (<1ms) | **100x faster** |
| Enemy detection | Template matching (~20ms) | Read entity list (<1ms) | **20x faster** |
| Chat reading | OCR on region (~50ms) | Read string buffer (<1ms) | **50x faster** |
| CPU usage | High (image processing) | Minimal (raw reads) | **~90% less** |
| Accuracy | OCR errors possible | Exact values guaranteed | **Perfect** |

---

## Decision Flow (Rule-Based vs LLM)

### Fast Path: State Machine (every frame)

The finite state machine provides sub-10ms reflex decisions:

```
IF health < 30% AND in_combat -> FLEE
IF health > 80% AND energy > 80% AND near_enemy -> COMBAT
IF energy < 20% -> RECOVER
IF no_enemies AND not_training -> TRAIN
IF menu_open -> DISMISS_MENU
```

### Slow Path: LLM Strategist (every 5-30s)

The LLM provides deep strategic planning with V3's exact memory values:

```python
# V3 prompt includes EXACT values:
# Health: 850 / 1000 (85.0%)
# Ki: 420 / 500 (84.0%)
# BP: 2,500,000
# Tier: 15
# Stats: {'str': 500, 'dex': 450, 'con': 480, 'int': 300}
# Location: Earth
# In Combat: True
# Nearby: Goblin (enemy, dist=5.0, hp=60%)

decision = llm_strategist.get_strategy(game_state)
# Returns: StrategyDecision(action="combat", target="Goblin",
#          reasoning="High health/ki, favorable BP advantage",
#          priority=7, confidence=0.85)
```

The decision router combines both paths — FSM for reflexes, LLM for strategy.
