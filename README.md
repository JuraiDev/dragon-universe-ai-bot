<div align="center">

<!--
    ╔═══════════════════════════════════════════════════════════════════════╗
    ║                                                                       ║
    ║      ██████╗ ██████╗  █████╗  ██████╗  ██████╗ ███╗   ██╗             ║
    ║      ██╔══██╗██╔══██╗██╔══██╗██╔════╝ ██╔═══██╗████╗  ██║             ║
    ║      ██║  ██║██████╔╝███████║██║  ███╗██║   ██║██╔██╗ ██║             ║
    ║      ██║  ██║██╔══██╗██╔══██║██║   ██║██║   ██║██║╚██╗██║             ║
    ║      ██████╔╝██║  ██║██║  ██║╚██████╔╝╚██████╔╝██║ ╚████║             ║
    ║      ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝ ╚═════╝  ╚═════╝ ╚═╝  ╚═══╝             ║
    ║                                                                       ║
    ║           ██╗   ██╗███╗   ██╗██╗██╗   ██╗███████╗██████╗ ███████╗     ║
    ║           ██║   ██║████╗  ██║██║██║   ██║██╔════╝██╔══██╗██╔════╝     ║
    ║           ██║   ██║██╔██╗ ██║██║██║   ██║█████╗  ██████╔╝███████╗     ║
    ║           ██║   ██║██║╚██╗██║██║╚██╗ ██╔╝██╔══╝  ██╔══██╗╚════██║     ║
    ║           ╚██████╔╝██║ ╚████║██║ ╚████╔╝ ███████╗██║  ██║███████║     ║
    ║            ╚═════╝ ╚═╝  ╚═══╝╚═╝  ╚═══╝  ╚══════╝╚═╝  ╚═╝╚══════╝     ║
    ║                                                                       ║
    ║                    AI-Powered Dragon Universe Bot                     ║
    ║              V3 — Direct Memory Access Architecture                   ║
    ║                                                                       ║
    ╚═══════════════════════════════════════════════════════════════════════╝
-->

<h1>
  <img src="https://img.shields.io/badge/DRAGON-UNIVERSE-crimson?style=for-the-badge" alt="Dragon Universe"/>
  <img src="https://img.shields.io/badge/AI-AUTOMATION-blue?style=for-the-badge" alt="AI Automation"/>
</h1>

<p align="center">
  <strong>An intelligent automation system for the BYOND <em>Dragon Universe</em> game — powered by direct memory access, finite-state machines, and large language models.</strong>
</p>

<p align="center">
  <a href="#"><img src="https://img.shields.io/badge/python-3.10%2B-blue?style=flat-square&logo=python" alt="Python 3.10+"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-PROPRIETARY-red?style=flat-square" alt="License: Proprietary"></a>
  <a href="#"><img src="https://img.shields.io/badge/code%20style-black-000000?style=flat-square" alt="Code style: black"></a>
  <a href="#"><img src="https://img.shields.io/badge/tests-pytest-yellow?style=flat-square" alt="Tests: pytest"></a>
  <a href="#"><img src="https://img.shields.io/github/v/release/JuraiDev/dragon-universe-ai-bot?style=flat-square" alt="Release"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick Start</a> •
  <a href="#what-is-this">Features</a> •
  <a href="#architecture">Architecture</a> •
  <a href="#configuration">Configuration</a> •
  <a href="#controls--safety">Safety</a> •
  <a href="#faq">FAQ</a> •
  <a href="docs/API.md">API</a> •
  <a href="docs/ARCHITECTURE.md">Deep Dive</a>
</p>

</div>

---

## What is this?

**Dragon Universe AI Bot V3** is a sophisticated automation framework for the BYOND *Dragon Universe* game. It reads game state **directly from process memory** — no screenshots, no computer vision, no OCR. The result is faster, more accurate, and completely immune to UI changes.

Think of it as your personal Z-fighter training partner: it reads your exact health/ki/BP/tier values from memory, detects enemies, trains efficiently, fights intelligently, and adapts its strategy on the fly. Every input is randomized to look human-like, and every decision is logged for transparency.

> **No screenshots. No CV. Direct memory access.**

### Feature Grid

| | Feature | Description |
|---|---------|-------------|
| :brain: | **Direct Memory Access** | Reads exact health, ki, BP, tier, and stats from process memory — zero latency, zero errors |
| :zap: | **Pointer Chain Resolution** | Follows multi-level pointer chains to locate values regardless of game restarts |
| :mag: | **Signature Scanning** | Automatically finds memory offsets using byte-pattern scanning |
| :zap: | **State Machine Reflexes** | Sub-10ms rule-based decisions for combat, fleeing, training, and recovery |
| :robot: | **LLM Strategist** | Claude/GPT-powered strategic advisor with exact memory values in every prompt |
| :bar_chart: | **Embedded Game Database** | Full race data, transformations, training efficiency formulas, and build orders |
| :computer_mouse: | **Human-Like Input** | Bezier-curve mouse movement, randomized keypress timing, variable typing speed |
| :globe_with_meridians: | **Server Intelligence** | BYOND Topic protocol queries — track server popularity and find active servers |
| :chart_with_upwards_trend: | **Streamlit Dashboard** | Real-time memory state viewer, performance graphs, decision log, and settings |

