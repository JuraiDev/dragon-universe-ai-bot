"""
state_extractor.py — Dragon Universe game state extraction for AI Bot V3.

This is the **main interface** for reading game state from BYOND Dream Seeker
memory.  It combines :class:`ProcessScanner`, :class:`ChainResolver`, and
:class:`SignatureScanner` to provide a high-level API for accessing player
stats, combat info, location, and UI state.

All values are read directly from process memory — no screenshots, no OCR.

Example::
    scanner = ProcessScanner()
    scanner.auto_attach("dreamseeker.exe")

    extractor = StateExtractor(scanner)
    if extractor.calibrate():
        state = extractor.get_player_state()
        print(f"HP: {state['health']}/{state['health_max']}, BP: {state['bp']}")
"""

from __future__ import annotations

import json
import logging
import os
import time
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from memory.pointer_chain import (
    ALL_CHAIN_GROUPS,
    ChainResolver,
    DEFAULT_CHAINS,
    PointerChain,
    create_resolver_with_defaults,
)
from memory.process_scanner import ProcessScanner
from memory.signature_scanner import BYOND_SIGNATURES, Signature, SignatureScanner

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# CalibrationResult
# ---------------------------------------------------------------------------


@dataclass
class CalibrationResult:
    """Results from a calibration pass.

    Attributes:
        total: Total number of chains/signatures attempted.
        found: Number successfully resolved.
        failed: List of chain/signature names that failed.
        details: Per-item dict mapping name -> success (True/False).
        timestamp: When calibration completed.
        duration_ms: How long calibration took.
    """

    total: int = 0
    found: int = 0
    failed: list[str] = field(default_factory=list)
    details: dict[str, bool] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    duration_ms: float = 0.0

    @property
    def success_rate(self) -> float:
        """Ratio of found/total (0.0–1.0)."""
        return self.found / self.total if self.total > 0 else 0.0

    @property
    def is_usable(self) -> bool:
        """Return True if enough critical chains were found (>50%)."""
        return self.success_rate >= 0.5

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "found": self.found,
            "failed": self.failed,
            "details": self.details,
            "timestamp": self.timestamp,
            "duration_ms": self.duration_ms,
            "success_rate": self.success_rate,
            "is_usable": self.is_usable,
        }

    def __repr__(self) -> str:
        return (
            f"CalibrationResult(found={self.found}/{self.total}, "
            f"rate={self.success_rate:.1%}, ms={self.duration_ms:.0f})"
        )


# ---------------------------------------------------------------------------
# StateExtractor
# ---------------------------------------------------------------------------


