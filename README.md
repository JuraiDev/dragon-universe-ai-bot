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
    ║                                                                       ║
    ╚═══════════════════════════════════════════════════════════════════════╝
-->

<h1>
  <img src="https://img.shields.io/badge/DRAGON-UNIVERSE-crimson?style=for-the-badge" alt="Dragon Universe"/>
  <img src="https://img.shields.io/badge/AI-AUTOMATION-blue?style=for-the-badge" alt="AI Automation"/>
</h1>

<p align="center">
  <strong>An intelligent automation system for the BYOND <em>Dragon Universe</em> game — powered by computer vision, finite-state machines, and large language models.</strong>
</p>

<p align="center">
  <a href="#"><img src="https://img.shields.io/badge/python-3.10%2B-blue?style=flat-square&logo=python" alt="Python 3.10+"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="License: MIT"></a>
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

**Dragon Universe AI Bot** is a sophisticated automation framework for the BYOND *Dragon Universe* game. It uses real-time **computer vision** (screen capture + OCR), a **finite-state machine** for reflex decisions, and an **LLM strategist** (Claude/GPT) for deep strategic planning — all working together to create an AI that actually understands the game.

Think of it as your personal Z-fighter training partner: it watches the screen, reads your health/energy, detects enemies, trains efficiently, fights intelligently, and adapts its strategy on the fly. Every input is randomized to look human-like, and every decision is logged for transparency.

### Feature Grid

| | Feature | Description |
|---|---------|-------------|
| :movie_camera: | **Real-Time Screen Vision** | 30 FPS screen capture with BetterCam (Desktop Duplication API) + MSS fallback |
| :mag: | **Template Matching** | OpenCV NCC-based UI detection for health bars, enemies, chat, menus |
| :brain: | **OCR Text Reading** | PaddleOCR reads health, energy, and chat messages directly from the screen |
| :zap: | **State Machine Reflexes** | Sub-10ms rule-based decisions for combat, fleeing, training, and recovery |
| :robot: | **LLM Strategist** | Claude/GPT-powered strategic advisor with embedded game knowledge |
| :bar_chart: | **Embedded Game Database** | Full race data, transformations, training efficiency formulas, and build orders |
| :computer_mouse: | **Human-Like Input** | Bezier-curve mouse movement, randomized keypress timing, variable typing speed |
| :globe_with_meridians: | **Server Intelligence** | BYOND Topic protocol queries — track server popularity and find active servers |

---

## Architecture

```
                    +-------------------------------------+
                    |         Dragon Universe AI Bot       |
                    |         ====================         |
                    +------------------+------------------+
                                       |
         +-----------------------------+-----------------------------+
         |                             |                             |
         v                             v                             v
   +----------+               +--------------+               +-----------+
   |  Vision  |               |     Brain    |               |   Input   |
   |  Module  |<------------->|    Module    |<------------->|  Module   |
   +-----+----+               +------+-------+               +-----+-----+
         |                           |                             |
   +-----+------+             +------+-------+                   |
   | Capture    |             | State Machine|                   |
   | (BetterCam |             | (transitions)|                   |
   |  / MSS)    |             +------+-------+                   |
   +-----+------+             +------+-------+             +-----+-------+
   | Template   |             | LLM Strategist|            | PyDirectInput|
   | Matcher    |             | (Claude/GPT) |            |  + Win32     |
   | (OpenCV)   |             +------+-------+            +-------------+
   +-----+------+             +------+-------+
   | OCR        |             | Game State DB|
   | (PaddleOCR)|             | (dataclass)  |
   +------------+             +--------------+

   +===============================================================+
   |  Data Flow (every frame, ~33ms @ 30 FPS)                      |
   |  -----------------------------------------------------------  |
   |  1. Capture screen --> 2. Detect templates                    |
   |  3. Read OCR text  --> 4. Update GameState                    |
   |  5. Update FSM     --> 6. Query LLM (async)                   |
   |  7. Execute actions --> 8. Periodic server intel              |
   +===============================================================+
```

