# Contributing to Dragon Universe AI Bot

Thank you for your interest in contributing! Whether you're fixing a bug, adding a new race, improving combat strategies, or enhancing documentation -- every contribution helps make this bot better.

## Table of Contents

- [Development Setup](#development-setup)
- [Code Style](#code-style)
- [Project Structure](#project-structure)
- [Making Changes](#making-changes)
- [Pull Request Process](#pull-request-process)
- [Testing](#testing)
- [Adding a New Race](#adding-a-new-race)
- [Commit Message Convention](#commit-message-convention)

---

## Development Setup

### 1. Fork and clone

```bash
git clone https://github.com/YOUR_USERNAME/dragon-universe-ai-bot.git
cd dragon-universe-ai-bot
git remote add upstream https://github.com/JuraiDev/dragon-universe-ai-bot.git
```

### 2. Create a virtual environment

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS/Linux
source .venv/bin/activate
```

### 3. Install dependencies

```bash
# Core dependencies
pip install -r requirements.txt

# Development tools
pip install black ruff pytest pytest-cov mypy
```

### 4. Verify setup

```bash
python -c "from core.orchestrator import DUOrchestrator; print('OK')"
python du_bot.py --help
```

---

## Code Style

We use **Black** for formatting and **Ruff** for linting. All code must pass both before merging.

### Format with Black

```bash
# Format all files
black .

# Check without modifying
black . --check

# Format specific file
black brain/llm_agent.py
```

Black settings (no configuration needed -- Black is opinionated):
- Line length: 88 characters
- Python 3.10+ target version
- Double quotes for strings

### Lint with Ruff

```bash
# Check all files
ruff check .

# Auto-fix issues
ruff check . --fix

# Check specific file
ruff check vision/ocr_reader.py
```

### Type hints

All public functions should have type annotations:

```python
# Good
def get_training_efficiency(method: str, player_bp: int, target_bp: int) -> float:
    ...

# Also acceptable (simple cases)
def reset(self) -> None:
    ...
```

### Docstrings

Use Google-style docstrings for all public modules, classes, and methods:

```python
def calculate_damage(
    strength: int,
    force: int,
    tier: int,
    target_def: int,
    target_res: int,
    attack_type: str = "melee",
) -> float:
    """Calculate expected damage for an attack.

    Uses the DU stat modifier system: every 3 points above 6 = +1 mod.

    Args:
        strength: Attacker Strength stat.
        force: Attacker Force stat.
        tier: Attacker tier (scales base damage).
        target_def: Target Defense stat.
        target_res: Target Resistance stat.
        attack_type: "melee" uses Str vs Def, "energy" uses Force vs Res.

    Returns:
        Estimated damage value.
    """
```

---

## Project Structure

```
dragon-universe-ai-bot/
|-- du_bot.py              # Entry point script
|-- config.yaml            # Default configuration
|-- requirements.txt       # Python dependencies
|-- README.md              # Main documentation
|-- CONTRIBUTING.md        # This file
|-- CHANGELOG.md           # Version history
|-- LICENSE                # MIT License
|
|-- core/                  # Core infrastructure
|   |-- __init__.py
|   |-- orchestrator.py    # Main loop coordinator
|   |-- config.py          # Configuration management
|   |-- logger.py          # Structured logging
|
|-- vision/                # Computer vision
|   |-- __init__.py
|   |-- capture.py         # Screen capture (BetterCam/MSS)
|   |-- matcher.py         # OpenCV template matching
|   |-- ocr_reader.py      # PaddleOCR text extraction
|
|-- brain/                 # Decision making
|   |-- __init__.py
|   |-- game_state.py      # Game state dataclasses
|   |-- state_machine.py   # FSM for reflex decisions
|   |-- llm_agent.py       # LLM strategic advisor
|
|-- knowledge/             # Game database
|   |-- __init__.py
|   |-- game_db.py         # Races, training, formulas
|   |-- strategies.py      # Pre-computed strategies
|
|-- input/                 # Input automation
|   |-- __init__.py
|   |-- controller.py      # Human-like keyboard/mouse
|
|-- server_intel/          # BYOND server queries
|   |-- __init__.py
|   |-- topic_query.py     # Topic protocol client
|
|-- assets/                # Templates and assets
|   |-- templates/         # PNG template images
|
|-- docs/                  # Documentation
    |-- ARCHITECTURE.md    # System architecture
    |-- API.md             # API reference
    |-- TROUBLESHOOTING.md # Problem/solution guide
```

---

## Making Changes

### Branch naming

```
feature/add-frost-lord-builds
fix/ocr-memory-leak
docs/api-examples
refactor/state-machine-cleanup
```

### Before committing

```bash
# 1. Format code
black .

# 2. Run linter
ruff check . --fix

# 3. Run tests
pytest

# 4. Type check (optional)
mypy core/ brain/ vision/
```

---

## Pull Request Process

1. **Create a branch** from `main`:
   ```bash
   git checkout -b feature/my-feature
   ```

2. **Make your changes** with clear, focused commits

3. **Run quality checks**:
   ```bash
   black . && ruff check . --fix && pytest
   ```

4. **Update documentation** if needed (README, API.md, etc.)

5. **Push to your fork**:
   ```bash
   git push origin feature/my-feature
   ```

6. **Open a Pull Request** against `main` with:
   - Clear title and description
   - What changed and why
   - Testing performed
   - Screenshots if applicable

7. **Address review feedback** promptly

### PR checklist

- [ ] Code formatted with Black
- [ ] Linting passes with Ruff
- [ ] Tests pass (if applicable)
- [ ] Docstrings added/updated
- [ ] README/docs updated if needed
- [ ] No hardcoded API keys or credentials
- [ ] Commit messages follow convention

---

## Testing

### Running tests

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=. --cov-report=term-missing

# Run specific test file
pytest tests/test_game_state.py

# Run with verbose output
pytest -v

# Run with debug logging
pytest --log-cli-level=DEBUG
```

### Writing tests

Place tests in the `tests/` directory with the naming convention `test_*.py`:

```python
# tests/test_game_db.py
import pytest
from knowledge.game_db import GameDatabase


def test_get_race_data_known():
    data = GameDatabase.get_race_data("Saiyan")
    assert data["bp_mod"] == 2.0
    assert "SSJ" in data["forms"]


def test_get_race_data_unknown():
    with pytest.raises(ValueError):
        GameDatabase.get_race_data("UnknownRace")


def test_ascension_cost():
    assert GameDatabase.get_ascension_cost(2.0) == 1_600_000
```

### Test guidelines

- Test public APIs, not implementation details
- Use descriptive test names
- One concept per test
- Mock external dependencies (API calls, screen capture)
- Keep tests fast (no real LLM calls in unit tests)

---

## Adding a New Race

To add a new race to the game database:

### 1. Add race data to `knowledge/game_db.py`

```python
RACES: dict[str, dict[str, Any]] = {
    # ... existing races ...
    "MyNewRace": {
        "bp_mod": 2.0,
        "energy_mod": 1.2,
        "recovery_mod": 1.0,
        "forms": ["Form1", "Form2"],
        "form_bp_multipliers": {
            "Base": 1.0,
            "Form1": 50.0,
            "Form2": 200.0,
        },
        "special": ["UniqueAbility"],
        "ascension_cost": None,
    },
}
```

### 2. Add combat rotations to `knowledge/strategies.py`

```python
COMBAT_ROTATIONS: dict[str, dict[str, dict[str, list[str]]]] = {
    # ... existing races ...
    "MyNewRace": {
        "Form1": {
            "pve": ["target_lock", "melee", "ki_blast"],
            "pvp": ["target_lock", "dodge", "melee", "special"],
            "boss": ["target_lock", "melee", "dodge", "heal"],
        },
        "Base": {
            "pve": ["target_lock", "melee", "melee"],
            "pvp": ["target_lock", "dodge", "flee"],
            "boss": ["target_lock", "melee", "dodge", "flee"],
        },
    },
}
```

### 3. Add build orders to `knowledge/strategies.py`

```python
BUILD_ORDERS: dict[str, dict[str, dict[str, list[int]]]] = {
    # ... existing races ...
    "MyNewRace": {
        "pve": {
            "Str": [3, 3, 3, 2, 2, ...],  # 20 entries for tiers 1-50
            "Dur": [2, 2, 2, 3, 3, ...],
            # ... other stats ...
        },
    },
}
```

### 4. Add build info to `GameDatabase.get_optimal_build()`

```python
builds: dict[str, dict[str, Any]] = {
    # ... existing builds ...
    "MyNewRace": {
        "stats": ["Str", "Dur", "Speed", "Force", "Off", "Def", "Res"],
        "play_style": "Description of play style",
        "notes": "Tips for playing this race",
    },
}
```

### 5. Update the LLM system prompt

In `brain/llm_agent.py`, add the race to `_build_system_prompt()`:

```python
"- MyNewRace (2.0x BP, special ability, forms: Form1/Form2), "
```

### 6. Test your changes

```python
# Quick validation
from knowledge import GameDatabase, StrategyLibrary

assert GameDatabase.get_race_data("MyNewRace")["bp_mod"] == 2.0
rot = StrategyLibrary.get_combat_rotation("MyNewRace", "Form1", "pve")
assert len(rot) > 0
print("New race added successfully!")
```

---

## Commit Message Convention

We follow [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <description>

[optional body]

[optional footer]
```

### Types

| Type | Use for |
|------|---------|
| `feat` | New features |
| `fix` | Bug fixes |
| `docs` | Documentation changes |
| `style` | Code style changes (formatting) |
| `refactor` | Code refactoring |
| `perf` | Performance improvements |
| `test` | Adding or fixing tests |
| `chore` | Maintenance tasks |

### Examples

```
feat(knowledge): add Shadow Dragon race data
fix(vision): correct OCR region offset for 1080p
docs(api): add InputController usage examples
refactor(brain): simplify state machine transitions
test(input): add tests for emergency stop
```

---

## Questions?

- Open a [Discussion](https://github.com/JuraiDev/dragon-universe-ai-bot/discussions) for general questions
- Open an [Issue](https://github.com/JuraiDev/dragon-universe-ai-bot/issues) for bugs
- Check [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) for common problems

Happy contributing!