class StateExtractor:
    """Extract Dragon Universe game state from Dream Seeker process memory.

    Usage flow::
        1. Attach ProcessScanner to dreamseeker.exe
        2. StateExtractor(scanner)
        3. extractor.calibrate()       # find pointer chains
        4. extractor.get_player_state() # read values each frame

    The extractor maintains its own :class:`ChainResolver` and
    :class:`SignatureScanner` internally.  Calibration can be saved/loaded
    so pointer chains persist across bot restarts (within the same game
    session — chains may need re-calibration after DU updates).
    """

    # Minimum success rate to consider calibration "good"
    MIN_CALIBRATION_RATE = 0.3

    def __init__(self, process: ProcessScanner, config: dict[str, Any] | None = None) -> None:
        self.process = process
        self.config = config or {}
        self.resolver = ChainResolver(process)
        self.sig_scanner = SignatureScanner(process)
        self._calibrated: bool = False
        self._last_calibration: CalibrationResult | None = None
        self._calibration_path: str | None = None

        # Caches for computed values
        self._player_state_cache: dict[str, Any] | None = None
        self._cache_time: float = 0.0
        self._cache_ttl: float = self.config.get("cache_ttl_seconds", 0.05)

        # Hooks
        self._state_hooks: list[Callable[[str, Any], None]] = []

        # Register default chains
        self._register_defaults()

        logger.info(
            "StateExtractor created (chains=%d, calibrated=%s)",
            self.resolver.count,
            self._calibrated,
        )

    # ── Internal setup ──

    def _register_defaults(self) -> None:
        """Register the built-in DEFAULT_CHAINS."""
        for chain in DEFAULT_CHAINS.values():
            self.resolver.register(chain)
        logger.debug("Registered %d default chains", len(DEFAULT_CHAINS))

    # ═══════════════════════════════════════════════════════════════════════
    #  CALIBRATION
    # ═══════════════════════════════════════════════════════════════════════

    def calibrate(self, use_signatures: bool = True) -> CalibrationResult:
        """Attempt to find valid pointer chains by testing defaults + signatures.

        The calibration process:
        1. Validate each default chain (check if it resolves to readable memory).
        2. If use_signatures, scan for known byte patterns to locate structures.
        3. Report which chains were successfully calibrated.

        Args:
            use_signatures: Whether to also run signature scans.

        Returns:
            A :class:`CalibrationResult` with per-chain success/failure info.
        """
        if not self.process.pid:
            logger.error("calibrate: no process attached")
            return CalibrationResult(total=0, found=0)

        start = time.perf_counter()
        result = CalibrationResult()

        # Step 1: Validate default pointer chains
        logger.info("Calibration: validating %d default chains...", self.resolver.count)
        for name, chain in self.resolver.chains.items():
            result.total += 1
            try:
                is_valid = chain.is_valid(self.process)
                result.details[name] = is_valid
                if is_valid:
                    result.found += 1
                    logger.debug("  [OK] %s", name)
                else:
                    result.failed.append(name)
                    logger.debug("  [FAIL] %s", name)
            except Exception as exc:
                result.details[name] = False
                result.failed.append(name)
                logger.warning("  [ERR] %s: %s", name, exc)

        # Step 2: Signature scanning (optional)
        if use_signatures:
            logger.info("Calibration: scanning %d signatures...", len(BYOND_SIGNATURES))
            for sig in BYOND_SIGNATURES:
                result.total += 1
                try:
                    addr = self.sig_scanner.find_signature(sig)
                    success = addr is not None
                    sig_key = f"sig:{sig.name}"
                    result.details[sig_key] = success
                    if success:
                        result.found += 1
                        logger.info("  [SIG-OK] %s = 0x%X", sig.name, addr)
                    else:
                        result.failed.append(sig_key)
                        logger.debug("  [SIG-FAIL] %s", sig.name)
                except Exception as exc:
                    sig_key = f"sig:{sig.name}"
                    result.details[sig_key] = False
                    result.failed.append(sig_key)
                    logger.warning("  [SIG-ERR] %s: %s", sig.name, exc)

        # Step 3: Update calibration state
        elapsed = (time.perf_counter() - start) * 1000
        result.duration_ms = elapsed
        self._last_calibration = result
        self._calibrated = result.is_usable

        if self._calibrated:
            logger.info(
                "Calibration complete: %d/%d chains OK (%.0f%%) in %.1fms",
                result.found,
                result.total,
                result.success_rate * 100,
                elapsed,
            )
        else:
            logger.warning(
                "Calibration incomplete: only %d/%d (%.0f%%). "
                "Some features may be unavailable.",
                result.found,
                result.total,
                result.success_rate * 100,
            )

        return result

    def calibrate_from_signatures(self) -> CalibrationResult:
        """Attempt calibration purely via signature scanning.

        This is useful when default pointer chains are completely wrong
        (e.g. after a major game update).  Signatures are more stable
        across versions because they reference code patterns rather than
        data layout.

        Returns:
            CalibrationResult for the signature scan pass.
        """
        start = time.perf_counter()
        result = CalibrationResult()

        logger.info("Signature-based calibration starting...")
        for sig in BYOND_SIGNATURES:
            result.total += 1
            try:
                addr = self.sig_scanner.find_signature(sig)
                success = addr is not None
                result.details[sig.name] = success
                if success:
                    result.found += 1
                    logger.info("  Found '%s' at 0x%X", sig.name, addr)
                else:
                    result.failed.append(sig.name)
            except Exception as exc:
                result.details[sig.name] = False
                result.failed.append(sig.name)
                logger.warning("  Signature '%s' error: %s", sig.name, exc)

        elapsed = (time.perf_counter() - start) * 1000
        result.duration_ms = elapsed
        self._last_calibration = result
        logger.info(
            "Signature calibration: %d/%d found in %.1fms",
            result.found,
            result.total,
            elapsed,
        )
        return result

    def is_calibrated(self) -> bool:
        """Return ``True`` if calibration has succeeded."""
        return self._calibrated

    def get_calibration_result(self) -> CalibrationResult | None:
        """Return the most recent calibration result."""
        return self._last_calibration

    # ── Persistence ──

    def load_calibration(self, path: str) -> bool:
        """Load saved pointer chains from a JSON calibration file.

        Args:
            path: Path to the calibration JSON file.

        Returns:
            ``True`` if at least one chain was loaded successfully.
        """
        if not os.path.isfile(path):
            logger.warning("Calibration file not found: %s", path)
            return False

        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to load calibration: %s", exc)
            return False

        loaded = 0
        chains_data = data.get("chains", data)  # support both formats
        if isinstance(chains_data, dict):
            for name, chain_dict in chains_data.items():
                try:
                    chain = PointerChain.from_dict(chain_dict)
                    # Overwrite or register
                    self.resolver.register(chain)
                    loaded += 1
                except (ValueError, TypeError) as exc:
                    logger.warning("Skip chain '%s': %s", name, exc)

        # Load calibration metadata
        if "calibration" in data:
            cal = data["calibration"]
            self._last_calibration = CalibrationResult(
                total=cal.get("total", 0),
                found=cal.get("found", 0),
                failed=cal.get("failed", []),
                details=cal.get("details", {}),
            )

        self._calibration_path = path
        self._calibrated = loaded > 0
        logger.info("Loaded %d chains from %s", loaded, path)
        return loaded > 0

    def save_calibration(self, path: str) -> None:
        """Save discovered pointer chains to a JSON calibration file.

        Args:
            path: Destination file path.
        """
        data: dict[str, Any] = {
            "version": 1,
            "timestamp": time.time(),
            "process": self.process.get_process_info() if self.process.pid else None,
            "chains": {},
        }

        for name, chain in self.resolver.chains.items():
            chain_dict = chain.to_dict()
            # Include last known good address as hint
            chain_dict["_last_good_address"] = chain.last_good_address
            chain_dict["_fail_count"] = chain.fail_count
            data["chains"][name] = chain_dict

        if self._last_calibration:
            data["calibration"] = self._last_calibration.to_dict()

        os.makedirs(os.path.dirname(path) if os.path.dirname(path) else ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)

        logger.info("Saved %d chains to %s", len(data["chains"]), path)

    # ── Chain management ──

    def add_chain(self, chain: PointerChain) -> None:
        """Manually add or override a pointer chain."""
        self.resolver.register(chain)

    def update_chain_offset(self, name: str, base_offset: int | None = None, offsets: list[int] | None = None) -> bool:
        """Update a chain's offsets without re-creating it.

        Args:
            name: Chain name.
            base_offset: New base offset (or ``None`` to keep current).
            offsets: New offset list (or ``None`` to keep current).

        Returns:
            ``True`` if the chain was found and updated.
        """
        chain = self.resolver.get(name)
        if chain is None:
            logger.warning("update_chain_offset: chain '%s' not found", name)
            return False
        if base_offset is not None:
            object.__setattr__(chain, "base_offset", base_offset)
        if offsets is not None:
            object.__setattr__(chain, "offsets", list(offsets))
        logger.debug("Updated chain '%s' offsets", name)
        return True

    def discover_chain(self, name: str, description: str, base_module: str,
                       base_offset: int, offsets: list[int],
                       value_type: str, value_size: int = 4) -> PointerChain:
        """Create and register a new pointer chain from discovered offsets.

        This is the primary method used by offset-finding tools to inject
        newly discovered chains into the extractor.
        """
        chain = PointerChain(
            name=name,
            description=description,
            base_module=base_module,
            base_offset=base_offset,
            offsets=offsets,
            value_type=value_type,
            value_size=value_size,
        )
        self.resolver.register(chain)
        logger.info("Discovered chain '%s': %s", name, chain)
        return chain

    def get_chain_status(self) -> dict[str, dict[str, Any]]:
        """Return per-chain status info (validity, fail count, last address)."""
        status: dict[str, dict[str, Any]] = {}
        for name, chain in self.resolver.chains.items():
            status[name] = {
                "enabled": chain.enabled,
                "valid": chain.is_valid(self.process) if self.process.pid else None,
                "fail_count": chain.fail_count,
                "last_good_address": chain.last_good_address,
                "description": chain.description,
            }
        return status

    # ═══════════════════════════════════════════════════════════════════════
    #  PLAYER STATE
    # ═══════════════════════════════════════════════════════════════════════

    def get_player_state(self) -> dict[str, Any]:
        """Get complete player state snapshot.

        Returns a dict with all known player fields.  Each value may be
        ``None`` if the corresponding pointer chain failed to resolve.

        Keys::
            health, health_max, ki, ki_max, bp, tier,
            strength, durability, force, resistance, speed, offense, defense,
            location_x, location_y, location_z, area_name,
            race, transformation, is_flying, is_combat, is_ko,
            target_name, target_health_pct, target_distance,
            zenkai_timer, training_multiplier, zenni, resource_tokens
        """
        if self._cache_valid("player_state"):
            return deepcopy(self._player_state_cache)

        state: dict[str, Any] = {}

        # Health / Ki
        state["health"] = self.get_health_current()
        state["health_max"] = self.get_health_max()
        state["ki"] = self.get_ki_current()
        state["ki_max"] = self.get_ki_max()

        # BP / Tier
        state["bp"] = self.get_bp()
        state["tier"] = self.get_tier()

        # Stats
        stats = self.get_stats()
        if stats:
            state.update(stats)
        else:
            for s in ("strength", "durability", "force", "resistance",
                      "speed", "offense", "defense"):
                state[s] = None

        # Location
        loc = self.get_location()
        if loc:
            state.update(loc)
        else:
            state["location_x"] = state["location_y"] = state["location_z"] = None
            state["area_name"] = None

        # Identity
        state["race"] = self.get_race()
        state["transformation"] = self.get_transformation()

        # State flags
        state["is_flying"] = self.is_flying()
        state["is_combat"] = self.is_in_combat()
        state["is_ko"] = self.is_ko()

        # Target
        target = self.get_target_info()
        if target:
            state.update(target)
        else:
            state["target_name"] = None
            state["target_health_pct"] = None
            state["target_distance"] = None

        # Zenkai / Training
        state["zenkai_timer"] = self.get_zenkai_timer()
        state["training_multiplier"] = self.get_training_multiplier()

        # Resources
        state["zenni"] = self.get_zenni()
        state["resource_tokens"] = self.get_resource_tokens()

        self._player_state_cache = state
        self._cache_time = time.time()

        # Notify hooks
        for hook in self._state_hooks:
            try:
                hook("player_state", state)
            except Exception:
                pass

        return deepcopy(state)

    # ---- Health ----

    def get_health_current(self) -> int | None:
        """Read current health points."""
        return self.resolver.resolve("health_current")

    def get_health_max(self) -> int | None:
        """Read maximum health points."""
        return self.resolver.resolve("health_max")

    def get_health(self) -> tuple[int, int] | None:
        """Read (current, max) health as a tuple."""
        cur = self.get_health_current()
        max_hp = self.get_health_max()
        if cur is not None and max_hp is not None:
            return (cur, max_hp)
        return None

    def get_health_pct(self) -> float | None:
        """Health as a percentage (0.0–100.0)."""
        hp = self.get_health()
        if hp is None or hp[1] == 0:
            return None
        return (hp[0] / hp[1]) * 100.0

    # ---- Ki / Energy ----

    def get_ki_current(self) -> int | None:
        """Read current ki / energy."""
        return self.resolver.resolve("ki_current")

    def get_ki_max(self) -> int | None:
        """Read maximum ki."""
        return self.resolver.resolve("ki_max")

    def get_ki(self) -> tuple[int, int] | None:
        """Read (current, max) ki as a tuple."""
        cur = self.get_ki_current()
        max_ki = self.get_ki_max()
        if cur is not None and max_ki is not None:
            return (cur, max_ki)
        return None

    def get_ki_pct(self) -> float | None:
        """Ki as a percentage (0.0–100.0)."""
        ki = self.get_ki()
        if ki is None or ki[1] == 0:
            return None
        return (ki[0] / ki[1]) * 100.0

    # ---- Battle Power / Tier ----

    def get_bp(self) -> int | None:
        """Read Battle Power (BP)."""
        val = self.resolver.resolve("bp")
        if isinstance(val, int):
            return val
        return None

    def get_tier(self) -> int | None:
        """Read Power Tier (level)."""
        val = self.resolver.resolve("tier")
        if isinstance(val, int):
            return val
        return None

    # ---- Stats ----

    def get_stats(self) -> dict[str, int] | None:
        """Read all combat stats.

        Returns:
            Dict with keys: strength, durability, force, resistance,
            speed, offense, defense.  ``None`` values for failed reads.
        """
        names = ["strength", "durability", "force", "resistance", "speed", "offense", "defense"]
        result: dict[str, int] = {}
        all_none = True
        for n in names:
            val = self.resolver.resolve(n)
            result[n] = val if isinstance(val, int) else None
            if result[n] is not None:
                all_none = False
        return None if all_none else result

    def get_strength(self) -> int | None:
        """Read Strength stat."""
        val = self.resolver.resolve("strength")
        return val if isinstance(val, int) else None

    def get_durability(self) -> int | None:
        val = self.resolver.resolve("durability")
        return val if isinstance(val, int) else None

    def get_force(self) -> int | None:
        val = self.resolver.resolve("force")
        return val if isinstance(val, int) else None

    def get_resistance(self) -> int | None:
        val = self.resolver.resolve("resistance")
        return val if isinstance(val, int) else None

    def get_speed(self) -> int | None:
        val = self.resolver.resolve("speed")
        return val if isinstance(val, int) else None

    def get_offense(self) -> int | None:
        val = self.resolver.resolve("offense")
        return val if isinstance(val, int) else None

    def get_defense(self) -> int | None:
        val = self.resolver.resolve("defense")
        return val if isinstance(val, int) else None

    # ---- Location ----

    def get_location(self) -> dict[str, Any] | None:
        """Read player location.

        Returns:
            Dict with x, y, z (int), area_name (str).  May have ``None``
            fields for failed reads.
        """
        x = self.resolver.resolve("location_x")
        y = self.resolver.resolve("location_y")
        z = self.resolver.resolve("location_z")
        area = self.resolver.resolve("area_name")
        loc = {
            "location_x": x if isinstance(x, int) else None,
            "location_y": y if isinstance(y, int) else None,
            "location_z": z if isinstance(z, int) else None,
            "area_name": area if isinstance(area, str) else None,
        }
        if all(v is None for v in loc.values()):
            return None
        return loc

    # ---- Identity ----

    def get_race(self) -> str | None:
        """Read player race (e.g. 'Saiyan', 'Human', 'Namekian')."""
        val = self.resolver.resolve("race")
        return val if isinstance(val, str) else None

    def get_transformation(self) -> str | None:
        """Read current transformation (e.g. 'SSJ', 'SSJ2', 'Mystic')."""
        val = self.resolver.resolve("transformation")
        return val if isinstance(val, str) else None

    # ═══════════════════════════════════════════════════════════════════════
    #  COMBAT STATE
    # ═══════════════════════════════════════════════════════════════════════

    def get_target_info(self) -> dict[str, Any] | None:
        """Read info about the current target.

        Returns:
            Dict with target_name (str), target_health_pct (int 0-100),
            target_distance (float).  Returns ``None`` if target chain fails.
        """
        name = self.resolver.resolve("target_name")
        hp_pct = self.resolver.resolve("target_health_pct")
        dist = self.resolver.resolve("target_distance")

        result: dict[str, Any] = {
            "target_name": name if isinstance(name, str) else None,
            "target_health_pct": hp_pct if isinstance(hp_pct, int) else None,
            "target_distance": dist if isinstance(dist, (int, float)) else None,
        }
        if all(v is None for v in result.values()):
            return None
        return result

    def is_in_combat(self) -> bool:
        """Return ``True`` if the player is currently in combat."""
        val = self.resolver.resolve("is_combat")
        if isinstance(val, bool):
            return val
        return False

    def is_flying(self) -> bool:
        """Return ``True`` if the player is currently flying."""
        val = self.resolver.resolve("is_flying")
        if isinstance(val, bool):
            return val
        return False

    def is_ko(self) -> bool:
        """Return ``True`` if the player is knocked out."""
        val = self.resolver.resolve("is_ko")
        if isinstance(val, bool):
            return val
        return False

    def get_nearby_entities(self) -> list[dict[str, Any]]:
        """List nearby players / NPCs with basic info.

        .. note::
            This requires the nearby-entity list chain to be calibrated.
            By default this returns an empty list — full entity scanning
            requires game-specific reverse engineering.

        Returns:
            List of entity dicts with name, distance, health_pct keys.
        """
        # Full entity enumeration requires walking BYOND's internal lists.
        # This is a placeholder that returns what we can from target info.
        target = self.get_target_info()
        if target and target.get("target_name"):
            return [target]
        return []

    # ═══════════════════════════════════════════════════════════════════════
    #  UI STATE
    # ═══════════════════════════════════════════════════════════════════════

    def is_menu_open(self) -> bool:
        """Return ``True`` if a menu/dialog is currently open.

        .. note::
            Menu detection requires calibration.  Defaults to ``False``.
        """
        # Placeholder: menu detection requires game-specific analysis.
        # A real implementation would scan for menu UI element visibility flags.
        return False

    def get_chat_messages(self, count: int = 10) -> list[str]:
        """Read recent chat messages from memory.

        .. note::
            Chat reading requires a calibrated chat buffer pointer chain.
            Defaults to an empty list until calibrated.

        Args:
            count: Maximum number of messages to retrieve.

        Returns:
            List of message strings (most recent first).
        """
        # Chat scanning requires walking BYOND's internal message buffers.
        # This is a placeholder for the full implementation.
        if self.resolver.has("chat_buffer"):
            val = self.resolver.resolve("chat_buffer")
            if isinstance(val, str):
                return val.split("\n")[:count]
        return []

    # ═══════════════════════════════════════════════════════════════════════
    #  ZENKAI / TRAINING
    # ═══════════════════════════════════════════════════════════════════════

    def get_zenkai_timer(self) -> int | None:
        """Read Zenkai cooldown timer in seconds."""
        val = self.resolver.resolve("zenkai_timer")
        return val if isinstance(val, int) else None

    def get_training_multiplier(self) -> float | None:
        """Read current training BP multiplier."""
        val = self.resolver.resolve("training_multiplier")
        if isinstance(val, (int, float)):
            return float(val)
        return None

    # ═══════════════════════════════════════════════════════════════════════
    #  RESOURCES
    # ═══════════════════════════════════════════════════════════════════════

    def get_zenni(self) -> int | None:
        """Read current zenni (money)."""
        val = self.resolver.resolve("zenni")
        return val if isinstance(val, int) else None

    def get_resource_tokens(self) -> int | None:
        """Read special resource tokens."""
        val = self.resolver.resolve("resource_tokens")
        return val if isinstance(val, int) else None

    # ═══════════════════════════════════════════════════════════════════════
    #  UTILITY
    # ═══════════════════════════════════════════════════════════════════════

    def get_summary(self) -> dict[str, Any]:
        """Get a one-line summary of the current game state.

        Returns:
            Dict with formatted strings suitable for display/logging.
        """
        state = self.get_player_state()
        hp_cur = state.get("health")
        hp_max = state.get("health_max")
        ki_cur = state.get("ki")
        ki_max = state.get("ki_max")
        bp = state.get("bp")
        tier = state.get("tier")
        area = state.get("area_name")
        race = state.get("race")
        transform = state.get("transformation")

        hp_str = f"{hp_cur}/{hp_max}" if hp_cur is not None and hp_max is not None else "?/?"
        ki_str = f"{ki_cur}/{ki_max}" if ki_cur is not None and ki_max is not None else "?/?"
        bp_str = f"{bp:,}" if bp is not None else "?"
        tier_str = f"T{tier}" if tier is not None else "T?"

        return {
            "hp": hp_str,
            "ki": ki_str,
            "bp": bp_str,
            "tier": tier_str,
            "area": area or "?",
            "race": race or "?",
            "transformation": transform or "Base",
            "formatted": (
                f"[{tier_str}] {race or '?'} | "
                f"HP:{hp_str} Ki:{ki_str} BP:{bp_str} | "
                f"{area or '?'} | {transform or 'Base'}"
            ),
        }

    def wait_for_value(self, chain_name: str, target: Any, timeout: float = 10.0,
                       poll_interval: float = 0.1) -> bool:
        """Poll a chain until it reads *target* value or *timeout* expires.

        Args:
            chain_name: Name of the chain to poll.
            target: Expected value.
            timeout: Maximum seconds to wait.
            poll_interval: Seconds between reads.

        Returns:
            ``True`` if the target value was reached.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            val = self.resolver.resolve(chain_name)
            if val == target:
                return True
            time.sleep(poll_interval)
        return False

    def monitor_chain(self, chain_name: str, callback: Callable[[Any], None],
                      poll_interval: float = 0.5) -> None:
        """Blocking: continuously poll a chain and call *callback* on change.

        This is useful for debugging / reverse-engineering — watch a
        memory value in real time.
        """
        last: Any = None
        logger.info("Monitoring chain '%s' (interval=%.2fs)", chain_name, poll_interval)
        try:
            while True:
                val = self.resolver.resolve(chain_name)
                if val != last:
                    callback(val)
                    last = val
                time.sleep(poll_interval)
        except KeyboardInterrupt:
            logger.info("Monitoring stopped")

    # ── Caching ──

    def _cache_valid(self, cache_key: str) -> bool:
        """Check if the player state cache is still fresh."""
        if self._cache_ttl <= 0:
            return False
        if cache_key == "player_state" and self._player_state_cache is not None:
            return (time.time() - self._cache_time) < self._cache_ttl
        return False

    def invalidate_cache(self) -> None:
        """Force a fresh read on next state access."""
        self._player_state_cache = None
        self._cache_time = 0.0

    # ── Hooks ──

    def add_state_hook(self, hook: Callable[[str, Any], None]) -> None:
        """Add a callback fired whenever player state is read.

        Signature: ``hook(event_name, data) -> None``
        """
        self._state_hooks.append(hook)

    def remove_state_hook(self, hook: Callable[[str, Any], None]) -> None:
        """Remove a state hook."""
        if hook in self._state_hooks:
            self._state_hooks.remove(hook)

    # ── Debug / diagnostics ──

    def dump_all_chains(self) -> dict[str, Any]:
        """Read and return every registered chain value (for debugging)."""
        return self.resolver.resolve_all()

    def get_diagnostics(self) -> dict[str, Any]:
        """Return comprehensive diagnostic info."""
        return {
            "calibrated": self._calibrated,
            "calibration_result": self._last_calibration.to_dict() if self._last_calibration else None,
            "chain_count": self.resolver.count,
            "chain_status": self.get_chain_status(),
            "process_info": self.process.get_process_info() if self.process.pid else None,
            "failure_rates": self.resolver.get_failure_rates(),
        }

    def print_diagnostics(self) -> None:
        """Print a human-readable diagnostic report to the log."""
        d = self.get_diagnostics()
        logger.info("=== StateExtractor Diagnostics ===")
        logger.info("Calibrated: %s", d["calibrated"])
        logger.info("Chains: %d", d["chain_count"])
        if d["calibration_result"]:
            cr = d["calibration_result"]
            logger.info("Last calibration: %d/%d (%.0f%%)",
                       cr["found"], cr["total"], cr["success_rate"] * 100)
        for name, status in (d.get("chain_status") or {}).items():
            valid = status.get("valid")
            flag = "OK" if valid else "FAIL"
            logger.info("  [%s] %s — %s", flag, name, status.get("description", ""))

    def __repr__(self) -> str:
        return (
            f"StateExtractor(chains={self.resolver.count}, "
            f"calibrated={self._calibrated}, pid={self.process.pid})"
        )

    def __enter__(self) -> StateExtractor:
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._calibration_path:
            try:
                self.save_calibration(self._calibration_path)
            except Exception as e:
                logger.warning("Auto-save calibration failed: %s", e)
