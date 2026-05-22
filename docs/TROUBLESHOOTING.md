# Troubleshooting Guide

> Common issues and step-by-step fixes for the Dragon Universe AI Bot.

## Table of Contents

- [Installation Issues](#installation-issues)
- [Window Detection Issues](#window-detection-issues)
- [OCR Issues](#ocr-issues)
- [Input Issues](#input-issues)
- [Performance Issues](#performance-issues)
- [LLM Issues](#llm-issues)
- [Server Intel Issues](#server-intel-issues)
- [Windows-Specific Issues](#windows-specific-issues)

---

## Installation Issues

### Issue 1: `pip install -r requirements.txt` fails with build errors

**Symptoms:**
```
error: Microsoft Visual C++ 14.0 is required.
ERROR: Could not build wheels for opencv-python
```

**Fix:**
1. Install Microsoft C++ Build Tools:
   ```
   https://visualstudio.microsoft.com/visual-cpp-build-tools/
   ```
2. Select "Desktop development with C++" workload
3. Re-run `pip install -r requirements.txt`

**Alternative:** Use pre-built wheels:
```bash
pip install --only-binary :all: -r requirements.txt
```

---

### Issue 2: `ModuleNotFoundError: No module named 'win32gui'`

**Symptoms:**
```
ERROR: Failed to import core modules
ImportError: No module named 'win32gui'
```

**Fix:**
```bash
pip install pywin32>=306
```

If still failing on Windows:
```bash
# Download the correct wheel from:
# https://www.lfd.uci.edu/~gohlke/pythonlibs/#pywin32
pip install pywin32‑306‑cp311‑cp311‑win_amd64.whl
```

---

### Issue 3: `paddleocr` installation fails or hangs

**Symptoms:** Installation hangs at "Building wheel for paddlepaddle"

**Fix:**
```bash
# Install PaddlePaddle separately first (CPU version)
pip install paddlepaddle -i https://pypi.tuna.tsinghua.edu.cn/simple

# Then install paddleocr
pip install paddleocr>=2.7.0
```

For GPU support:
```bash
# CUDA 11.x
pip install paddlepaddle-gpu -i https://pypi.tuna.tsinghua.edu.cn/simple
```

---

### Issue 4: `bettercam` not found or fails to install

**Symptoms:**
```
ERROR: No matching distribution found for bettercam
```

**Fix:**
```bash
# bettercam is Windows-only
pip install bettercam>=0.1.0

# If unavailable, the bot automatically falls back to MSS
pip install mss>=9.0.0
```

The bot will detect the missing package and use MSS automatically.

---

### Issue 5: Virtual environment activation fails

**Symptoms:**
```
'.venv\Scripts\activate' is not recognized
```

**Fix:**
```powershell
# On Windows PowerShell, run as Administrator:
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser

# Then activate:
.venv\Scripts\Activate.ps1
```

Or use Command Prompt instead of PowerShell:
```cmd
.venv\Scripts\activate.bat
```

---

## Window Detection Issues

### Issue 6: Bot says "Game window not found"

**Symptoms:**
```
INFO: Game window not found (running in demo/test mode).
```

**Fix:**
1. Ensure BYOND and Dragon Universe are running
2. Check the window title in `config.yaml`:
   ```yaml
   game_window_title: "Dragon Universe"
   ```
3. Some BYOND skins use custom titles. Try:
   ```yaml
   game_window_title: "BYOND"
   ```
4. Run with `--debug` to see all detected window titles:
   ```bash
   python du_bot.py --debug
   ```
5. Check if the window is minimized (restore it)

---

### Issue 7: Window detected but capture shows black screen

**Symptoms:** Frame is all zeros or black

**Fix:**
1. Ensure the game window is **visible** (not minimized)
2. Disable Windows HDR if enabled (Settings > System > Display > HDR)
3. Try the MSS backend instead of BetterCam:
   ```yaml
   vision:
     capture_backend: "mss"
   ```
4. Run the game in **windowed mode**, not fullscreen
5. Check if Windows Game Mode is interfering:
   ```
   Settings > Gaming > Game Mode > Off
   ```

---

### Issue 8: Capture region is wrong or offset

**Symptoms:** UI elements not detected at correct positions

**Fix:**
1. Manually specify the capture region in code:
   ```python
   from vision import ScreenCapture
   cap = ScreenCapture(target_fps=30, region=(100, 100, 800, 600))
   # region = (x, y, width, height)
   ```
2. Ensure your display scaling is 100%:
   ```
   Settings > System > Display > Scale: 100%
   ```
3. Update template images to match your resolution

---

## OCR Issues

### Issue 9: OCR returns empty or garbled text

**Symptoms:**
```
health = None  # Should be (850, 1000)
chat = []      # Should have messages
```

**Fix:**
1. Run with `--debug` to see OCR debug output
2. Adjust OCR regions for your resolution in `vision/ocr_reader.py`:
   ```python
   # Default regions (optimized for 1280x720 and 1920x1080)
   _DEFAULT_HEALTH_REGION = (20, 20, 250, 40)    # (x, y, w, h)
   _DEFAULT_ENERGY_REGION = (20, 65, 250, 40)
   _DEFAULT_CHAT_REGION = (20, 600, 500, 160)
   ```
3. Disable GPU OCR (some GPUs cause issues):
   ```yaml
   vision:
     use_gpu_for_ocr: false
   ```
4. Ensure the game UI is clearly visible (no overlays blocking it)
5. Increase the OCR confidence threshold or disable it:
   ```yaml
   detection_thresholds:
     ocr_confidence: 0.5   # Lower = more lenient
   ```

---

### Issue 10: PaddleOCR crashes on first use

**Symptoms:**
```
RuntimeError: (PreconditionNotMet) The third-party dynamic library failed to load.
```

**Fix:**
1. Ensure Visual C++ Redistributables are installed:
   ```
   https://aka.ms/vs/17/release/vc_redist.x64.exe
   ```
2. The bot automatically retries on CPU if GPU fails. Wait for the fallback.
3. Force CPU mode:
   ```yaml
   vision:
     use_gpu_for_ocr: false
   ```
4. Reinstall paddleocr:
   ```bash
   pip uninstall paddleocr paddlepaddle paddlepaddle-gpu
   pip install paddlepaddle
   pip install paddleocr>=2.7.0
   ```

---

### Issue 11: Health/Energy values are parsed incorrectly

**Symptoms:**
```
health = (85, 100)  # Should be (850, 1000)
```

**Fix:**
1. The OCR regex expects formats like "Health: 850/1000"
2. Check your game's UI theme -- some themes omit labels
3. Adjust the regex pattern in `vision/ocr_reader.py`:
   ```python
   _HEALTH_RE = re.compile(
       r"[Hh]ealth[:\s]*(?P<current>[\d,]+)\s*/\s*(?P<max>[\d,]+)",
   )
   ```
4. Run with `--debug` to see the raw OCR output

---

## Input Issues

### Issue 12: Bot doesn't send any keyboard input

**Symptoms:** No actions visible in the game

**Fix:**
1. Check if running in demo mode:
   ```
   WARNING: pydirectinput/pywin32 not available. Input disabled.
   ```
   Fix: `pip install pydirectinput pywin32`
2. Ensure the BYOND window is **active/focused**
3. Run as Administrator (some games require elevated privileges)
4. Disable safety checks temporarily for testing:
   ```yaml
   # NOT recommended for normal use
   ```
5. Check the emergency stop hasn't been triggered (press F12 to clear)

---

### Issue 13: Emergency stop triggered unexpectedly

**Symptoms:**
```
RuntimeError: EMERGENCY STOP triggered (F12 pressed).
```

**Fix:**
1. Press F12 again to clear the stop flag
2. The bot will restart on the next frame
3. If F12 is used by another program, change the key:
   ```yaml
   emergency_stop_key: "f11"   # Or any other key
   ```

---

### Issue 14: Keys getting "stuck" (character keeps moving)

**Symptoms:** Character keeps walking in one direction after bot stops

**Fix:**
1. The `reset()` method releases all held keys on shutdown
2. If keys are still stuck, manually tap W, A, S, D
3. Press the stuck direction key once to release it
4. Ensure graceful shutdown (Ctrl+C) rather than killing the process

---

## Performance Issues

### Issue 15: Low FPS (bot running slowly)

**Symptoms:**
```
Capture stats -- frames=12 actual_fps=12.0  # Should be ~30
```

**Fix:**
1. Lower the target FPS:
   ```yaml
   fps: 15   # Still plenty for decision-making
   ```
2. Switch to MSS backend (lower CPU than BetterCam on some systems):
   ```yaml
   vision:
     capture_backend: "mss"
   ```
3. Disable OCR if not needed (biggest CPU consumer):
   ```yaml
   # Remove or comment out OCR-dependent features
   ```
4. Use GPU for OCR:
   ```yaml
   vision:
     use_gpu_for_ocr: true
   ```
5. Close unnecessary applications
6. Reduce the LLM call frequency:
   ```yaml
   brain:
     llm_strategy_interval_seconds: 15   # Default is 5
   ```

---

### Issue 16: High memory usage

**Symptoms:** Bot uses 2GB+ RAM

**Fix:**
1. PaddleOCR loads large models on first use (~500MB-1GB). This is normal.
2. The models stay in memory for performance. Memory usage stabilizes after warmup.
3. Reduce log file retention:
   ```yaml
   logging:
     max_log_files: 3
   ```
4. Run with `--no-llm` to avoid LLM client memory overhead

---

## LLM Issues

### Issue 17: LLM calls fail with authentication error

**Symptoms:**
```
RuntimeError: No Anthropic API key available
```

**Fix:**
1. Add API keys to `config.yaml`:
   ```yaml
   api_keys:
     anthropic: "sk-ant-your-key-here"
     openai: "sk-your-key-here"
   ```
2. Or set environment variables:
   ```powershell
   $env:ANTHROPIC_API_KEY="sk-ant-your-key-here"
   $env:OPENAI_API_KEY="sk-your-key-here"
   ```
3. Run with `--no-llm` for rule-based only (no API cost)

---

### Issue 18: LLM responses are slow (3+ seconds)

**Symptoms:** Strategy updates feel delayed

**Fix:**
1. This is expected -- LLM calls are non-blocking and use caching
2. Increase the cache TTL for fewer API calls:
   ```python
   # In brain/llm_agent.py
   CACHE_TTL: float = 30.0  # Default is 15.0
   ```
3. Use a faster model:
   ```yaml
   llm_model: "claude-sonnet-4-20250514"  # Faster than opus
   ```
4. Check your internet connection

---

## Server Intel Issues

### Issue 19: Server queries always return empty

**Symptoms:**
```
Server 192.168.1.1:5000 -- players=?, status=offline
```

**Fix:**
1. Ensure the server IP and port are correct:
   ```yaml
   server_intel:
     default_server_ip: "192.168.1.1"
     default_server_port: 5000
   ```
2. Check if the server has Topic() enabled (some servers disable it)
3. Verify network connectivity:
   ```bash
   telnet 192.168.1.1 5000
   ```
4. BYOND hub queries may be blocked by firewalls

---

## Windows-Specific Issues

### Issue 20: `OSError: [WinError 6] The handle is invalid` on startup

**Symptoms:** Crash immediately on Windows

**Fix:**
1. Run from Command Prompt or PowerShell (not IDLE or some IDEs)
2. Ensure you're using a supported Python version (3.10-3.12)
3. Reinstall pywin32:
   ```bash
   pip uninstall pywin32
   pip install pywin32>=306
   ```

---

### Issue 21: Windows Defender flags the bot as suspicious

**Symptoms:**
```
Windows Defender: Threat detected - Behavior:Win32/Persistence
```

**Fix:**
1. This is a false positive due to the keyboard simulation
2. Add the project folder to Windows Defender exclusions:
   ```
   Windows Security > Virus & threat protection > Exclusions
   > Add an exclusion > Folder > [project path]
   ```
3. The bot only sends input to the BYOND window (verified by title)

---

### Issue 22: Display scaling causes wrong detection coordinates

**Symptoms:** Templates/OCR detect at wrong positions

**Fix:**
1. Set display scaling to 100%:
   ```
   Settings > System > Display > Scale and layout: 100%
   ```
2. Or account for scaling in code (DPI awareness):
   ```python
   import ctypes
   ctypes.windll.user32.SetProcessDPIAware()
   ```

---

## Performance Tuning Guide

For optimal performance, adjust these settings based on your hardware:

| Hardware Level | FPS | Capture | OCR GPU | LLM Interval |
|---------------|-----|---------|---------|-------------|
| Low-end (iGPU) | 10-15 | MSS | false | 30s |
| Mid-range | 20-25 | BetterCam | true | 10s |
| High-end (dGPU) | 30+ | BetterCam | true | 5s |

**Recommended `config.yaml` for low-end systems:**
```yaml
fps: 15
vision:
  capture_backend: "mss"
  use_gpu_for_ocr: false
brain:
  llm_strategy_interval_seconds: 30
logging:
  level: "WARNING"
```

**Recommended `config.yaml` for high-end systems:**
```yaml
fps: 30
vision:
  capture_backend: "bettercam"
  use_gpu_for_ocr: true
brain:
  llm_strategy_interval_seconds: 5
logging:
  level: "INFO"
```

---

Still stuck? Open an [issue](https://github.com/JuraiDev/dragon-universe-ai-bot/issues) with:
1. Your `config.yaml` (remove API keys!)
2. The `--debug` log output
3. Your Python version (`python --version`)
4. Your OS and hardware specs