---

## Architecture

```
                    +-------------------------------------+
                    |    Dragon Universe AI Bot V3         |
                    |    =========================         |
                    +------------------+------------------+
                                       |
         +-----------------------------+-----------------------------+
         |                             |                             |
         v                             v                             v
   +----------+               +--------------+               +-----------+
   |  Memory  |               |     Brain    |               |   Input   |
   |  Module  |<------------->|    Module    |<------------->|  Module   |
   +-----+----+               +------+-------+               +-----+-----+
         |                           |                             |
   +-----+------+             +------+-------+                   |
   | Process    |             | State Machine|                   |
   | Scanner    |             | (transitions)|                   |
   | (Win32 API)|             +------+-------+                   |
   +-----+------+             +------+-------+             +-----+-------+
   | Pointer    |             | LLM Strategist|            | PyDirectInput|
   | Chain      |             | (Claude/GPT) |            |  + Win32     |
   | Resolver   |             +------+-------+            +-------------+
   +-----+------+             +------+-------+
   | Signature  |             | Game State DB|
   | Scanner    |             | (dataclass)  |
   +------------+             +--------------+
   | State      |
   | Extractor  |
   +------------+

   +===============================================================+
   |  Data Flow (every frame, ~33ms @ 30 FPS)                      |
   |  -----------------------------------------------------------  |
   |  1. Read process memory --> 2. Extract state values           |
   |  3. Update GameState   --> 4. Update FSM                      |
   |  5. Query LLM (async)  --> 6. Execute actions                 |
   |  7. Plugin hooks       --> 8. Telemetry export                |
   +===============================================================+
```

### V3 vs V2

| | V2 (Screenshot) | V3 (Memory) |
|---|---|---|
| State detection | Screen capture + OCR (slow, error-prone) | Direct memory read (instant, exact) |
| Health/ki reading | PaddleOCR text extraction (~200ms) | ReadInt32 from memory (<1ms) |
| Enemy detection | Template matching on screenshots | Read entity list from memory |
| Chat reading | OCR on chat region | Read string buffer from memory |
| Dependencies | bettercam, mss, opencv-python, paddleocr | None (uses built-in Win32 API) |
| Accuracy | Affected by UI themes, overlays, resolution | Exact values, UI-independent |
| CPU usage | High (image processing + OCR) | Minimal (raw memory reads) |
| Startup | ~5s (model loading) | ~1s (process attach + calibration) |

---

## Quick Start

### Prerequisites

- **Windows 10/11** (the game runs via BYOND on Windows)
- **Python 3.10+**
- **BYOND** installed with *Dragon Universe* running
- **Administrator privileges** (for process memory access)

### 1. Clone the repository

```bash
git clone https://github.com/JuraiDev/dragon-universe-ai-bot.git
cd dragon-universe-ai-bot
```

### 2. Create a virtual environment

```bash
python -m venv .venv
.venv\Scripts\activate  # Windows
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

> **V3 Note:** No GPU required. No PaddleOCR, no OpenCV. Just Python + Win32 API.

### 4. Diagnose your setup

```bash
python tools/diagnose.py
```

This checks:
- BYOND / dreamseeker.exe is running
- Process can be opened for memory reading
- Required Python packages are installed

### 5. Find memory offsets

```bash
python tools/find_offsets.py
```

This scans the game process for known byte signatures and builds a calibration file (`offsets.json`) with all memory addresses. Save the output — you'll need it.

> **Offsets only need to be found once per game version.** After a game update, re-run this tool.

### 6. Launch the bot

```bash
# Standard run (with calibration)
python du_bot.py --calibration offsets.json

# Debug mode (verbose logging)
python du_bot.py --calibration offsets.json --debug

# Rule-based only (no LLM calls -- free!)
python du_bot.py --calibration offsets.json --no-llm

# Custom config
python du_bot.py --config my_config.yaml --calibration offsets.json

# With dashboard
python du_bot.py --calibration offsets.json --dashboard
```

**Emergency stop:** Press **F12** at any time to immediately halt all input.

---

## Configuration

All settings live in `config.yaml`. Key options:

| Section | Option | Default | Description |
|---------|--------|---------|-------------|
| Core | `fps` | 30 | Target frames per second for the main loop |
| Core | `human_likeness` | `"high"` | Input randomization level: `low` / `medium` / `high` |
| Core | `llm_model` | `"claude-sonnet-4-20250514"` | Primary LLM model identifier |
| Core | `training_preference` | `"auto"` | Preferred training: `auto` / `leech` / `time_chamber` / `shadow_spar` |
| Brain | `brain.llm_strategy_interval_seconds` | 5 | Seconds between LLM strategy calls |
| Brain | `brain.combat_health_threshold` | 0.3 | Flee when health drops below this fraction |
| Memory | `memory.process_name` | `"dreamseeker.exe"` | Process name to attach to |
| Memory | `memory.calibration_file` | `"offsets.json"` | Default calibration file path |
| Safety | `emergency_stop_key` | `"f12"` | Key to immediately halt all input |
| Safety | `afk_timeout_minutes` | 5 | Auto-pause after this many minutes without human input |
| Server | `server_intel.enabled` | `true` | Enable BYOND server monitoring |
| Server | `server_intel.monitor_interval_seconds` | 60 | Seconds between server status checks |
| Logging | `logging.level` | `"INFO"` | Log level: `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| Logging | `logging.max_log_files` | 10 | Number of session logs to retain |

