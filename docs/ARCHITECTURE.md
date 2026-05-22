# Architecture Documentation

> Deep-dive into how the Dragon Universe AI Bot works under the hood.

## Table of Contents

- [System Overview](#system-overview)
- [Vision Module](#vision-module)
- [Brain Module](#brain-module)
- [Knowledge Module](#knowledge-module)
- [Input Module](#input-module)
- [Server Intel Module](#server-intel-module)
- [Data Flow](#data-flow)
- [Decision Flow](#decision-flow-rule-based-vs-llm)

---

## System Overview

The Dragon Universe AI Bot is organized into six loosely-coupled modules coordinated by a central orchestrator. Each module has a single responsibility and communicates through well-defined data structures.

```
+---------------------------------------------------------------------+
|                         DUOrchestrator                              |
|                        ==============                               |
|  - Loads config (core/config.py)                                    |
|  - Sets up logging (core/logger.py)                                 |
|  - Initializes all modules                                          |
|  - Runs the main loop at target FPS                                 |
|  - Coordinates data flow between modules                            |
+----------------------------+----------------------------------------+
                             |
     +-----------------------+-----------------------+
     |                       |                       |
     v                       v                       v
+---------+           +------------+          +----------+
| Vision  |           |   Brain    |          |  Input   |
| Module  |==========>|  Module    |==========>| Module  |
+---------+           +------------+          +----------+
     |                       |                       |
     |  ScreenCapture        |  GameStateMachine     |  InputController
     |  TemplateMatcher      |  LLMStrategist        |
     |  OCRReader            |  GameState dataclass  |
     |                       |                       |
     v                       v                       v
+---------+           +------------+          +-------------+
|Knowledge|           |   Server   |          |   Core      |
| Module  |           |   Intel    |          |  (Config,   |
|         |           |  Module    |          |   Logger)   |
+---------+           +------------+          +-------------+
```

**Key design principles:**

1. **Graceful degradation** -- every module has a placeholder fallback if its dependencies are missing
2. **Non-blocking LLM** -- the strategist runs asynchronously via a thread pool
3. **Pure lookups in hot path** -- game database calls have zero side effects
4. **Human-like input** -- all actions are randomized to mimic real players

---

## Vision Module

The Vision Module is the bot's eyes. It captures the game screen, detects UI elements via template matching, and reads text via OCR.

```
+---------------+     +---------------+     +---------------+
|  Screen       |     |   Template    |     |     OCR       |
|  Capture      |     |   Matcher     |     |   Reader      |
|  =========    |     |   ==========  |     |   =======     |
|               |     |               |     |               |
| BetterCam     |     | OpenCV        |     | PaddleOCR     |
| (primary)     |     | matchTemplate |     | (lazy init)   |
|               |     |               |     |               |
| MSS           |     | Multi-scale   |     | Health/Energy |
| (fallback)    |     | search        |     | reading       |
|               |     |               |     |               |
| Auto-detect   |     | NMS           |     | Chat reading  |
| game window   |     |               |     |               |
|               |     | 7 default     |     | Pre-process:  |
| Background    |     | templates     |     | grayscale,    |
| thread        |     |               |     | threshold,    |
|               |     | Region-of-    |     | dilate        |
| BGR numpy     |     | interest      |     |               |
| arrays        |     | filtering     |     | GPU -> CPU    |
+-------+-------+     +-------+-------+     | fallback      |
        |                     |               +---------------+
        |                     |
        v                     v
+-------------------------------------------------------------+
|                    Detection Results                         |
|  templates: {health_bar, energy_bar, enemy_indicator, ...}  |
|  health: (current_hp, max_hp) or None                       |
|  energy: (current_energy, max_energy) or None               |
|  chat: ["message1", "message2", ...]                        |
+-------------------------------------------------------------+
```

### Screen Capture (`vision/capture.py`)

| Class | Purpose |
|-------|---------|
| `ScreenCapture` | High-performance screen capture running in a background thread |

**Backends (auto-selected):**

1. **BetterCam** -- Windows Desktop Duplication API. Fastest, lowest CPU. Requires `bettercam>=0.1.0`
2. **MSS** -- Cross-platform screen capture. Slightly higher CPU. Requires `mss>=9.0.0`

**Key methods:**

```python
cap = ScreenCapture(target_fps=30)
cap.start()                          # Begin background capture thread
frame = cap.get_latest_frame()       # Get latest BGR numpy array (H, W, 3)
region = cap.get_game_window_region()  # Auto-detect BYOND window (x, y, w, h)
cap.stop()                           # Release resources
```

### Template Matcher (`vision/matcher.py`)

| Class | Purpose |
|-------|---------|
| `TemplateMatcher` | OpenCV NCC-based template matching for UI elements |
| `MatchResult` | Named tuple: `(x, y, w, h, confidence, center)` |

**Matching pipeline:**

1. Convert frame to grayscale
2. Apply region-of-interest crop (if configured)
3. Run `cv2.matchTemplate` with `TM_CCOEFF_NORMED`
4. Apply threshold to get candidate locations
5. Run greedy Non-Maximum Suppression (NMS) with IoU threshold 0.3
6. Return sorted `MatchResult` list

**Key methods:**

```python
matcher = TemplateMatcher("assets/templates")
matcher.load_default_templates()     # Load all .png files from templates dir

# Find all occurrences
results = matcher.find("health_bar", frame, threshold=0.8)

# Find best single match
best = matcher.find_single("enemy_indicator", frame, threshold=0.8)

# Multi-scale matching (handles different resolutions)
results = matcher.find_scaled("menu_button", frame,
                               scales=(0.8, 0.9, 1.0, 1.1, 1.2))
```

### OCR Reader (`vision/ocr_reader.py`)

| Class | Purpose |
|-------|---------|
| `OCRReader` | Text extraction from game UI using PaddleOCR |

**Pre-processing pipeline (before OCR):**

1. Crop to target region
2. Convert to grayscale
3. Resize very small regions up (min 32px dimension)
4. Gaussian blur (3x3 kernel) to reduce noise
5. Adaptive thresholding (Gaussian C, block size 11, C=2)
6. Mild dilation (2x2 kernel, 1 iteration) to thicken text

**Key methods:**

```python
ocr = OCRReader(use_gpu=True, lang="en")

# Read health: returns (current, max) or None
health = ocr.read_health(frame)

# Read energy: returns (current, max) or None
energy = ocr.read_energy(frame)

# Read chat messages
chat_lines = ocr.read_chat(frame)

# Read nearby player/NPC names
names = ocr.read_nearby_names(frame)

# Generic region OCR
text = ocr.read_region(frame, x=20, y=20, w=250, h=40)
```

---

## Brain Module

The Brain Module is the bot's decision-making center. It combines a fast rule-based state machine for reflexes with an LLM strategist for deep strategic planning.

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
|  | - entities        |<--->|   MENU, DEAD              |    |
|  | - chat            |     |                           |    |
|  | - combat_active   |     | Transitions evaluated     |    |
|  | - current_state   |     | every frame (sub-10ms)    |    |
|  +--------+----------+     +------------+--------------+    |
|           ^                             |                   |
|           |                             v                   |
|           |                +---------------------------+    |
|           |                |   LLMStrategist           |    |
|           |                |   (Claude / GPT)          |    |
|           |                |                           |    |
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

The central data structure. Updated every frame from vision data.

| Dataclass | Fields |
|-----------|--------|
| `GameState` | `timestamp`, `screen`, `health`, `energy`, `location`, `nearby_entities`, `chat_messages`, `current_transform`, `current_state`, `tier`, `bp`, `race`, `combat_active`, `in_menu`, `is_flying` |
| `Entity` | `name`, `type_` (player/npc/enemy), `distance`, `health_pct`, `x`, `y` |
| `CombatDecision` | `action`, `target`, `abilities`, `priority` |
| `Action` | `type_`, `params`, `timestamp` |

### GameStateMachine (`brain/state_machine.py`)

A finite state machine built on the `transitions` library. Evaluates the current game state every frame and transitions between states.

**States:**

| State | Description |
|-------|-------------|
| `IDLE` | Waiting for a target or training opportunity |
| `EXPLORING` | Moving to find training spots or targets |
| `TRAINING` | Actively training (method selected by GameDB) |
| `COMBAT` | Engaged in combat with enemies |
| `FLEEING` | Running away due to low health |
| `RECOVERING` | Waiting for health/energy to regenerate |
| `MENU` | UI menu is open, waiting to close it |
| `DEAD` | Player has died, waiting for respawn |

**Key transitions:**

```
IDLE --> EXPLORING   (no targets nearby)
IDLE --> TRAINING    (at training spot)
TRAINING --> COMBAT  (enemy detected)
COMBAT --> FLEEING   (health < 30%)
COMBAT --> IDLE      (enemy defeated)
FLEEING --> RECOVERING (safe distance reached)
RECOVERING --> IDLE  (health > 80%, energy > 50%)
ANY --> MENU         (menu detected)
ANY --> DEAD         (health = 0)
DEAD --> IDLE        (respawned)
```

### LLMStrategist (`brain/llm_agent.py`)

Deep strategic advisor powered by Claude (primary) or GPT-4o (fallback). Runs asynchronously so it never blocks the main loop.

**Architecture:**

```
Every 5s (configurable):
  1. Hash current GameState -> cache key
  2. Check cache (TTL 15s) -> return if hit
  3. Spawn background thread for LLM call
  4. Return cached/stale decision immediately
  5. On next cycle, collect completed result
```

**System prompt includes:**
- All 10 races with BP multipliers and forms
- Training efficiency hierarchy
- Stat modifier formula
- Ascension formula
- Damage formula

**Response format (structured):**

```
ACTION: <train|combat|explore|flee|recover|transform>
TARGET: <specific target/location>
PRIORITY: <1-10>
REASONING: <one sentence explanation>
```

---

## Knowledge Module

Embedded game database with zero side-effect lookups. Safe to call from the hot path.

```
+---------------------+     +------------------------+
|   GameDatabase      |     |   StrategyLibrary       |
|   ============      |     |   ===============       |
|                     |     |                        |
| Race data (10)      |     | Leveling paths         |
| - BP multipliers    |     | (tier 1-50+)           |
| - Transformations   |     |                        |
| - Form multipliers  |     | Combat rotations       |
| - Special abilities |     | (race-specific)        |
|                     |     |                        |
| Training methods    |     | Build orders           |
| - Efficiency table  |     | (stat allocation)      |
| - Requirements      |     |                        |
| - Risk levels       |     | Ascension check        |
|                     |     |                        |
| Combat formulas     |     | Tier target info       |
| - Damage calc       |     |                        |
| - Stat modifiers    |     |                        |
| - Ascension cost    |     |                        |
+---------------------+     +------------------------+
```

### Races Supported

| Race | BP Mod | Key Forms | Play Style |
|------|--------|-----------|------------|
| Saiyan | 2.0x | SSJ, SSJ2, SSJ3, SSJG, SSJB, UI | Melee burst, transform often |
| Majin | 2.55x | Super Majin, Perfected Majin | Tanky magic bruiser |
| Demi-God | 2.5x | God Ki | Balanced god-ki fighter |
| Frost Lord | 2.2x | 1st-3rd, Final, Golden | Speedy assassin |
| Bio-Android | 2.1x | Imperfect, Semi, Perfect, Super | Regenerating tank |
| Alien | 2.0x | Suppressed, Full Power | All-rounder |
| Shadow Dragon | 2.3x | Shadow | Energy-focused |
| Human | 1.5x | Mystic, Ultimate | Fast combo fighter |
| Namekian | 1.8x | Super Namekian | Tank-healer |
| Half-Saiyan | 1.9x | SSJ, SSJ2, Mystic | Hybrid fighter |

### Training Efficiency Hierarchy

| Method | Efficiency | Requirement | Risk |
|--------|-----------|-------------|------|
| Leech | 5.0x | Stronger player (200-500% BP) | PvP interrupt |
| Time Chamber | 4.0x | Chamber access | None |
| Shadow Spar | 2.5x | Training partner | Low |
| Meditation | 1.5x | Force >= 12 | None |
| Basic Train | 1.0x | None | None |

---

## Input Module

Human-like input automation with safety checks and emergency stop support.

```
+------------------+     +------------------+     +------------------+
|  InputController |     |  Randomization   |     |  Safety          |
|  ==============  |     |  =============   |     |  ======          |
|                  |     |                  |     |                  |
| press_key()      |     | Gaussian timing  |     | Window verify    |
| hold_key()       |     | Bezier mouse     |     | Emergency stop   |
| release_key()    |     | Jitter           |     | AFK timeout      |
| press_combo()    |     | Hesitation       |     | Key release      |
| move_mouse()     |     | Variable typing  |     | on shutdown      |
| click()          |     |                  |     |                  |
| type_text()      |     | Levels:          |     | Stops if window  |
| send_command()   |     | low / medium /   |     | not focused      |
|                  |     | high             |     |                  |
| DU-specific:     |     |                  |     |                  |
| move_direction() |     |                  |     |                  |
| use_skill()      |     |                  |     |                  |
| transform()      |     |                  |     |                  |
| power_up()       |     |                  |     |                  |
+------------------+     +------------------+     +------------------+
```

### Human-Like Features

| Feature | Implementation |
|---------|---------------|
| **Key press duration** | Gaussian randomization (base 50-100ms, sigma 20ms) |
| **Mouse movement** | Cubic Bezier curve with 2 random control points |
| **Mouse jitter** | Random offset (1-3 pixels) added to each point |
| **Typing speed** | Variable delay per character (60-120 WPM range) |
| **Hesitation** | 10% chance of 50-200ms pause between actions |
| **Combo timing** | Staggered key down/up with 10-30ms gaps |

---

## Server Intel Module

Queries BYOND game servers via the world.Topic() protocol over raw TCP.

```
+-----------------+     +-----------------+     +-----------------+
|   TopicQuerier  |     |  BYOND Protocol |     |   Monitoring    |
|   ============  |     |  ============== |     |   ===========   |
|                 |     |                 |     |                 |
| query_server()  |     | Raw TCP socket  |     | Background      |
| get_player_list()|    | Packet builder  |     | threads per     |
| find_du_servers()|    | Response parser |     | server          |
|                 |     |                 |     |                 |
| monitor_        |     | Type bytes:     |     | Configurable    |
| popularity()    |     | 0x2A = float    |     | interval (60s)  |
|                 |     | 0x06 = string   |     |                 |
| stop_monitor()  |     | 0x00 = null     |     | Callbacks for   |
|                 |     |                 |     | player count    |
| get_popularity_ |     | Packet format:  |     | changes         |
| history()       |     | 0x00 0x83 +     |     |                 |
|                 |     | 2-byte length + |     |                 |
| ServerInfo      |     | query + 0x00    |     |                 |
| dataclass       |     |                 |     |                 |
+-----------------+     +-----------------+     +-----------------+
```

---

## Data Flow

Here is the complete data flow through the system on every frame:

```
Frame N (33ms @ 30 FPS)
========================

    [ScreenCapture] ----> BGR numpy array (frame)
                                |
                                v
                    +---------------------------+
                    |     TemplateMatcher       |
                    |     - health_bar          |
                    |     - energy_bar          |
                    |     - enemy_indicator     |
                    |     - npc_indicator       |
                    |     - chat_box            |
                    |     - menu_button         |
                    |     - training_icon       |
                    +------------+--------------+
                                 |
                    +------------v--------------+
                    |       OCRReader           |
                    |       - read_health()     |
                    |       - read_energy()     |
                    |       - read_chat()       |
                    +------------+--------------+
                                 |
                    +------------v--------------+
                    |     GameState.update()    |
                    |     - health tuple        |
                    |     - energy tuple        |
                    |     - nearby_entities     |
                    |     - chat_messages       |
                    |     - combat_active       |
                    +------------+--------------+
                                 |
                    +------------v--------------+
                    |   GameStateMachine.tick() |
                    |   (rule-based, < 10ms)    |
                    +------------+--------------+
                                 |
                    +------------v--------------+
                    |  LLMStrategist (async)    |
                    |  - Every N seconds        |
                    |  - Non-blocking           |
                    |  - Cached result          |
                    +------------+--------------+
                                 |
                    +------------v--------------+
                    |   InputController         |
                    |   - press_key()           |
                    |   - move_direction()      |
                    |   - use_skill()           |
                    |   - transform()           |
                    +---------------------------+
                                 |
                    +------------v--------------+
                    |   Periodic (every 60s)    |
                    |   - Server intel update   |
                    +---------------------------+
```

---

## Decision Flow: Rule-Based vs LLM

The system uses a **two-tier decision architecture**:

```
+--------------------------------------------------------------+
|                    Decision Flow                              |
|                    =============                              |
|                                                              |
|  EVERY FRAME (33ms)          EVERY N SECONDS (default 5s)   |
|  ------------------          ----------------------------   |
|                                                              |
|  GameStateMachine (rule-based)    LLMStrategist (LLM)       |
|                                                              |
|  - State transitions              - High-level strategy      |
|  - Combat reflexes                - Build planning           |
|  - Flee logic                     - Transformation timing    |
|  - Training selection             - Long-term goals          |
|  - Menu handling                  - Context-aware decisions  |
|                                                              |
|  Latency target: < 10ms           Latency: 500ms - 3s       |
|  Cost: $0                         Cost: ~$0.003/call         |
|                                                              |
|  +-----------------------+     +-------------------------+   |
|  |  When to use rules:   |     |  When to use LLM:       |   |
|  |  - Health < 30% flee  |     |  - Training target      |   |
|  |  - Enemy detected     |     |  - Form to use          |   |
|  |  - Menu open          |     |  - Location to go       |   |
|  |  - State transitions  |     |  - Risk assessment      |   |
|  |  - Basic training     |     |  - Chat response        |   |
|  +-----------------------+     +-------------------------+   |
|                                                              |
|  Both feed into InputController. Rules override LLM on       |
|  high-priority states (FLEEING, DEAD).                       |
|                                                              |
+--------------------------------------------------------------+
```

**Priority resolution:**

1. **State machine actions** always execute first (reflexes)
2. **LLM strategy** is consulted for medium-to-long-term planning
3. If priorities conflict, the state machine wins on combat/flee decisions
4. The LLM can suggest training targets, transformation timing, and exploration goals
5. Low-priority LLM suggestions (priority < 4) are skipped during active combat
