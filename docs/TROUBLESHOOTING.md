# Troubleshooting Guide

> Common issues and step-by-step fixes for the Dragon Universe AI Bot V3.

## Table of Contents

- [Installation Issues](#installation-issues)
- [Process Access Issues](#process-access-issues)
- [Calibration Issues](#calibration-issues)
- [Memory Reading Issues](#memory-reading-issues)
- [Value Issues](#value-issues)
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
pip install pywin32-306-cp311-cp311-win_amd64.whl
```

---

### Issue 3: `ModuleNotFoundError: No module named 'memory'`

**Symptoms:**
```
ImportError: No module named 'memory'
```

**Fix:**
The `memory/` directory should exist at the project root. If it doesn't:
```bash
# Check directory structure
ls memory/

# Should contain:
# memory/__init__.py
# memory/process_scanner.py
# memory/pointer_chain.py
# memory/signature_scanner.py
# memory/state_extractor.py
```

If missing, clone the repository again:
```bash
git clone https://github.com/JuraiDev/dragon-universe-ai-bot.git
cd dragon-universe-ai-bot
```

---

## Process Access Issues

### Issue 4: "Access denied" when opening dreamseeker.exe

**Symptoms:**
```
ERROR: Failed to open process handle for PID 12345. Try running as Administrator.
```

**Fix:**
1. **Run as Administrator** (most common fix):
   ```
   Right-click Command Prompt / PowerShell -> "Run as Administrator"
   ```

2. If still failing, the game process may have anti-tamper protection:
   - Ensure you're targeting `dreamseeker.exe` (BYOND client), not the game itself
   - Try closing and reopening the game before starting the bot

3. Check Windows UAC settings:
   ```
   Settings -> Accounts -> Other users -> Change User Account Control settings
   Set to "Notify only when apps try to make changes"
   ```

---

### Issue 5: Process not found ("dreamseeker.exe not found")

**Symptoms:**
```
WARNING: dreamseeker.exe not found. Is Dragon Universe running?
```

**Fix:**
1. Ensure Dragon Universe is actually running and connected to a server
2. Check the process name in Task Manager:
   ```
   Ctrl+Shift+Esc -> Details tab -> Look for dreamseeker.exe
   ```
3. Some BYOND versions use a different process name. Try:
   ```yaml
   memory:
     process_name: "byond.exe"  # or "dreamseeker.exe"
   ```
4. The bot will retry each frame — it will auto-attach when the process starts

---

### Issue 6: 32-bit vs 64-bit architecture mismatch

**Symptoms:**
```
WARNING: Architecture mismatch. Python is 64-bit but target process is 32-bit.
```

**Fix:**
1. Check your Python architecture:
   ```python
   import platform
   print(platform.architecture())  # ('64bit', ...) or ('32bit', ...)
   ```
2. BYOND/Dream Seeker is typically 32-bit. If your Python is 64-bit, you need to:
   - Install 32-bit Python, OR
   - Use the `PROCESS_QUERY_INFORMATION | PROCESS_VM_READ` flag which works cross-architecture
3. The bot should auto-detect and handle this, but if not, try running with 32-bit Python:
   ```
   # Download 32-bit Python from python.org
   py -3.11-32 du_bot.py --calibration offsets.json
   ```

---

## Calibration Issues

### Issue 7: Calibration failed / offsets not found

**Symptoms:**
```
WARNING: Memory calibration not loaded. Pointer chains will not work.
CalibrationResult: total=10, found=3, failed=['health', 'ki', ...]
```

**Fix:**
1. Run the offset finder with debug output:
   ```bash
   python tools/find_offsets.py --debug
   ```
2. Ensure the game is running and you're logged into a character
3. Some values may not be available in all game states:
   - Health/ki require being in-game (not at menu)
   - Combat flag requires being in combat
   - Nearby entities require other players/NPCs nearby
4. Try calibrating in different game states (combat, training, menu)
5. If specific chains consistently fail, they may need manual updating for your game version

---

### Issue 8: Calibration works but values are wrong after game update

**Symptoms:**
```
Health: 847/1000 (correct yesterday, now showing garbage)
```

**Fix:**
1. Game updates can shift memory layouts. Re-run the offset finder:
   ```bash
   python tools/find_offsets.py --output offsets_new.json
   python du_bot.py --calibration offsets_new.json
   ```
2. Compare old and new calibrations:
   ```bash
   python -c "
   import json
   old = json.load(open('offsets.json'))
   new = json.load(open('offsets_new.json'))
   for k in old:
       if old[k] != new.get(k):
           print(f'{k}: {old[k]} -> {new.get(k)}')
   "
   ```

---

### Issue 9: "No calibration file found" on startup

**Symptoms:**
```
WARNING: Calibration file not found at offsets.json
```

**Fix:**
1. Run `tools/find_offsets.py` to generate the calibration file:
   ```bash
   python tools/find_offsets.py --output offsets.json
   ```
2. Specify the correct path:
   ```bash
   python du_bot.py --calibration /path/to/offsets.json
   ```

---

## Memory Reading Issues

### Issue 10: Values don't update (pointer chain returns stale data)

**Symptoms:**
```
Health stuck at 1000/1000 even after taking damage
```

**Fix:**
1. The pointer chain may be following wrong offsets. Verify:
   - Re-run calibration: `python tools/find_offsets.py`
   - Check if the base offset changed after a game update
2. The value may be cached at a different level:
   - Try reading at different pointer chain levels
   - Check if the game uses a different variable for display vs internal
3. Enable debug logging to see raw memory values:
   ```bash
   python du_bot.py --calibration offsets.json --debug
   ```

---

### Issue 11: Intermittent read failures (values flip between correct and 0)

**Symptoms:**
```
Health: 847/1000  ->  Health: 0/1000  ->  Health: 847/1000
```

**Fix:**
1. This usually means the pointer chain is partially correct but unstable:
   - The base module address may change during game events
   - Try adding a longer offset chain
2. Check if the memory is being reallocated during game state changes
3. The `StateExtractor` has built-in retry logic — ensure `is_calibrated()` returns True

---

### Issue 12: Windows Defender / antivirus blocking memory reads

**Symptoms:**
```
ERROR: Access denied (0x5) when calling ReadProcessMemory
```

**Fix:**
1. Add an exclusion for the bot in Windows Defender:
   ```
   Settings -> Update & Security -> Windows Security -> Virus & threat protection
   -> Manage exclusions -> Add an exclusion -> Folder -> Select your bot directory
   ```
2. If using third-party antivirus (Norton, McAfee, etc.), add similar exclusions
3. The bot only **reads** memory (does not write). You may need to whitelist:
   - `python.exe` or `pythonw.exe`
   - Your bot directory

---

## Value Issues

### Issue 13: Health/ki values are negative or impossibly large

**Symptoms:**
```
Health: -858993460 / 1000   (garbage value)
BP: 18446744073709551615    (max u64, clearly wrong)
```

**Fix:**
1. Wrong data type — try changing `value_type` in the pointer chain:
   - `"int32"` for most values (signed 32-bit)
   - `"float"` for fractional values
   - Check if the game uses 16-bit or 64-bit for specific values
2. Wrong offset in the pointer chain — re-run calibration
3. The memory address may contain a pointer instead of the value itself (need another dereference)

---

### Issue 14: String values (location, chat) are garbled

**Symptoms:**
```
Location: "\x00\x00E\x00a\x00r\x00t\x00h\x00"
```

**Fix:**
1. The game likely uses UTF-16 (wide character) strings:
   - Check if `read_string` needs `encoding="utf-16-le"`
2. Try reading with different max_length values
3. The string may be at a different offset than expected

---

## Input Issues

### Issue 15: Bot doesn't send any keyboard input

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

### Issue 16: Emergency stop triggered unexpectedly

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

### Issue 17: Keys getting "stuck" (character keeps moving)

**Symptoms:** Character keeps walking in one direction after bot stops

**Fix:**
1. The `reset()` method releases all held keys on shutdown
2. If keys are still stuck, manually tap W, A, S, D
3. Press the stuck direction key once to release it
4. Ensure graceful shutdown (Ctrl+C) rather than killing the process

---

## Performance Issues

### Issue 18: Low FPS (bot running slowly)

**Symptoms:**
```
Capture stats -- frames=12 actual_fps=12.0  # Should be ~30
```

**Fix:**
1. Lower the target FPS:
   ```yaml
   fps: 15   # Still plenty for decision-making
   ```
2. V3 should be much faster than V2. If FPS is still low:
   - Check if LLM calls are blocking (they should be async)
   - Check if telemetry export is too frequent
   - Reduce the LLM call frequency:
     ```yaml
     brain:
       llm_strategy_interval_seconds: 15   # Default is 5
     ```
3. Close unnecessary applications

---

### Issue 19: High memory usage

**Symptoms:** Bot uses 500MB+ RAM

**Fix:**
1. V3 has much lower memory usage than V2 (no OCR models)
2. If still high:
   - Reduce log file retention:
     ```yaml
     logging:
       max_log_files: 3
     ```
   - Run with `--no-llm` to avoid LLM client memory overhead

---

## LLM Issues

### Issue 20: LLM calls fail with authentication error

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

### Issue 21: LLM responses are slow (3+ seconds)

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

### Issue 22: Server queries always return empty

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

### Issue 23: `OSError: [WinError 6] The handle is invalid`

**Symptoms:**
```
OSError: [WinError 6] The handle is invalid when opening process
```

**Fix:**
1. This usually means the process exited between find and open
2. The bot will retry automatically on the next frame
3. If persistent, the process may be protected:
   - Run as Administrator
   - Check if Windows Defender is blocking the operation

---

### Issue 24: Bot works but values are always 0

**Symptoms:**
```
Health: 0/0   BP: 0   Tier: 0
```

**Fix:**
1. The calibration is loaded but pointer chains resolve to wrong addresses
2. Verify calibration was saved correctly:
   ```bash
   cat offsets.json | python -m json.tool
   ```
3. Check that the base module and offsets are non-zero
4. Re-run calibration with the game in a different state (e.g., in combat)
5. Check V3 architecture: ensure you're using `--calibration` flag:
   ```bash
   python du_bot.py --calibration offsets.json
   ```

---

### Issue 25: Bot crashes on startup with memory module error

**Symptoms:**
```
ImportError: cannot import name 'ProcessScanner' from 'memory.process_scanner'
```

**Fix:**
1. The memory module is Windows-only. On non-Windows platforms:
   - The bot will run in demo mode with placeholder values
   - This is expected behavior for development on Linux/macOS
2. On Windows, ensure all files are present:
   ```bash
   ls memory/
   # __init__.py  process_scanner.py  pointer_chain.py
   # signature_scanner.py  state_extractor.py
   ```