### Key Bindings

The bot uses your game's key bindings from `config.yaml`:

| Action | Default Key |
|--------|-------------|
| Move Up/Down/Left/Right | `W` / `S` / `A` / `D` |
| Fly | `Space` |
| Descend | `Shift` |
| Interact | `Enter` |
| Cancel/Menu | `Esc` |
| Target Lock | `Tab` |
| Skills | `F1` - `F10` |
| Transform | `F` |
| Power Up | `P` |
| Command | `;` |

---

## Controls & Safety

- **F12** — Emergency stop (releases all keys, pauses all input)
- **Ctrl+C** — Graceful shutdown (saves telemetry, releases keys)
- The bot will not send input if the game window is not focused
- Safety checks prevent input when Windows UAC or admin dialogs are visible
- All keypress durations are randomized (±15% jitter) to appear human

---

## Development

### Running Tests

```bash
# All tests
pytest

# Exclude slow tests
pytest -m "not slow"

# Exclude memory tests (Windows-only)
pytest -m "not memory"

# Coverage
pytest --cov=core --cov=brain --cov=memory --cov-report=term-missing
```

### Project Structure

```
dragon-universe-ai-bot/
├── core/               # Orchestrator, config, logging, telemetry, plugins
│   ├── orchestrator.py
│   ├── config.py
│   ├── logger.py
│   ├── telemetry.py
│   └── plugin_system.py
├── memory/             # V3: Process memory reading (NEW)
│   ├── process_scanner.py
│   ├── pointer_chain.py
│   ├── signature_scanner.py
│   └── state_extractor.py
├── brain/              # Decision making (FSM + LLM)
│   ├── decision_router.py
│   ├── game_state.py
│   ├── llm_agent.py
│   └── state_machine.py
├── input/              # Human-like input automation
│   └── controller.py
├── knowledge/          # Game data (races, skills, builds)
│   ├── game_db.py
│   └── strategies.py
├── server_intel/       # BYOND server queries
│   └── topic_query.py
├── dashboard/          # Streamlit real-time dashboard
│   └── app.py
├── plugins/            # Plugin hooks (anti-afk, auto-loot, etc.)
├── tools/              # CLI utilities
│   ├── diagnose.py
│   └── find_offsets.py
├── tests/              # Test suite
├── docs/               # Documentation
│   ├── ARCHITECTURE.md
│   ├── API.md
│   └── TROUBLESHOOTING.md
├── du_bot.py           # Entry point
├── config.yaml         # Default configuration
├── pyproject.toml
├── requirements.txt
├── LICENSE
└── README.md
```

### Linting & Formatting

```bash
# Format code
black core/ brain/ memory/ input/ knowledge/ server_intel/ dashboard/ tests/

# Lint
ruff check .

# Type check
mypy core/ brain/ memory/ input/

# Pre-commit hooks
pre-commit run --all-files
```

---

## FAQ

**Q: Do I need a GPU?**
A: No. V3 does not use any image processing or OCR. A CPU-only system is sufficient.

**Q: Does this work on Linux or macOS?**
A: The bot itself is cross-platform Python, but the memory reading module requires Windows APIs. You can develop and run tests on any platform, but the bot only functions against the BYOND Windows client.

**Q: Is this aimbots / wallhacks?**
A: No. The bot reads your own game state (health, ki, BP) to make decisions about training and combat. It does not modify game memory, teleport, or see through walls. It only reads and reacts like a skilled player would.

**Q: Will I get banned?**
A: This is a BYOND game, not a modern anti-cheat-protected title. The bot reads memory (like any process monitor) and sends keyboard input (like any macro tool). However, any automation tool carries risk. Use responsibly and never leave it unattended for extended periods.

**Q: How accurate is the memory reading?**
A: Exact. You get the precise integer values the game uses internally. No OCR errors, no template matching uncertainty, no visual noise.

**Q: What happens when the game updates?**
A: Pointer chains may shift after game updates. Re-run `tools/find_offsets.py` to re-calibrate. The process typically takes under 30 seconds.

**Q: Do I need API keys?**
A: Only if you want the LLM strategist. The bot works entirely offline with its rule-based state machine using `--no-llm`.

---

## License

**Proprietary Gaines Games License**

Copyright (c) 2025 Kevon Gaines (JuraiDev). All rights reserved.

This software is proprietary and confidential. Unauthorized copying,
distribution, modification, or use is strictly prohibited without prior
written consent. See [LICENSE](LICENSE) for full terms.

---

## Contributing

Contributions are currently managed through private collaboration. See
[CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

---

<p align="center">
  <strong>Built with 💪 by Gaines Games</strong><br/>
  <em>Reading memory, not screenshots.</em>
</p>
