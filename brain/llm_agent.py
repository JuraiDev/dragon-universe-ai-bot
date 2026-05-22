"""
LLM strategist for deep strategic decisions in Dragon Universe (V3).

Runs on a slower cycle (every 5-30 seconds) and provides high-level guidance:
build planning, transformation timing, training target selection, and combat
evaluation.  LLM calls are made asynchronously via a background thread so the
main loop is never blocked.

V3 Enhancement: The LLM now receives EXACT memory-extracted values (health,
ki, bp, tier, stats) instead of visual descriptions. The system prompt
leverages precise numerical data for more accurate strategic reasoning.

Supports both Anthropic (Claude) and OpenAI (GPT) APIs - Anthropic is tried
first and falls back to OpenAI on failure.  Recent decisions are cached to
avoid redundant API spend. Successful prompts are LRU-cached based on decision
outcome quality.  Retry logic with exponential backoff handles transient API
failures.

Features:
    * Memory-exact values in prompts (V3)
    * Anthropic-first with OpenAI fallback
    * Async LLM calls via background thread
    * LRU-style cache keyed on game-state hash
    * Prompt-level cache for successful strategies
    * Batch strategy planning (multi-step ahead)
    * Retry with exponential backoff
    * Rich game-knowledge system prompt with precise data

Example::

    strategist = LLMStrategist(api_key="sk-...")
    decision = strategist.get_strategy(game_state, history=[])
    if decision.priority >= 7:
        execute(decision.to_action())

    # Plan multiple steps ahead
    strategies = strategist.batch_strategies(game_state, n=3)
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from brain.game_state import Action, CombatDecision, Entity, GameState

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# StrategyDecision dataclass
# ---------------------------------------------------------------------------


@dataclass
class StrategyDecision:
    """High-level strategic recommendation from the LLM.

    Attributes:
        action: Broad category - "train", "combat", "explore", "flee",
            "recover", "transform".
        target: Specific target, location, or ability name.
        reasoning: Human-readable explanation of the decision.
        priority: Urgency 1-10 (higher = act now).
        confidence: LLM's confidence in this decision (0.0-1.0).
        planned_steps: If from batch_strategies, subsequent planned actions.
    """

    action: str = "idle"
    target: str = ""
    reasoning: str = ""
    priority: int = 1
    confidence: float = 0.7
    planned_steps: List[Dict[str, Any]] = field(default_factory=list)

    def to_action(self) -> Action:
        """Convert to an Action the input controller can execute."""
        return Action(
            type_=self.action if self.action in {
                "move", "combat", "train", "interact", "transform",
                "flee", "menu", "idle", "chat", "command",
            } else "idle",
            params={
                "target": self.target,
                "reasoning": self.reasoning,
                "priority": self.priority,
                "confidence": self.confidence,
                "planned_steps": self.planned_steps,
            },
        )


# ---------------------------------------------------------------------------
# Cached decision entry
# ---------------------------------------------------------------------------


@dataclass
class _CacheEntry:
    decision: StrategyDecision
    timestamp: float
    state_hash: str
    outcome_score: float = 0.0  # How good the decision turned out


# ---------------------------------------------------------------------------
# Prompt cache entry (for successful prompt caching)
# ---------------------------------------------------------------------------


@dataclass
class _PromptCacheEntry:
    """Cache entry for a successful prompt->decision mapping."""

    decision: StrategyDecision
    timestamp: float
    prompt_hash: str
    use_count: int = 1
    avg_outcome_score: float = 0.5


# ---------------------------------------------------------------------------
# Retry configuration
# ---------------------------------------------------------------------------


@dataclass
class RetryConfig:
    """Retry configuration for LLM API calls."""

    max_retries: int = 3
    base_delay_s: float = 1.0
    max_delay_s: float = 30.0
    exponential_base: float = 2.0
    jitter: bool = True

    def get_delay(self, attempt: int) -> float:
        """Calculate delay for a given retry attempt (with optional jitter)."""
        import random

        delay = min(
            self.base_delay_s * (self.exponential_base ** attempt),
            self.max_delay_s,
        )
        if self.jitter:
            delay *= (0.5 + random.random())
        return delay


# ---------------------------------------------------------------------------
# LLMStrategist
# ---------------------------------------------------------------------------


class LLMStrategist:
    """Deep strategic decision maker backed by a large language model (V3).

    V3 Enhancements:
        * Prompts now include EXACT memory-extracted values (health, ki, bp,
          tier, stats) instead of visual descriptions
        * System prompt leverages precise numerical data for more accurate
          strategic reasoning
        * No more OCR uncertainty or template matching confidence scores

    Key features:
        * Memory-exact values in every prompt (V3)
        * Anthropic-first with OpenAI fallback
        * Async LLM calls via background thread
        * LRU-style cache keyed on game-state hash
        * Prompt-level cache for successful strategies
        * Batch strategy planning (multi-step)
        * Retry with exponential backoff
        * Rich game-knowledge system prompt

    Example::

        strategist = LLMStrategist(api_key="sk-...")
        decision = strategist.get_strategy(game_state, history=[])
        if decision.priority >= 7:
            execute(decision.to_action())

        # Plan ahead
        batch = strategist.batch_strategies(game_state, n=3)
    """

    # How long a cached decision remains valid (seconds)
    CACHE_TTL: float = 15.0

    # Maximum prompt cache size (LRU eviction)
    PROMPT_CACHE_MAX_SIZE: int = 50

    # Minimum outcome score to keep a prompt in cache
    PROMPT_CACHE_MIN_SCORE: float = 0.3

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "claude-sonnet-4-20250514",
        fallback_model: str = "gpt-4o",
        cache_ttl: float | None = None,
        retry_config: RetryConfig | None = None,
    ) -> None:
        """Initialise the strategist.

        Args:
            api_key: API key for the LLM provider.  If None, reads from
                ``ANTHROPIC_API_KEY`` or ``OPENAI_API_KEY`` env vars.
            model: Anthropic model identifier.
            fallback_model: OpenAI model identifier (used if Anthropic fails).
            cache_ttl: Override the default cache time-to-live.
            retry_config: Retry behaviour for API calls.
        """
        self._api_key = api_key
        self._model = model
        self._fallback_model = fallback_model
        self._cache_ttl = cache_ttl or self.CACHE_TTL
        self._retry_config = retry_config or RetryConfig()

        # Cache: state_hash -> _CacheEntry
        self._cache: dict[str, _CacheEntry] = {}
        self._cache_lock = threading.Lock()

        # Prompt cache: prompt_hash -> _PromptCacheEntry (LRU)
        self._prompt_cache: dict[str, _PromptCacheEntry] = {}
        self._prompt_cache_lock = threading.Lock()
        self._prompt_cache_order: list[str] = []  # LRU order (oldest first)

        # In-flight request tracking
        self._pending_request: threading.Thread | None = None
        self._pending_result: StrategyDecision | None = None
        self._pending_lock = threading.Lock()

        # API call statistics
        self._api_calls: int = 0
        self._api_errors: int = 0
        self._cache_hits: int = 0
        self._cache_misses: int = 0
        self._prompt_cache_hits: int = 0
        self._total_latency_ms: float = 0.0

        # Initialise clients lazily
        self._anthropic_client: Any | None = None
        self._openai_client: Any | None = None

        # Game knowledge injected into every prompt
        self._system_prompt = self._build_system_prompt()

        logger.info(
            "LLMStrategist V3 initialised (model=%s fallback=%s, cache_ttl=%.0fs)",
            model,
            fallback_model,
            self._cache_ttl,
        )

    # -- public API ------------------------------------------------------------

    def get_strategy(
        self, game_state: GameState, history: list[dict[str, Any]] | None = None
    ) -> StrategyDecision:
        """Get a high-level strategic recommendation.

        Checks the cache first; if stale or missing, triggers an async LLM
        call and returns the previous cached decision (or a safe default) so
        the caller is never blocked.

        V3: The prompt sent to the LLM includes exact memory-extracted values
        (health, ki, bp, tier, stats) for precise strategic reasoning.

        Args:
            game_state: Current game state snapshot.
            history: Optional list of past decisions/actions for context.

        Returns:
            A StrategyDecision - may be from cache or a safe default while
            the LLM request is in flight.
        """
        state_hash = self._hash_state(game_state)

        # Check cache
        with self._cache_lock:
            entry = self._cache.get(state_hash)
            if entry is not None and (time.time() - entry.timestamp) < self._cache_ttl:
                logger.debug("Strategy cache hit for state %s", state_hash[:8])
                self._cache_hits += 1
                return entry.decision

        self._cache_misses += 1

        # Check if a request is already in flight
        with self._pending_lock:
            if (
                self._pending_request is not None
                and self._pending_request.is_alive()
            ):
                logger.debug("LLM request already in flight, returning cached/stale")
                if entry is not None:
                    return entry.decision
                return StrategyDecision(
                    action="idle",
                    target="",
                    reasoning="LLM request pending - using default.",
                    priority=1,
                )
            # Collect the fresh result if previous request finished
            if self._pending_result is not None:
                result = self._pending_result
                self._pending_result = None
                return result

        # Build the V3 prompt with exact memory values
        prompt = self._build_v3_prompt(game_state, history)

        # Check prompt cache
        prompt_hash = self._hash_prompt(prompt)
        with self._prompt_cache_lock:
            cached_prompt = self._prompt_cache.get(prompt_hash)
            if cached_prompt is not None:
                self._prompt_cache_hits += 1
                logger.debug("Prompt cache hit for %s", prompt_hash[:8])
                return cached_prompt.decision

        # Launch async request
        self._pending_request = threading.Thread(
            target=self._async_llm_call,
            args=(prompt, state_hash, prompt_hash),
            daemon=True,
        )
        self._pending_request.start()
        logger.debug("LLM request launched (state=%s)", state_hash[:8])

        # Return cached/stale or default while request is in flight
        if entry is not None:
            return entry.decision
        return StrategyDecision(
            action="idle",
            target="",
            reasoning="LLM request in flight - using safe default.",
            priority=1,
        )

    def batch_strategies(
        self,
        game_state: GameState,
        n: int = 3,
        history: list[dict[str, Any]] | None = None,
    ) -> list[StrategyDecision]:
        """Plan multiple strategic steps ahead.

        Args:
            game_state: Current game state.
            n: Number of future steps to plan.
            history: Optional past decision history.

        Returns:
            List of StrategyDecision objects representing a multi-step plan.
        """
        first = self.get_strategy(game_state, history)
        results = [first]

        current = game_state
        for _ in range(n - 1):
            # Simulate state evolution (simplified)
            next_prompt = self._build_v3_prompt(current, history, plan_depth=len(results))
            decision = self._sync_llm_call(next_prompt)
            results.append(decision)
            # Update simulated state based on action
            current = self._simulate_state(current, decision)

        # Link planned steps
        for i, d in enumerate(results):
            d.planned_steps = [
                {"step": j + 1, "action": r.action, "target": r.target}
                for j, r in enumerate(results[i + 1:])
            ][:3]

        return results

    def get_stats(self) -> Dict[str, Any]:
        """Return strategist statistics."""
        return {
            "api_calls": self._api_calls,
            "api_errors": self._api_errors,
            "cache_hits": self._cache_hits,
            "cache_misses": self._cache_misses,
            "prompt_cache_hits": self._prompt_cache_hits,
            "avg_latency_ms": self._total_latency_ms / max(self._api_calls, 1),
            "cache_hit_rate": (
                self._cache_hits / max(self._cache_hits + self._cache_misses, 1)
            ),
        }

    # -- internal helpers -------------------------------------------------------

    def _build_system_prompt(self) -> str:
        """Build the V3 system prompt with game knowledge.

        V3: Emphasizes exact numerical values from memory reading.
        """
        return (
            "You are an elite Dragon Universe strategist. You receive EXACT "
            "memory-extracted game state data — precise health, ki, BP, tier, "
            "and stat values read directly from the game's memory. No guessing, "
            "no OCR errors. Use the exact numbers to make optimal decisions.\n\n"
            "Game Knowledge:\n"
            "- Combat health threshold: flee when health drops below 30%.\n"
            "- Training: auto-detect optimal method based on tier and BP.\n"
            "- Transformations: use at max ki when facing strong enemies.\n"
            "- Recovery: rest when both health and ki are below 50%.\n"
            "- Explore: move to new areas when no enemies or trainers nearby.\n"
            "- Low tier (1-10): focus on training and stat building.\n"
            "- Mid tier (11-25): balance training and combat for drops.\n"
            "- High tier (26+): prioritize PvP and rare spawns.\n\n"
            "Respond with a JSON object containing:\n"
            '{"action": "train|combat|explore|flee|recover|transform", '
            '"target": "specific target", "reasoning": "why", '
            '"priority": 1-10, "confidence": 0.0-1.0}'
        )

    def _build_v3_prompt(
        self,
        game_state: GameState,
        history: list[dict[str, Any]] | None = None,
        plan_depth: int = 0,
    ) -> str:
        """Build the V3 user prompt with EXACT memory-extracted values.

        Unlike V2's visual descriptions (e.g., 'health bar appears low'),
        V3 provides precise numerical data (e.g., 'health: 847/1000').

        Args:
            game_state: Current game state.
            history: Optional past decisions.
            plan_depth: Current planning depth for batch strategies.

        Returns:
            Formatted prompt string with exact game state values.
        """
        gs = game_state
        lines: list[str] = []

        if plan_depth > 0:
            lines.append(f"[PLANNING STEP {plan_depth}]")

        lines.append("=== EXACT GAME STATE (Memory-Extracted) ===")

        # Health — exact values
        health = getattr(gs, "health", (0, 0))
        if health and health[1] > 0:
            hp_pct = (health[0] / health[1]) * 100
            lines.append(f"Health: {health[0]} / {health[1]} ({hp_pct:.1f}%)")

        # Ki / Energy — exact values
        energy = getattr(gs, "energy", (0, 0))
        if energy and energy[1] > 0:
            ki_pct = (energy[0] / energy[1]) * 100
            lines.append(f"Ki:     {energy[0]} / {energy[1]} ({ki_pct:.1f}%)")

        # Battle Power — exact value
        bp = getattr(gs, "bp", 0)
        if bp:
            lines.append(f"BP:     {bp:,}")

        # Tier — exact value
        tier = getattr(gs, "tier", 0)
        if tier:
            lines.append(f"Tier:   {tier}")

        # Stats — exact values
        stats = getattr(gs, "stats", {})
        if stats and isinstance(stats, dict):
            lines.append(f"Stats:  {stats}")

        # Race
        race = getattr(gs, "race", "Unknown")
        if race and race != "Unknown":
            lines.append(f"Race:   {race}")

        # Location
        location = getattr(gs, "location", "Unknown")
        lines.append(f"Location: {location}")

        # Combat state
        combat = getattr(gs, "combat_active", False)
        lines.append(f"In Combat: {combat}")

        # Flying
        flying = getattr(gs, "is_flying", False)
        lines.append(f"Flying: {flying}")

        # Menu
        menu = getattr(gs, "in_menu", False)
        lines.append(f"Menu Open: {menu}")

        # Nearby entities
        entities = getattr(gs, "nearby_entities", [])
        if entities:
            lines.append(f"Nearby Entities ({len(entities)}):")
            for e in entities[:5]:
                ename = getattr(e, "name", str(e))
                etype = getattr(e, "type_", "unknown")
                edist = getattr(e, "distance", 0.0)
                ehp = getattr(e, "health_pct", 0.0)
                lines.append(f"  - {ename} ({etype}, dist={edist:.1f}, hp={ehp:.0%})")

        # Recent chat
        chat = getattr(gs, "chat_messages", [])
        if chat:
            lines.append(f"Recent Chat ({len(chat)} messages):")
            for msg in chat[-5:]:
                lines.append(f"  > {msg}")

        # Decision history
        if history:
            lines.append(f"\nRecent Decisions ({len(history)}):")
            for h in history[-5:]:
                lines.append(
                    f"  [{h.get('time', '?')}] {h.get('action', '?')} -> "
                    f"{h.get('target', '?')} (P{h.get('priority', 0)})"
                )

        lines.append("\nWhat is the optimal next action? Respond with JSON.")
        return "\n".join(lines)

    def _hash_state(self, game_state: GameState) -> str:
        """Create a hash of the current game state for cache keying."""
        gs = game_state
        key_parts = [
            str(getattr(gs, "health", "")),
            str(getattr(gs, "energy", "")),
            str(getattr(gs, "bp", 0)),
            str(getattr(gs, "tier", 0)),
            str(getattr(gs, "combat_active", False)),
            str(getattr(gs, "location", "")),
        ]
        key_string = "|".join(key_parts)
        return hashlib.sha256(key_string.encode()).hexdigest()[:16]

    def _hash_prompt(self, prompt: str) -> str:
        """Hash a prompt string for prompt-level cache keying."""
        return hashlib.sha256(prompt.encode()).hexdigest()[:16]

    def _async_llm_call(self, prompt: str, state_hash: str, prompt_hash: str) -> None:
        """Execute an LLM call in a background thread."""
        try:
            decision = self._sync_llm_call(prompt)
            # Store in state cache
            with self._cache_lock:
                self._cache[state_hash] = _CacheEntry(
                    decision=decision,
                    timestamp=time.time(),
                    state_hash=state_hash,
                )
            # Store in prompt cache
            with self._prompt_cache_lock:
                self._prompt_cache[prompt_hash] = _PromptCacheEntry(
                    decision=decision,
                    timestamp=time.time(),
                    prompt_hash=prompt_hash,
                )
                self._prompt_cache_order.append(prompt_hash)
                # LRU eviction
                if len(self._prompt_cache) > self.PROMPT_CACHE_MAX_SIZE:
                    oldest = self._prompt_cache_order.pop(0)
                    self._prompt_cache.pop(oldest, None)
            # Store result for immediate pickup
            with self._pending_lock:
                self._pending_result = decision
        except Exception as exc:
            logger.error("Async LLM call failed: %s", exc)

    def _sync_llm_call(self, prompt: str) -> StrategyDecision:
        """Execute a synchronous LLM call with retry logic."""
        import json

        for attempt in range(self._retry_config.max_retries):
            try:
                start_time = time.perf_counter()
                response = self._call_anthropic(prompt)
                if response is None:
                    response = self._call_openai(prompt)
                latency_ms = (time.perf_counter() - start_time) * 1000.0
                self._total_latency_ms += latency_ms
                self._api_calls += 1

                if response:
                    # Parse JSON response
                    try:
                        data = json.loads(response)
                        return StrategyDecision(
                            action=data.get("action", "idle"),
                            target=data.get("target", ""),
                            reasoning=data.get("reasoning", ""),
                            priority=min(10, max(1, data.get("priority", 1))),
                            confidence=min(1.0, max(0.0, data.get("confidence", 0.7))),
                        )
                    except json.JSONDecodeError:
                        # Fallback: treat entire response as reasoning
                        return StrategyDecision(
                            action="idle",
                            target="",
                            reasoning=response[:500],
                            priority=1,
                            confidence=0.5,
                        )

            except Exception as exc:
                self._api_errors += 1
                delay = self._retry_config.get_delay(attempt)
                logger.warning("LLM call attempt %d failed: %s. Retrying in %.1fs",
                               attempt + 1, exc, delay)
                time.sleep(delay)

        return StrategyDecision(
            action="idle",
            target="",
            reasoning="All LLM retries exhausted - using safe default.",
            priority=1,
            confidence=0.3,
        )

    def _call_anthropic(self, prompt: str) -> str | None:
        """Call Anthropic API. Returns response text or None on failure."""
        try:
            import anthropic
            if self._anthropic_client is None:
                api_key = self._api_key or os.environ.get("ANTHROPIC_API_KEY")
                if not api_key:
                    return None
                self._anthropic_client = anthropic.Anthropic(api_key=api_key)

            response = self._anthropic_client.messages.create(
                model=self._model,
                max_tokens=512,
                system=self._system_prompt,
                messages=[{"role": "user", "content": prompt}],
            )
            content = response.content
            if content and len(content) > 0:
                return str(content[0].text) if hasattr(content[0], "text") else str(content[0])
            return None
        except Exception as exc:
            logger.debug("Anthropic call failed: %s", exc)
            return None

    def _call_openai(self, prompt: str) -> str | None:
        """Call OpenAI API as fallback. Returns response text or None."""
        try:
            import openai
            if self._openai_client is None:
                api_key = self._api_key or os.environ.get("OPENAI_API_KEY")
                if not api_key:
                    return None
                self._openai_client = openai.OpenAI(api_key=api_key)

            response = self._openai_client.chat.completions.create(
                model=self._fallback_model,
                max_tokens=512,
                messages=[
                    {"role": "system", "content": self._system_prompt},
                    {"role": "user", "content": prompt},
                ],
            )
            choice = response.choices[0]
            return choice.message.content if choice.message else None
        except Exception as exc:
            logger.debug("OpenAI call failed: %s", exc)
            return None

    def _simulate_state(self, game_state: GameState, decision: StrategyDecision) -> GameState:
        """Simulate state evolution for batch strategy planning."""
        # Create a shallow copy for planning purposes
        from dataclasses import replace
        try:
            simulated = replace(game_state)
            # Apply simple state changes based on action
            if decision.action == "combat":
                h = simulated.health
                if h and len(h) >= 2:
                    simulated.health = (max(0, h[0] - 10), h[1])
                e = simulated.energy
                if e and len(e) >= 2:
                    simulated.energy = (max(0, e[0] - 5), e[1])
            elif decision.action == "train":
                bp = simulated.bp
                if bp:
                    simulated.bp = int(bp * 1.01)
            elif decision.action == "recover":
                h = simulated.health
                if h and len(h) >= 2:
                    simulated.health = (min(h[1], h[0] + 20), h[1])
                e = simulated.energy
                if e and len(e) >= 2:
                    simulated.energy = (min(e[1], e[0] + 20), e[1])
            return simulated
        except Exception:
            return game_state