---

## Quick Start

### Prerequisites

- **Windows 10/11** (the game runs via BYOND on Windows)
- **Python 3.10+**
- **BYOND** installed with *Dragon Universe* running
- **GPU** recommended for PaddleOCR (falls back to CPU)

### 1. Clone the repository

```bash
git clone https://github.com/JuraiDev/dragon-universe-ai-bot.git
cd dragon-universe-ai-bot
```

### 2. Create a virtual environment

```bash
python -m venv .venv
.venv\Scripts\activate  # Windows
# or: source .venv/bin/activate  # Linux/macOS (dev only)
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure your settings

```bash
# Edit config.yaml with your API keys and preferences
copy config.yaml config.local.yaml
notepad config.local.yaml
```

Add your LLM API keys:
```yaml
api_keys:
  anthropic: "sk-ant-your-key-here"   # Recommended (Claude)
  openai: "sk-your-key-here"          # Fallback (GPT-4o)
```

### 5. Launch the bot

```bash
# Standard run
python du_bot.py

# Debug mode (verbose logging)
python du_bot.py --debug

# Rule-based only (no LLM calls -- free!)
python du_bot.py --no-llm

# Custom config
python du_bot.py --config config.local.yaml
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
| Detection | `detection_thresholds.template` | 0.8 | Minimum template match confidence (0.0-1.0) |
| Detection | `detection_thresholds.ocr_confidence` | 0.7 | Minimum OCR text confidence (0.0-1.0) |
| Safety | `emergency_stop_key` | `"f12"` | Key to immediately halt all input |
| Safety | `afk_timeout_minutes` | 5 | Auto-pause after this many minutes without human input |
| Vision | `vision.capture_backend` | `"bettercam"` | Screen capture: `bettercam` or `mss` |
| Vision | `vision.use_gpu_for_ocr` | `true` | Use GPU for PaddleOCR (falls back to CPU) |
| Brain | `brain.llm_strategy_interval_seconds` | 5 | Seconds between LLM strategy calls |
| Brain | `brain.combat_health_threshold` | 0.3 | Flee when health drops below this fraction |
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
| Command | `;` (semicolon) |

---

## Controls & Safety

| Feature | How It Works | Default |
|---------|-------------|---------|
| **Emergency Stop** | Press `F12` -- immediately halts all keyboard/mouse input | Active |
| **Window Verification** | Input is only sent when the BYOND window is active | Enabled |
| **AFK Timeout** | Auto-pauses automation after 5 min of no human input | 5 min |
| **Human Randomization** | Keypress timing, mouse curves, and delays are randomized | High |
| **Graceful Shutdown** | `Ctrl+C` releases all held keys and stops cleanly | -- |
| **Demo Mode** | Runs without input if `pydirectinput` is missing | Auto |
| **LLM Disable Flag** | `--no-llm` runs rule-based only, zero API cost | CLI flag |

---

## How the Metagame Works

The bot doesn't just mash buttons -- it **understands** Dragon Universe's metagame:

1. **Training Optimization**: The embedded `GameDatabase` knows every race's multipliers and the efficiency of each training method. It picks `leech` (5x) when a stronger player is nearby, falls back to `time_chamber` (4x), `shadow_spar` (2.5x), `meditation` (1.5x), or basic `train` (1x) based on what's available and your tier.

2. **Combat Intelligence**: The state machine evaluates threats every frame. At >80% health it goes all-out with combos and target lock. At 50-80% it plays defensively with dodging and regeneration. Below 30% it flees. The LLM adds strategic depth: timing transformations, choosing targets, and adapting to chat intel.

3. **Race Awareness**: The strategist knows Saiyans should prioritize Str/Dur for Zenkai, Frost Lords should speed-stack for hit-and-run, and Bio-Androids should leverage regeneration. Build orders and combat rotations are race-specific.

