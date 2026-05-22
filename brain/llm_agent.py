"""
LLM strategist for deep strategic decisions in Dragon Universe.

Runs on a slower cycle (every 5-30 seconds) and provides high-level guidance:
build planning, transformation timing, training target selection, and combat
evaluation.  LLM calls are made asynchronously via a background thread so the
main loop is never blocked.

Supports both Anthropic (Claude) and OpenAI (GPT) APIs - Anthropic is tried
first and falls back to OpenAI on failure.  Recent decisions are cached to
avoid redundant API spend. Successful prompts are LRU-cached based on decision
outcome quality.  Retry logic with exponential backoff handles transient API
failures.

Features:
    * Anthropic-first with OpenAI fallback
    * Async LLM calls via background thread
    * LRU-style cache keyed on game-state hash
    * Prompt-level cache for successful strategies
    * Batch strategy planning (multi-step ahead)
    * Retry with exponential backoff
    * Rich game-knowledge system prompt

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
    """Deep strategic decision maker backed by a large language model.

    Key features:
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
            "LLMStrategist initialised (model=%s fallback=%s, cache_ttl=%.0fs)",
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
                with self._cache_lock:
                    self._cache[state_hash] = _CacheEntry(
                        decision=result, timestamp=time.time(), state_hash=state_hash
                    )
                return result

        # Launch async request
        self._spawn_async_request(
            self._call_llm_strategy_with_retry, game_state, history or []
        )

        # Return cached/stale or default immediately (non-blocking)
        if entry is not None:
            return entry.decision
        return StrategyDecision(
            action="idle",
            target="",
            reasoning="No cached strategy available - waiting on LLM.",
            priority=1,
        )

    def batch_strategies(
        self,
        game_state: GameState,
        n: int = 3,
        history: list[dict[str, Any]] | None = None,
    ) -> list[StrategyDecision]:
        """Plan multiple strategic steps ahead.

        Asks the LLM to produce a sequence of n decisions that form a
        coherent plan (e.g., "train for 5 min, then transform, then fight").

        Args:
            game_state: Current game state snapshot.
            n: Number of steps to plan ahead (default: 3).
            history: Optional list of past decisions/actions.

        Returns:
            List of StrategyDecision objects forming a plan. The first element
            is the immediate next action; subsequent elements are future steps.
        """
        prompt = self._build_strategy_prompt(game_state, history or [])
        prompt += f"\n\nPLAN AHEAD: Provide a sequence of {n} optimal actions, one per line, in order of execution. Each line should use the same format as above."

        try:
            content = self._call_llm_with_retry(prompt)
            decisions = self._parse_batch_response(content, n)

            # Link planned steps into each decision
            if len(decisions) > 1:
                for i, d in enumerate(decisions):
                    d.planned_steps = [
                        {"action": dec.action, "target": dec.target}
                        for dec in decisions[i + 1 :]
                    ]

            logger.info(
                "Batch strategy: %d steps planned (%s)",
                len(decisions),
                " -> ".join(d.action for d in decisions[:3]),
            )
            return decisions

        except Exception as exc:
            logger.warning("Batch strategy failed: %s", exc)
            # Return a single default decision
            return [
                StrategyDecision(
                    action="idle",
                    reasoning=f"Batch planning failed: {exc}",
                    priority=1,
                )
            ]

    def should_transform(self, game_state: GameState) -> bool:
        """Quick rule-based check for whether to transform now.

        Does not call the LLM - this is a fast heuristic for the hot path.

        Args:
            game_state: Current game state.

        Returns:
            True if transforming is recommended.
        """
        if game_state.current_transform:
            return False  # Already transformed

        if game_state.combat_active and game_state.health_pct > 0.5:
            return True  # Combat advantage

        if game_state.tier >= 20 and game_state.bp > 1_000_000:
            return True  # High tier - transform for efficiency

        return False

    def choose_training_target(self, game_state: GameState) -> str:
        """Recommend what to train and where.

        Uses embedded GameDB knowledge for a fast, rule-based decision.

        Args:
            game_state: Current game state.

        Returns:
            Recommended training activity (e.g. "leech", "time_chamber").
        """
        from knowledge.game_db import GameDatabase

        available = ["train"]
        if game_state.location == "Time Chamber":
            available.insert(0, "time_chamber")
        if game_state.tier >= 3:
            available.insert(0, "shadow_spar")
        if game_state.tier >= 8:
            available.insert(0, "meditation")

        # Leech if stronger players nearby
        stronger = [e for e in game_state.nearby_entities if e.type_ == "player"]
        if stronger and game_state.tier >= 3:
            available.insert(0, "leech")

        return GameDatabase.get_optimal_training_method(
            bp=game_state.bp,
            tier=game_state.tier,
            available_methods=available,
        )

    def evaluate_combat(self, game_state: GameState) -> CombatDecision:
        """Evaluate combat situation and recommend action.

        Purely rule-based for speed - complements the state machine's
        combat logic.

        Args:
            game_state: Current game state.

        Returns:
            CombatDecision with action, target, abilities, and priority.
        """
        enemy = game_state.strongest_nearby_enemy
        if enemy is None:
            return CombatDecision(action="idle", priority=1)

        hp_pct = game_state.health_pct

        if hp_pct < 0.20:
            return CombatDecision(
                action="flee",
                target=enemy.name,
                abilities=["dodge", "fly", "warp"],
                priority=10,
            )

        if hp_pct < 0.40:
            return CombatDecision(
                action="defend",
                target=enemy.name,
                abilities=["dodge", "regenerate", "block"],
                priority=8,
            )

        if hp_pct < 0.60 and not game_state.current_transform:
            return CombatDecision(
                action="transform",
                target=enemy.name,
                abilities=["transform", "target_lock", "power_up"],
                priority=7,
            )

        # Full offensive
        abilities = ["target_lock", "toggle_combo"]
        if game_state.current_transform:
            abilities.extend(["melee", "ki_blast", "special_attack"])
        else:
            abilities.extend(["melee", "melee", "ki_blast"])

        return CombatDecision(
            action="attack",
            target=enemy.name,
            abilities=abilities,
            priority=6,
        )

    def report_outcome(self, state_hash: str, outcome_score: float) -> None:
        """Report the outcome quality of a cached decision.

        This feedback loop updates the outcome_score on cached decisions,
        which is used to prioritise and evict cache entries. Positive
        outcomes reinforce the cached strategy; negative outcomes lead
        to faster eviction.

        Args:
            state_hash: The state hash from the original decision.
            outcome_score: Quality score 0.0 (terrible) to 1.0 (excellent).
        """
        with self._cache_lock:
            entry = self._cache.get(state_hash)
            if entry is not None:
                entry.outcome_score = outcome_score

        # Also update prompt cache if the prompt is known
        with self._prompt_cache_lock:
            for p_hash, p_entry in self._prompt_cache.items():
                # Update rolling average
                n = p_entry.use_count
                p_entry.avg_outcome_score = (
                    p_entry.avg_outcome_score * (n - 1) + outcome_score
                ) / max(n, 1)

        logger.debug(
            "Outcome reported for %s: score=%.2f",
            state_hash[:8] if len(state_hash) > 8 else state_hash,
            outcome_score,
        )

    def get_stats(self) -> dict[str, Any]:
        """Return strategist statistics for telemetry.

        Returns:
            Dictionary with cache stats, API call stats, and latency.
        """
        total_requests = self._cache_hits + self._cache_misses
        cache_hit_rate = (
            self._cache_hits / total_requests if total_requests > 0 else 0.0
        )
        avg_latency_ms = (
            self._total_latency_ms / max(self._api_calls, 1)
        )

        return {
            "cache_size": len(self._cache),
            "cache_hits": self._cache_hits,
            "cache_misses": self._cache_misses,
            "cache_hit_rate": round(cache_hit_rate, 3),
            "prompt_cache_size": len(self._prompt_cache),
            "prompt_cache_hits": self._prompt_cache_hits,
            "api_calls": self._api_calls,
            "api_errors": self._api_errors,
            "avg_latency_ms": round(avg_latency_ms, 1),
            "model": self._model,
            "fallback_model": self._fallback_model,
        }

    def clear_cache(self) -> None:
        """Clear all caches (decision cache + prompt cache)."""
        with self._cache_lock:
            self._cache.clear()
        with self._prompt_cache_lock:
            self._prompt_cache.clear()
            self._prompt_cache_order.clear()
        logger.info("All LLM strategy caches cleared")

    # -- async plumbing --------------------------------------------------------

    def _spawn_async_request(
        self,
        func: Callable[..., StrategyDecision],
        *args: Any,
        **kwargs: Any,
    ) -> None:
        """Launch *func* in a daemon thread and capture its return value."""

        def wrapper() -> None:
            try:
                result = func(*args, **kwargs)
                with self._pending_lock:
                    self._pending_result = result
            except Exception as exc:
                logger.error("Async LLM request failed: %s", exc, exc_info=True)
                with self._pending_lock:
                    self._pending_result = StrategyDecision(
                        action="idle",
                        target="",
                        reasoning=f"LLM error: {exc}",
                        priority=1,
                    )

        with self._pending_lock:
            self._pending_request = threading.Thread(target=wrapper, daemon=True)
            self._pending_request.start()

    # -- LLM calling with retry ------------------------------------------------

    def _call_llm_strategy_with_retry(
        self, game_state: GameState, history: list[dict[str, Any]]
    ) -> StrategyDecision:
        """Build prompt and call LLM with retry logic and prompt caching."""
        prompt = self._build_strategy_prompt(game_state, history)
        prompt_hash = hashlib.sha256(prompt.encode()).hexdigest()[:16]

        # Check prompt cache for successful previous results
        with self._prompt_cache_lock:
            cached_prompt = self._prompt_cache.get(prompt_hash)
            if cached_prompt is not None and cached_prompt.avg_outcome_score >= 0.5:
                logger.debug("Prompt cache hit for hash %s", prompt_hash)
                cached_prompt.use_count += 1
                self._prompt_cache_hits += 1
                return cached_prompt.decision

        # Call LLM with retry
        call_start = time.perf_counter()
        result = self._call_llm_with_retry(prompt)
        latency_ms = (time.perf_counter() - call_start) * 1000.0
        self._total_latency_ms += latency_ms

        decision = self._parse_llm_response(result)

        # Store in caches
        state_hash = self._hash_state(game_state)
        with self._cache_lock:
            self._cache[state_hash] = _CacheEntry(
                decision=decision,
                timestamp=time.time(),
                state_hash=state_hash,
            )

        # Store in prompt cache (LRU)
        with self._prompt_cache_lock:
            self._prompt_cache[prompt_hash] = _PromptCacheEntry(
                decision=decision,
                timestamp=time.time(),
                prompt_hash=prompt_hash,
            )
            self._prompt_cache_order.append(prompt_hash)
            self._evict_prompt_cache_if_needed()

        return decision

    def _call_llm_with_retry(self, prompt: str) -> str:
        """Call LLM API with exponential backoff retry.

        Tries Anthropic first, then falls back to OpenAI.
        Each provider gets its own retry cycle.

        Args:
            prompt: The full user prompt text.

        Returns:
            Raw LLM response text.
        """
        # Try Anthropic first with retries
        last_error: Exception | None = None
        for attempt in range(self._retry_config.max_retries):
            try:
                return self._call_anthropic(prompt)
            except Exception as exc:
                last_error = exc
                self._api_errors += 1
                if attempt < self._retry_config.max_retries - 1:
                    delay = self._retry_config.get_delay(attempt)
                    logger.warning(
                        "Anthropic call failed (attempt %d/%d): %s. "
                        "Retrying in %.1fs...",
                        attempt + 1,
                        self._retry_config.max_retries,
                        exc,
                        delay,
                    )
                    time.sleep(delay)

        logger.warning(
            "Anthropic call failed after %d attempts (%s), trying OpenAI fallback",
            self._retry_config.max_retries,
            last_error,
        )

        # Fallback to OpenAI with retries
        for attempt in range(self._retry_config.max_retries):
            try:
                return self._call_openai(prompt)
            except Exception as exc:
                last_error = exc
                self._api_errors += 1
                if attempt < self._retry_config.max_retries - 1:
                    delay = self._retry_config.get_delay(attempt)
                    logger.warning(
                        "OpenAI fallback failed (attempt %d/%d): %s. "
                        "Retrying in %.1fs...",
                        attempt + 1,
                        self._retry_config.max_retries,
                        exc,
                        delay,
                    )
                    time.sleep(delay)

        raise RuntimeError(
            f"Both LLM providers failed after retries. Last error: {last_error}"
        )

    def _call_anthropic(self, prompt: str) -> str:
        """Call Anthropic Claude API."""
        try:
            import anthropic
        except ImportError:
            raise RuntimeError("anthropic package not installed")

        if self._anthropic_client is None:
            api_key = self._api_key or os.environ.get("ANTHROPIC_API_KEY")
            if not api_key:
                raise RuntimeError("No Anthropic API key available")
            self._anthropic_client = anthropic.Anthropic(api_key=api_key)

        self._api_calls += 1
        response = self._anthropic_client.messages.create(
            model=self._model,
            max_tokens=512,
            system=self._system_prompt,
            messages=[{"role": "user", "content": prompt}],
        )

        content = response.content[0].text if response.content else ""
        return content

    def _call_openai(self, prompt: str) -> str:
        """Call OpenAI ChatCompletion API."""
        try:
            import openai
        except ImportError:
            raise RuntimeError("openai package not installed")

        if self._openai_client is None:
            api_key = self._api_key or os.environ.get("OPENAI_API_KEY")
            if not api_key:
                raise RuntimeError("No OpenAI API key available")
            self._openai_client = openai.OpenAI(api_key=api_key)

        self._api_calls += 1
        response = self._openai_client.chat.completions.create(
            model=self._fallback_model,
            max_tokens=512,
            messages=[
                {"role": "system", "content": self._system_prompt},
                {"role": "user", "content": prompt},
            ],
        )

        content = response.choices[0].message.content or ""
        return content

    # -- prompt building -------------------------------------------------------

    def _build_system_prompt(self) -> str:
        """Return the comprehensive system prompt injected on every LLM call.

        Contains embedded game knowledge about Dragon Universe mechanics,
        races, training methods, and damage formulas.
        """
        return (
            "You are an expert strategist for the BYOND game Dragon Universe (DU). "
            "You help players make optimal decisions about training, combat, "
            "transformations, and character builds. You have deep knowledge of "
            "game mechanics and always consider risk vs reward.\n\n"
            "=== GAME KNOWLEDGE ===\n\n"
            "RACES & MULTIPLIERS:\n"
            "- Saiyan (2.0x BP, 3.0x Zenkai, forms: SSJ/SSJ2/SSJ3/SSJG/SSJB/Instinct)\n"
            "- Majin (2.55x BP, absorb ability, forms: Super/Perfected)\n"
            "- Demi-God (2.5x BP, God Ki access)\n"
            "- Frost Lord (2.2x BP, 5.6M ascension cost, forms: 1st-3rd/Final/Golden)\n"
            "- Bio-Android (2.1x BP, regeneration ability)\n"
            "- Alien (2.0x BP, Jiren variant: 2.0x+ max stats)\n"
            "- Shadow Dragon (2.3x BP)\n"
            "- Human (1.5x BP, Mystic/Ultimate forms)\n"
            "- Namekian (1.8x BP, regeneration)\n"
            "- Half-Saiyan (1.9x BP)\n\n"
            "TRAINING METHODS (sorted by efficiency):\n"
            "1. Leech (5.0x, requires 200-500% stronger player nearby)\n"
            "2. Time Chamber (4.0x, 20min real/21h game time)\n"
            "3. Shadow Spar (2.5x, requires training partner)\n"
            "4. Meditation (1.5x, requires Force stat 12+)\n"
            "5. Basic Train (1.0x, always available)\n\n"
            "COMBAT MECHANICS:\n"
            "- Damage = (attacker_stat * tier_multiplier) - (defender_stat * 0.5 * tier_multiplier)\n"
            "- Stat Mod = floor((stat - 6) / 3)\n"
            "- Ascension cost: 800,000 * BP modifier\n"
            "- 6 core stats: Str, Dur, Force, Res, Speed, Off, Def\n\n"
            "STRATEGIC PRINCIPLES:\n"
            "- Transform before engaging strong enemies\n"
            "- Flee if health < 30% against stronger opponents\n"
            "- Leech train whenever a strong player is available\n"
            "- Use Time Chamber during peak efficiency windows\n"
            "- Balance BP grinding with stat training\n"
            "- Consider Zenkai healing for Saiyans (get low HP, recover, gain BP)\n\n"
            "Respond in this exact format:\n"
            "ACTION: <train|combat|explore|flee|recover|transform|idle|move|interact>\n"
            "TARGET: <specific target/location/ability>\n"
            "PRIORITY: <1-10>\n"
            "CONFIDENCE: <0.0-1.0>\n"
            "REASONING: <one sentence explanation>"
        )

    def _build_strategy_prompt(
        self, gs: GameState, history: list[dict[str, Any]]
    ) -> str:
        """Build the user prompt from the current game state."""
        enemy = gs.strongest_nearby_enemy
        enemy_desc = "None"
        if enemy:
            enemy_desc = (
                f"{enemy.name} ({enemy.type_}) at distance {enemy.distance:.0f}, "
                f"health ~{enemy.health_pct or 'unknown'}"
            )

        lines = [
            "Current game state:",
            f"- Race: {gs.race}, Tier: {gs.tier}, BP: {gs.bp:,}",
            f"- Health: {gs.health[0]}/{gs.health[1]} ({gs.health_pct:.0%})",
            f"- Energy: {gs.energy[0]}/{gs.energy[1]} ({gs.energy_pct:.0%})",
            f"- Location: {gs.location}",
            f"- State: {gs.current_state}",
            f"- Transform: {gs.current_transform or 'Base'}",
            f"- Combat active: {gs.combat_active}",
            f"- Flying: {gs.is_flying}",
            f"- Nearby entities: {len(gs.nearby_entities)} ({enemy_desc})",
            f"- Recent chat: {gs.chat_messages[-3:] if gs.chat_messages else 'none'}",
        ]

        if history:
            lines.append("\nRecent actions:")
            for entry in history[-5:]:
                lines.append(f"- {entry}")

        lines.append("\nWhat is the optimal next action?")
        return "\n".join(lines)

    # -- response parsing ------------------------------------------------------

    @staticmethod
    def _parse_llm_response(content: str) -> StrategyDecision:
        """Parse the structured LLM response into a StrategyDecision."""
        action = "idle"
        target = ""
        priority = 3
        confidence = 0.7
        reasoning = ""

        for line in content.splitlines():
            line = line.strip()
            if line.lower().startswith("action:"):
                action = line.split(":", 1)[1].strip()
            elif line.lower().startswith("target:"):
                target = line.split(":", 1)[1].strip()
            elif line.lower().startswith("priority:"):
                try:
                    priority = int(line.split(":", 1)[1].strip())
                except ValueError:
                    priority = 3
            elif line.lower().startswith("confidence:"):
                try:
                    confidence = float(line.split(":", 1)[1].strip())
                except ValueError:
                    confidence = 0.7
            elif line.lower().startswith("reasoning:"):
                reasoning = line.split(":", 1)[1].strip()

        # Validate action
        valid_actions = {
            "train", "combat", "explore", "flee", "recover", "transform",
            "idle", "move", "interact",
        }
        if action not in valid_actions:
            action = "idle"

        priority = max(1, min(10, priority))
        confidence = max(0.0, min(1.0, confidence))

        logger.debug(
            "Parsed LLM response: action=%s target=%s priority=%d "
            "confidence=%.2f reasoning=%s",
            action,
            target,
            priority,
            confidence,
            reasoning[:60],
        )
        return StrategyDecision(
            action=action,
            target=target,
            reasoning=reasoning,
            priority=priority,
            confidence=confidence,
        )

    def _parse_batch_response(
        self, content: str, n: int
    ) -> list[StrategyDecision]:
        """Parse a batch (multi-step) LLM response.

        Expects each step to be separated by a blank line or numbered.
        Falls back to single-decision parsing if the format is unexpected.
        """
        decisions: list[StrategyDecision] = []

        # Try splitting by blank lines first
        chunks = content.split("\n\n")
        for chunk in chunks:
            if not chunk.strip():
                continue
            # Check if this chunk looks like a decision
            if any(line.lower().startswith("action:") for line in chunk.splitlines()):
                decisions.append(self._parse_llm_response(chunk))

            if len(decisions) >= n:
                break

        # If no valid decisions found, treat the whole thing as one decision
        if not decisions:
            decisions.append(self._parse_llm_response(content))

        return decisions[:n]

    # -- cache helpers ---------------------------------------------------------

    @staticmethod
    def _hash_state(gs: GameState) -> str:
        """Create a compact hash of the game state for cache keys."""
        key = (
            f"{gs.race}_{gs.tier}_{gs.bp}_{int(gs.health_pct * 100)}_"
            f"{int(gs.energy_pct * 100)}_{gs.current_state}_"
            f"{gs.current_transform}_{gs.location}_"
            f"{gs.combat_active}_{len(gs.nearby_entities)}"
        )
        return key

    def _evict_prompt_cache_if_needed(self) -> None:
        """Evict least-recently used prompt cache entries if over size limit."""
        while len(self._prompt_cache) > self.PROMPT_CACHE_MAX_SIZE:
            # Find the least valuable entry (lowest outcome score * recency)
            now = time.time()
            worst_key = None
            worst_score = float("inf")

            for key, entry in self._prompt_cache.items():
                age_s = now - entry.timestamp
                value = entry.avg_outcome_score / max(age_s, 1.0)
                if value < worst_score:
                    worst_score = value
                    worst_key = key

            if worst_key is not None:
                del self._prompt_cache[worst_key]
                if worst_key in self._prompt_cache_order:
                    self._prompt_cache_order.remove(worst_key)
            else:
                break

    def __repr__(self) -> str:
        stats = self.get_stats()
        return (
            f"LLMStrategist(model={self._model}, "
            f"cache={stats['cache_size']}, "
            f"cache_hit_rate={stats['cache_hit_rate']:.1%}, "
            f"api_calls={stats['api_calls']})"
        )
