# Changelog

All notable changes to the Dragon Universe AI Bot project.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [v2.0.0] - 2024-06-15

### Added

- **Human-Like Input Controller** with Bezier-curve mouse movement, randomized keypress timing, and variable typing speed
- **LLM Strategist** with Anthropic Claude primary and OpenAI GPT-4o fallback
  - Async non-blocking LLM calls via thread pool
  - LRU-style decision cache with 15-second TTL
  - Rich system prompt with embedded game knowledge for all 10 races
  - Structured response parsing (ACTION, TARGET, PRIORITY, REASONING)
- **Strategy Library** with pre-computed build orders, combat rotations, and leveling paths
- **Game Database** (`GameDatabase`) containing:
  - Complete race data for 10 races (Saiyan, Majin, Demi-God, Frost Lord, Bio-Android, Alien, Shadow Dragon, Human, Namekian, Half-Saiyan)
  - Training efficiency formulas and hierarchy
  - Damage calculation formulas
  - Ascension cost calculator
  - Optimal build recommendations per race
- **Server Intelligence Module** using BYOND Topic protocol
  - Server status queries, player list retrieval
  - Automatic server discovery
  - Popularity monitoring with background threads
- **Configuration management** with YAML loading, dot-notation access, and automatic defaults
- **Structured logging** with per-session log files and automatic cleanup
- **Full documentation suite**: README, Architecture docs, API reference, Troubleshooting guide, Contributing guide

### Changed

- Refactored monolithic architecture into modular design (vision, brain, knowledge, input, server_intel, core)
- State machine now uses the `transitions` library for cleaner transition definitions
- OCR pre-processing pipeline improved with adaptive thresholding and dilation
- Template matching now supports multi-scale searching for different resolutions
- Screen capture defaults to BetterCam (Desktop Duplication API) with MSS fallback

### Fixed

- Graceful degradation when dependencies are missing (placeholder implementations)
- Emergency stop listener now runs in a background daemon thread
- Window detection handles minimized windows correctly (restores before focusing)
- Frame timing drift corrected with `time.perf_counter()`
- OCR CPU fallback when GPU initialization fails

---

## [v1.0.0] - 2024-03-01

### Added

- **Initial release** of the Dragon Universe AI Automation System
- **Screen Capture** module with MSS backend
  - Background thread for continuous frame grabbing
  - BGR numpy array output for OpenCV compatibility
  - Auto-detection of BYOND/Dragon Universe window
- **Template Matching** with OpenCV
  - 7 default UI templates (health bar, energy bar, chat box, menu button, enemy indicator, NPC indicator, training icon)
  - Single and multi-template matching with NMS
  - Configurable confidence threshold
- **OCR Reading** with PaddleOCR
  - Health and energy value extraction
  - Chat message reading
  - Nearby player/NPC name detection
  - Image pre-processing pipeline (grayscale, blur, threshold, dilate)
- **Game State Management**
  - Unified `GameState` dataclass for sensor fusion
  - `Entity` dataclass for detected game entities
  - `Action` and `CombatDecision` dataclasses
- **Finite State Machine** for reflex decisions
  - 8 states: IDLE, EXPLORING, TRAINING, COMBAT, FLEEING, RECOVERING, MENU, DEAD
  - Rule-based transitions with conditions
  - State-specific action generators
- **Input Controller** with PyDirectInput
  - Keyboard press/hold/release with timing randomization
  - Mouse movement and clicking
  - BYOND command input via semicolon
  - Emergency stop (F12) with background listener
  - Window focus verification
- **Main Orchestrator**
  - Real-time loop at configurable FPS
  - Module coordination and data flow
  - Statistics tracking (FPS, decision count, uptime)
  - Graceful shutdown with key release
- **Entry point script** (`du_bot.py`) with CLI arguments
  - `--config` for custom config file
  - `--debug` for verbose logging
  - `--no-llm` for rule-based-only operation
- **Default configuration** (`config.yaml`) with all tunable parameters
- **MIT License**

### Technical Details

- Python 3.10+ required
- Dependencies: opencv-python, paddleocr, numpy, pydirectinput, pywin32, pyyaml, psutil, transitions, mss
- Optional: bettercam, openai, anthropic
- Windows 10/11 primary target (BYOND platform requirement)

---

## Roadmap

### Planned for v2.1.0

- [ ] Web dashboard for real-time bot monitoring
- [ ] Discord integration for remote control and notifications
- [ ] Replay system for debugging decision chains
- [ ] Automated template calibration wizard
- [ ] Multi-server queue system

### Planned for v3.0.0

- [ ] Computer vision upgrade to YOLO-based object detection
- [ ] Reinforcement learning layer on top of LLM decisions
- [ ] Multi-character support (switching between alts)
- [ ] Full PvP strategy engine with opponent modeling
- [ ] Plugin system for community extensions
