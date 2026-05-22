# API Reference

> Complete module API reference for the Dragon Universe AI Bot.

## Table of Contents

- [Core Module](#core-module)
- [Vision Module](#vision-module)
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

# Start the main loop (blocks until interrupted)
orchestrator.start()

# Stop gracefully
orchestrator.stop()

# Get current status
status = orchestrator.get_status()
print(status)
```

#### `DUOrchestrator(config_path: str = "config.yaml")`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `config_path` | `str` | `"config.yaml"` | Path to YAML configuration file |

**Attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `config` | `Config` | Configuration manager |
| `logger` | `logging.Logger` | Structured logger |
| `input_controller` | `InputController` | Human-like input handler |
| `server_querier` | `TopicQuerier` | BYOND server intelligence |
| `screen_capture` | `ScreenCapture` | Screen capture (initialized externally) |
| `template_matcher` | `TemplateMatcher` | Template matching (initialized externally) |
| `ocr_reader` | `OCRReader` | OCR text reader (initialized externally) |
| `game_state` | `GameState` | Current game state (initialized externally) |
| `state_machine` | `GameStateMachine` | Finite state machine (initialized externally) |
| `llm_strategist` | `LLMStrategist` | LLM advisor (initialized externally) |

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

#### `Config(config_path: str = "config.yaml")`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `config_path` | `str` | `"config.yaml"` | Path to YAML configuration file |

**Key Properties:**

| Property | Type | Description |
|----------|------|-------------|
| `fps` | `int` | Target frames per second |
| `llm_model` | `str` | LLM model identifier |
| `human_likeness` | `str` | Randomization level (`low`/`medium`/`high`) |
| `game_window_title` | `str` | Window title substring for detection |
| `emergency_stop_key` | `str` | Emergency stop key name |
| `afk_timeout_minutes` | `int` | AFK timeout in minutes |
| `template_threshold` | `float` | Template matching threshold (0.0-1.0) |
| `ocr_confidence` | `float` | OCR confidence threshold (0.0-1.0) |
| `training_preference` | `str` | Preferred training method |

**Methods:**

| Method | Parameters | Returns | Description |
|--------|-----------|---------|-------------|
| `get(key, default)` | `str`, `Any` | `Any` | Get config value with dot notation |
| `set(key, value)` | `str`, `Any` | `None` | Set config value with dot notation |
| `to_dict()` | — | `dict` | Deep copy of full configuration |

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
mod_logger = get_logger("vision.capture")
mod_logger.info("Capture started")
```

#### `setup_logging(log_dir, level, max_log_files, console)`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `log_dir` | `str` | `"logs"` | Directory for log files |
| `level` | `str` | `"INFO"` | Logging level |
| `max_log_files` | `int` | `10` | Maximum log files to retain |
| `console` | `bool` | `True` | Also log to stdout |

---

## Vision Module

### `vision.capture` — ScreenCapture

```python
from vision import ScreenCapture

cap = ScreenCapture(target_fps=30)
cap.start()

# Get latest frame
frame = cap.get_latest_frame()  # BGR numpy array or None

# Auto-detect game window
region = cap.get_game_window_region()  # (x, y, w, h) or None

# Check status
print(cap.is_running)  # bool
print(cap.backend)     # "bettercam", "mss", or "none"

cap.stop()

# Context manager
with ScreenCapture(target_fps=30) as cap:
    frame = cap.get_latest_frame()
```

**Constructor:** `ScreenCapture(target_fps=30, region=None)`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `target_fps` | `int` | `30` | Desired capture framerate |
| `region` | `tuple` | `None` | Manual capture region `(x, y, w, h)` |

**Methods:**

| Method | Returns | Description |
|--------|---------|-------------|
| `start()` | `None` | Start background capture thread |
| `stop()` | `None` | Stop capture and release resources |
| `get_latest_frame()` | `np.ndarray | None` | Latest BGR frame `(H, W, 3)` |
| `get_game_window_region()` | `tuple | None` | Auto-detected window bounds |

---

### `vision.matcher` — TemplateMatcher, MatchResult

```python
from vision import TemplateMatcher, MatchResult

matcher = TemplateMatcher("assets/templates")
matcher.load_default_templates()

# Find all matches
results: list[MatchResult] = matcher.find("health_bar", frame, threshold=0.8)
for r in results:
    print(f"Found at ({r.x}, {r.y}) with confidence {r.confidence}")

# Find best single match
best: MatchResult | None = matcher.find_single("enemy_indicator", frame)

# Multi-scale matching (for different resolutions)
results = matcher.find_scaled("menu_button", frame,
                               scales=(0.8, 0.9, 1.0, 1.1, 1.2))

# Load custom template
matcher.load_template("my_ui", path="custom.png", region=(0, 0, 400, 300))

# Check loaded templates
print(matcher.loaded_templates)  # ["health_bar", "energy_bar", ...]
print(matcher.has_template("health_bar"))  # True
```

**Constructor:** `TemplateMatcher(templates_dir="assets/templates")`

**MatchResult** (named tuple):

| Field | Type | Description |
|-------|------|-------------|
| `x` | `int` | Top-left X coordinate |
| `y` | `int` | Top-left Y coordinate |
| `w` | `int` | Width of matched region |
| `h` | `int` | Height of matched region |
| `confidence` | `float` | Match score (0.0-1.0) |
| `center` | `tuple[int, int]` | Center point `(cx, cy)` |

**Methods:**

| Method | Returns | Description |
|--------|---------|-------------|
| `load_template(name, path, region)` | `bool` | Load a template image |
| `load_default_templates()` | `int` | Load all default templates |
| `has_template(name)` | `bool` | Check if template is loaded |
| `find(name, frame, threshold)` | `list[MatchResult]` | Find all occurrences |
| `find_single(name, frame, threshold)` | `MatchResult | None` | Find best match |
| `find_scaled(name, frame, scales, threshold)` | `list[MatchResult]` | Multi-scale search |

---

### `vision.ocr_reader` — OCRReader

```python
from vision import OCRReader

ocr = OCRReader(use_gpu=True, lang="en")

# Read health
health = ocr.read_health(frame)        # (current, max) or None

# Read energy
energy = ocr.read_energy(frame)        # (current, max) or None

# Read chat
chat_lines = ocr.read_chat(frame)      # ["message1", "message2"]

# Read nearby names
names = ocr.read_nearby_names(frame)   # ["Player1", "NPC_Guard"]

# Generic region OCR
text = ocr.read_region(frame, x=20, y=20, w=250, h=40)

# Check readiness
print(ocr.is_ready())  # True if PaddleOCR initialized
```

**Constructor:** `OCRReader(use_gpu=True, lang="en")`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `use_gpu` | `bool` | `True` | Request GPU acceleration (falls back to CPU) |
| `lang` | `str` | `"en"` | Recognition language |

**Default Regions** (configurable per-resolution):

| Region | Default `(x, y, w, h)` | Purpose |
|--------|------------------------|---------|
| Health | `(20, 20, 250, 40)` | Health bar text |
| Energy | `(20, 65, 250, 40)` | Energy/ki bar text |
| Chat | `(20, 600, 500, 160)` | Chat box messages |
| Nearby | `(1100, 50, 200, 500)` | Nearby player/NPC list |

**Methods:**

| Method | Returns | Description |
|--------|---------|-------------|
| `read_region(frame, x, y, w, h)` | `str` | OCR on a specific region |
| `read_health(frame, region)` | `tuple | None` | Parse health values |
| `read_energy(frame, region)` | `tuple | None` | Parse energy values |
| `read_chat(frame, region)` | `list[str]` | Read chat messages |
| `read_nearby_names(frame, region)` | `list[str]` | Read nearby entity names |
| `is_ready()` | `bool` | Whether OCR engine is initialized |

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

# Update from vision
gs.update_from_vision(
    health=(800, 1000),
    energy=(350, 500),
    entities=[
        Entity(name="Goblin", type_="enemy", distance=5.0, health_pct=0.6),
        Entity(name="Player2", type_="player", distance=12.0),
    ],
    combat=True,
)

# Access computed properties
print(gs.health_pct)        # 0.8
print(gs.energy_pct)        # 0.7
print(gs.is_alive)          # True
print(gs.strongest_nearby_enemy)  # Entity("Goblin", ...)

# Serialize for logging (excludes large frame)
data = gs.to_dict()
```

#### `GameState` dataclass

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `timestamp` | `float` | `time.time()` | State snapshot time |
| `screen` | `np.ndarray` | Zeros | Latest BGR frame |
| `health` | `tuple[int, int]` | `(100, 100)` | `(current, max)` health |
| `energy` | `tuple[int, int]` | `(100, 100)` | `(current, max)` energy |
| `location` | `str` | `"Unknown"` | Inferred location name |
| `nearby_entities` | `list[Entity]` | `[]` | Detected players, NPCs, enemies |
| `chat_messages` | `list[str]` | `[]` | Recent chat lines |
| `current_transform` | `str` | `""` | Active transformation name |
| `current_state` | `str` | `"IDLE"` | FSM state name |
| `tier` | `int` | `1` | Current tier (1-50+) |
| `bp` | `int` | `0` | Battle power |
| `race` | `str` | `"Unknown"` | Player race |
| `combat_active` | `bool` | `False` | In combat? |
| `in_menu` | `bool` | `False` | Menu open? |
| `is_flying` | `bool` | `False` | Flying? |

#### `Entity` dataclass

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | `str` | required | Display name |
| `type_` | `str` | required | `"player"`, `"npc"`, or `"enemy"` |
| `distance` | `float` | required | Distance in tiles/pixels |
| `health_pct` | `float | None` | `None` | Health fraction (0.0-1.0) |
| `x` | `int` | `0` | Screen X coordinate |
| `y` | `int` | `0` | Screen Y coordinate |

#### `CombatDecision` dataclass

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `action` | `str` | `"idle"` | Combat verb |
| `target` | `str` | `""` | Target name/ID |
| `abilities` | `list[str]` | `[]` | Ordered ability list |
| `priority` | `int` | `1` | Urgency (1-10) |

#### `Action` dataclass

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `type_` | `str` | required | Action category |
| `params` | `dict[str, Any]` | `{}` | Keyword arguments |
| `timestamp` | `float` | `time.time()` | Creation time |

---

### `brain.state_machine` — GameStateMachine

```python
from brain import GameStateMachine

fsm = GameStateMachine()

# Update every frame with current game state
current_state = fsm.update(game_state)
print(current_state)  # "IDLE", "COMBAT", "FLEEING", etc.

# Get the action for current state
action = fsm.get_priority_action()
print(action.type_)   # "idle", "move", "combat", "train", ...

# Get combat evaluation
combat = fsm.get_combat_decision()
print(combat.action)  # "attack", "defend", "flee"

# Check time in current state
seconds = fsm.get_time_in_state()
```

**Methods:**

| Method | Returns | Description |
|--------|---------|-------------|
| `update(game_state)` | `str` | Evaluate transitions, return current state |
| `get_priority_action()` | `Action` | Highest-priority action for current state |
| `get_combat_decision()` | `CombatDecision` | Structured combat evaluation |
| `get_time_in_state()` | `float` | Seconds since entering current state |
| `current_state` (property) | `str` | Current state name |

---

### `brain.llm_agent` — LLMStrategist, StrategyDecision

```python
from brain import LLMStrategist, StrategyDecision

# Initialize with API key
strategist = LLMStrategist(
    api_key="sk-ant-your-key",      # Or set ANTHROPIC_API_KEY env var
    model="claude-sonnet-4-20250514",
    fallback_model="gpt-4o",
    cache_ttl=15.0,                  # Cache decisions for 15 seconds
)

# Get strategy (non-blocking, returns cached result immediately)
decision = strategist.get_strategy(game_state, history=[])
print(decision.action)      # "train", "combat", "explore", "flee"
print(decision.target)      # Specific target/location
print(decision.reasoning)   # Human-readable explanation
print(decision.priority)    # 1-10 urgency

# Convert to Action
action = decision.to_action()

# Fast rule-based checks (no LLM call)
should_transform = strategist.should_transform(game_state)
training = strategist.choose_training_target(game_state)
combat = strategist.evaluate_combat(game_state)

# Cache management
strategist.clear_cache()
stats = strategist.get_cache_stats()  # {"size": 5, "max_age_seconds": 15}
```

**Constructor:** `LLMStrategist(api_key, model, fallback_model, cache_ttl)`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `api_key` | `str | None` | `None` | API key (or use env var) |
| `model` | `str` | `"claude-sonnet-4-20250514"` | Primary LLM |
| `fallback_model` | `str` | `"gpt-4o"` | Fallback LLM |
| `cache_ttl` | `float | None` | `15.0` | Cache time-to-live (seconds) |

**Methods:**

| Method | Returns | Description |
|--------|---------|-------------|
| `get_strategy(gs, history)` | `StrategyDecision` | Get strategic decision (cached/async) |
| `should_transform(gs)` | `bool` | Fast rule-based transform check |
| `choose_training_target(gs)` | `str` | Recommend training activity |
| `evaluate_combat(gs)` | `CombatDecision` | Rule-based combat evaluation |
| `clear_cache()` | `None` | Clear decision cache |
| `get_cache_stats()` | `dict` | Cache statistics |

---

## Knowledge Module

### `knowledge.game_db` — GameDatabase

```python
from knowledge import GameDatabase

# Race data
race = GameDatabase.get_race_data("Saiyan")
print(race["bp_mod"])           # 2.0
print(race["forms"])             # ["SSJ", "SSJ2", "SSJ3", ...]

# Optimal build
build = GameDatabase.get_optimal_build("Saiyan")
print(build["stats"])            # ["Str", "Dur", "Speed", ...]
print(build["play_style"])       # "Melee burst with transformations"

# Transformations
forms = GameDatabase.get_transformation_priority("Saiyan", bp=1000000)

# Training efficiency
eff = GameDatabase.get_training_efficiency("leech", player_bp=1000, target_bp=3000)
print(eff)  # ~5.0 (optimal ratio)

# Best training method
method = GameDatabase.get_optimal_training_method(
    bp=500000, tier=15, available_methods=["leech", "time_chamber", "train"]
)
print(method)  # "leech"

# Damage calculation
dmg = GameDatabase.get_damage_formula(
    strength=20, force=15, tier=15,
    target_def=10, target_res=8, attack_type="melee"
)

# Ascension cost
cost = GameDatabase.get_ascension_cost(bp_mod=2.0)  # 1_600_000

# List all races
print(GameDatabase.list_races())  # ["Saiyan", "Majin", "Demi-God", ...]

# Form multiplier
mult = GameDatabase.get_form_bp_multiplier("Saiyan", "SSJ")  # 50.0
```

---

### `knowledge.strategies` — StrategyLibrary

```python
from knowledge import StrategyLibrary

# Leveling strategy
actions = StrategyLibrary.get_leveling_strategy(
    current_tier=15, race="Saiyan", play_style="efficient"
)

# Combat rotation
rotation = StrategyLibrary.get_combat_rotation(
    race="Saiyan", form="SSJ2", opponent_type="pvp"
)
print(rotation)  # ["target_lock", "dodge", "heavy_attack", ...]

# Build order
build = StrategyLibrary.get_build_order(race="Majin", goal="pve")

# Next tier target
info = StrategyLibrary.get_next_tier_target(current_tier=25)
print(info["focus_activity"])  # "shadow_spar / meditation"
print(info["estimated_time"])  # "3-4 hours"

# Should ascend?
should = StrategyLibrary.should_ascend(race="Saiyan", bp=2000000, tier=42)
```

---

## Input Module

### `input.controller` — InputController, DU_KEYS

```python
from input import InputController, DU_KEYS

ctrl = InputController(
    randomize=True,          # Human-like randomization
    safety_check=True,       # Verify window before input
    window_title="Dragon Universe",
)

# Focus game window
ctrl.focus_game_window()

# Movement
ctrl.move_direction("up", duration_ms=500)
ctrl.move_direction("left")

# Skills
ctrl.use_skill(1)    # Press F1
ctrl.use_skill(5)    # Press F5

# Transform and power up
ctrl.transform()
ctrl.power_up()

# Command input
ctrl.send_command("say Hello World")

# Mouse
ctrl.move_mouse(500, 300, duration=0.3)
ctrl.click(400, 250)

# Keyboard
ctrl.press_key("enter")
ctrl.press_combo(["ctrl", "c"])
ctrl.type_text("Hello!")

# Safety
print(ctrl.is_emergency_stopped())  # False
ctrl.reset()                         # Release all keys
```

**Constructor:** `InputController(randomize, safety_check, window_title)`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `randomize` | `bool` | `True` | Enable human-like timing randomization |
| `safety_check` | `bool` | `True` | Verify target window before sending input |
| `window_title` | `str | None` | `"Dragon Universe"` | Window title substring |

**DU_KEYS mapping:**

| Key | Value |
|-----|-------|
| `up` / `down` / `left` / `right` | `w` / `s` / `a` / `d` |
| `fly` | `space` |
| `descend` | `shift` |
| `interact` | `enter` |
| `cancel` | `esc` |
| `target_lock` | `tab` |
| `skills` | `[f1, f2, ..., f10]` |
| `transform` | `f` |
| `power_up` | `p` |
| `command` | `;` |

---

## Server Intel Module

### `server_intel.topic_query` — TopicQuerier, ServerInfo

```python
from server_intel import TopicQuerier, ServerInfo

querier = TopicQuerier(timeout=5.0)

# Query server status
status = querier.query_server("192.168.1.100", 5000, query="?status")
print(status.get("players"))

# Get player list
players = querier.get_player_list("192.168.1.100", 5000)
print(players)  # ["Player1", "Player2", ...]

# Discover servers
servers: list[ServerInfo] = querier.find_du_servers()
for s in servers:
    print(f"{s.ip}:{s.port} - {s.title} [{s.players}/{s.max_players}]")

# Monitor popularity
def on_player_change(count, timestamp):
    print(f"Players: {count}")

querier.monitor_popularity("192.168.1.100", 5000,
                            interval=60, callback=on_player_change)

# Stop monitoring
querier.stop_monitor("192.168.1.100", 5000)
querier.stop_all_monitors()

# Get history
history = querier.get_popularity_history("192.168.1.100", 5000)
for entry in history:
    print(f"{entry['timestamp']}: {entry['players']} players")
```

**ServerInfo** (frozen dataclass):

| Field | Type | Description |
|-------|------|-------------|
| `ip` | `str` | Server IP address |
| `port` | `int` | Server port |
| `title` | `str` | Server title |
| `players` | `int` | Current player count |
| `max_players` | `int` | Maximum player slots |
| `host` | `str` | Host BYOND key |

---

## Entry Point

### `du_bot.py` — Main script

```bash
# Standard usage
python du_bot.py

# Debug mode (verbose logging)
python du_bot.py --debug

# Custom config
python du_bot.py --config my_config.yaml

# Rule-based only (no LLM calls)
python du_bot.py --no-llm

# Combined
python du_bot.py --config local.yaml --debug --no-llm
```

| Flag | Description |
|------|-------------|
| `--config PATH` | Path to YAML config (default: `config.yaml`) |
| `--debug` | Enable debug-level logging |
| `--no-llm` | Disable LLM strategic decisions (rule-based only) |

---

## Configuration Reference

Complete `config.yaml` reference:

```yaml
# === Core Settings ===
fps: 30                                    # Target FPS (10-60)
llm_model: "claude-sonnet-4-20250514"      # Primary LLM
human_likeness: "high"                     # low / medium / high

# === Detection Thresholds ===
detection_thresholds:
  template: 0.8                            # 0.0 - 1.0
  ocr_confidence: 0.7                      # 0.0 - 1.0

# === Game Window ===
game_window_title: "Dragon Universe"       # Window title substring
training_preference: "auto"                # auto / leech / time_chamber / shadow_spar

# === Safety ===
emergency_stop_key: "f12"                  # Key to halt input
afk_timeout_minutes: 5                     # Auto-pause timeout

# === Key Bindings ===
key_bindings:
  up: "w"
  down: "s"
  left: "a"
  right: "d"
  fly: "space"
  descend: "shift"
  interact: "enter"
  cancel: "esc"
  target_lock: "tab"
  skills: ["f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10"]
  transform: "f"
  power_up: "p"
  command: ";"

# === API Keys ===
api_keys:
  anthropic: ""                            # sk-ant-...
  openai: ""                               # sk-...

# === Server Intel ===
server_intel:
  enabled: true
  monitor_interval_seconds: 60
  default_server_ip: ""                    # Leave empty for auto-discovery
  default_server_port: 5000

# === Vision ===
vision:
  capture_backend: "bettercam"             # bettercam / mss
  use_gpu_for_ocr: true                    # GPU -> CPU fallback
  templates_dir: "assets/templates"

# === Brain ===
brain:
  llm_strategy_interval_seconds: 5         # Seconds between LLM calls
  max_chat_history: 20                     # Chat messages to keep
  combat_health_threshold: 0.3             # Flee below 30% health

# === Logging ===
logging:
  level: "INFO"                            # DEBUG / INFO / WARNING / ERROR
  log_dir: "logs"
  max_log_files: 10
```