4. **Transformation Timing**: The LLM knows your race's forms (SSJ -> SSJ2 -> SSJ3 -> SSJG -> SSJB -> UI for Saiyans) and advises when to transform based on combat pressure and your current BP.

---

## Screenshots

> :camera: *Screenshots coming soon -- check the [Discussions](https://github.com/JuraiDev/dragon-universe-ai-bot/discussions) tab for community-submitted screenshots!*

| Mode | Preview |
|------|---------|
| Training Mode | *Screenshot placeholder* |
| Combat Mode | *Screenshot placeholder* |
| Debug Overlay | *Screenshot placeholder* |

---

## FAQ

**Q: Is this allowed by the game? Will I get banned?**
> A: This tool uses screen reading and simulated input -- the same techniques as macro software. Use at your own risk. The human-like randomization and window-only input help reduce detection, but no automation is 100% undetectable. We recommend using `--no-llm` (pure rule-based) for the lowest profile.

**Q: Does it work on Linux or macOS?**
> A: The core Python code is cross-platform, but the game (BYOND) and input automation (`pydirectinput`, `win32gui`) require Windows. You can run the vision and brain modules on other platforms for development/testing.

**Q: How much does the LLM cost to run?**
> A: Strategy calls happen every 5 seconds by default. Each Claude API call costs ~$0.003-$0.005. That's roughly **$2-5 per hour** of active use. Use `--no-llm` for zero-cost rule-based operation.

**Q: What resolution does the game need to be?**
> A: Any resolution works. The template matcher supports multi-scale matching (`find_scaled`), and OCR regions are configurable in `ocr_reader.py`. Default regions are optimized for 1280x720 and 1920x1080.

**Q: Can it handle multiple enemies?**
> A: The state machine detects enemies via template matching and prioritizes the closest threat (`strongest_nearby_enemy`). The LLM strategist receives a count of nearby entities and can recommend fleeing when outnumbered.

**Q: How do I add custom templates?**
> A: Take screenshots of the UI elements you want to detect, save them as PNG in `assets/templates/`, and load them via `TemplateMatcher.load_template("my_template")`. Use the same dimensions as your game resolution for best results.

**Q: Why is the bot not detecting the game window?**
> A: The window title must contain "Dragon Universe" or "BYOND". Check with `config.yaml` -> `game_window_title`. Run with `--debug` to see window detection logs. Some BYOND skins use custom titles -- adjust the setting accordingly.

**Q: Can I contribute a new race's data?**
> A: Absolutely! Add race data to `knowledge/game_db.py` (`RACES` dict) and combat rotations to `knowledge/strategies.py` (`COMBAT_ROTATIONS` dict). See [CONTRIBUTING.md](CONTRIBUTING.md) for details.

---

## Contributing

We welcome contributions! Whether it's new race data, better combat strategies, bug fixes, or documentation improvements -- every PR helps.

Quick start for contributors:

```bash
# Fork and clone
git clone https://github.com/YOUR_NAME/dragon-universe-ai-bot.git
cd dragon-universe-ai-bot

# Install dev dependencies
pip install -r requirements.txt
pip install black ruff pytest

# Run code formatting
black .
ruff check . --fix

# Run tests
pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for full guidelines.

---

## Star History

> :star: Star this repo to see your avatar here! The star history chart will be auto-generated on release.

[![Star History Chart](https://api.star-history.com/svg?repos=JuraiDev/dragon-universe-ai-bot&type=Date)](https://star-history.com/#JuraiDev/dragon-universe-ai-bot&Date)

---

## License

MIT License (C) [Kevon Gaines (JuraiDev) / Gaines Games](LICENSE)

```
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

<p align="center">
  Built with care by <strong>Kevon Gaines (JuraiDev)</strong> / <strong>Gaines Games</strong><br/>
  Powered by <code>OpenCV</code> &bull; <code>PaddleOCR</code> &bull; <code>Anthropic Claude</code> &bull; <code>Python</code>
</p>
