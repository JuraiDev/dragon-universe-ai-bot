"""
LLM strategist for deep strategic decisions in Dragon Universe.

Runs on a slower cycle (every 5–30 seconds) and provides high-level guidance:
build planning, transformation timing, training target selection, and combat
evaluation.  LLM calls are made asynchronously via a background thread so the
main loop is never blocked.

Supports both Anthropic (Claude) and OpenAI (GPT) APIs — Anthropic is tried
first and falls back to OpenAI on failure.  Recent decisions are cached to
avoid redundant API spend.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from brain.game_state import Action, CombatDecision, Entity, GameState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# StrategyDecision dataclass
# ---------------------------------------------------------------------------


@dataclass
class StrategyDecision:
    """High-level strategic recommendation from the LLM.

    Attributes:
        action: Broad category — "train", "combat", "explore", "flee",
            "recover", "transform".
        target: Specific target, location, or ability name.
        reasoning: Human-readable explanation of the decision.
        priority: Urgency 1–10 (higher = act now).
    """

    action: str = "idle"
    target: str = ""
    reasoning: str = ""
    priority: int = 1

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


# ---------------------------------------------------------------------------
# LLMStrategist
# ---------------------------------------------------------------------------


class LLMStrategist:
    """Deep strategic decision maker backed by a large language model.

    Key features:
        * Anthropic-first with OpenAI fallback
        * Async LLM calls via background thread
        * LRU-style cache keyed on game-state hash
        * Rich game-knowledge system prompt

    Example::

        strategist = LLMStrategist(api_key="sk-...")
        decision = strategist.get_strategy(game_state, history=[])
        if decision.priority >= 7:
            execute(decision.to_action())
    """

    # How long a cached decision remains valid (seconds)
    CACHE_TTL: float = 15.0

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "claude-sonnet-4-20250514",
        fallback_model: str = "gpt-4o",
        cache_ttl: float | None = None,
    ) -> None:
        """Initialise the strategist.

        Args:
            api_key: API key for the LLM provider.  If None, reads from
                ``ANTHROPIC_API_KEY`` or ``OPENAI_API_KEY`` env vars.
            model: Anthropic model identifier.
            fallback_model: OpenAI model identifier (used if Anthropic fails).
            cache_ttl: Override the default cache time-to-live.
        """
        self._api_key = api_key
        self._model = model
        self._fallback_model = fallback_model
        self._cache_ttl = cache_ttl or self.CACHE_TTL

        # Cache: state_hash -> _CacheEntry
        self._cache: dict[str, _CacheEntry] = {}
        self._cache_lock = threading.Lock()

        # In-flight request tracking
        self._pending_request: threading.Thread | None = None
        self._pending_result: StrategyDecision | None = None
        self._pending_lock = threading.Lock()

        # Initialise clients lazily
        self._anthropic_client: Any | None = None
        self._openai_client: Any | None = None

        # Game knowledge injected into every prompt
        self._system_prompt = self._build_system_prompt()

        logger.info(
            "LLMStrategist initialised (model=%s fallback=%s)",
            model,
            fallback_model,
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
            A StrategyDecision — may be from cache or a safe default while
            the LLM request is in flight.
        """
        state_hash = self._hash_state(game_state)

        # Check cache
        with self._cache_lock:
            entry = self._cache.get(state_hash)
            if entry is not None and (time.time() - entry.timestamp) < self._cache_ttl:
                logger.debug("Strategy cache hit for state %s", state_hash[:8])
                return entry.decision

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
                    reasoning="LLM request pending — using default.",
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
            self._call_llm_strategy, game_state, history or []
        )

        # Return cached/stale or default immediately (non-blocking)
        if entry is not None:
            return entry.decision
        return StrategyDecision(
            action="idle",
            target="",
            reasoning="No cached strategy available — waiting on LLM.",
            priority=1,
        )

    def should_transform(self, game_state: GameState) -> bool:
        """Quick rule-based check for whether to transform now.

        Does not call the LLM — this is a fast heuristic for the hot path.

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
            return True  # High tier — transform for efficiency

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

        Purely rule-based for speed — complements the state machine's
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

    # -- LLM calling -----------------------------------------------------------

    def _call_llm_strategy(
        self, game_state: GameState, history: list[dict[str, Any]]
    ) -> StrategyDecision:
        """Build prompt and call LLM (Anthropic first, OpenAI fallback)."""
        prompt = self._build_strategy_prompt(game_state, history)

        # Try Anthropic first
        try:
            return self._call_anthropic(prompt)
        except Exception as exc:
            logger.warning("Anthropic call failed (%s), trying OpenAI fallback", exc)

        # Fallback to OpenAI
        try:
            return self._call_openai(prompt)
        except Exception as exc:
            logger.error("OpenAI fallback also failed: %s", exc)
            return StrategyDecision(
                action="idle",
                target="",
                reasoning=f"Both LLM providers failed: {exc}",
                priority=1,
            )

    def _call_anthropic(self, prompt: str) -> StrategyDecision:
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

        response = self._anthropic_client.messages.create(
            model=self._model,
            max_tokens=512,
            system=self._system_prompt,
            messages=[{"role": "user", "content": prompt}],
        )

        content = response.content[0].text if response.content else ""
        return self._parse_llm_response(content)

    def _call_openai(self, prompt: str) -> StrategyDecision:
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

        response = self._openai_client.chat.completions.create(
            model=self._fallback_model,
            max_tokens=512,
            messages=[
                {"role": "system", "content": self._system_prompt},
                {"role": "user", "content": prompt},
            ],
        )

        content = response.choices[0].message.content or ""
        return self._parse_llm_response(content)

    # -- prompt building -------------------------------------------------------

    def _build_system_prompt(self) -> str:
        """Return the system prompt injected on every LLM call."""
        return (
            "You are an expert strategist for the BYOND game Dragon Universe. "
            "You help players make optimal decisions about training, combat, "
            "transformations, and character builds.\n\n"
            "GAME KNOWLEDGE:\n"
            "- Races: Saiyan (2x BP, 3x Zenkai, forms: SSJ/SSJ2/SSJ3/SSJG/SSJB/UI), "
            "Majin (2.55x BP, absorb, forms: Super/Perfected), "
            "Demi-God (2.5x BP, God Ki), Frost Lord (2.2x BP, 5.6M ascension, forms: 1st-3rd/Final/Golden), "
            "Bio-Android (2.1x BP, regeneration), Alien (2x BP, variants Jiren/Toppo/Dyspo), "
            "Shadow Dragon (2.3x), Human (1.5x, Mystic/Ultimate), Namekian (1.8x, regen), Half-Saiyan (1.9x).\n"
            "- Training: leech (5x, from 200-500% stronger player) > time_chamber (4x, 20min/21h) "
            "> shadow_spar (2.5x, needs partner) > meditation (1.5x, Force 12+) > train (1x).\n"
            "- Stats: Str, Dur, Force, Res, Speed, Off, Def. Mod = floor((stat-6)/3).\n"
            "- Ascension: 800k * BP mod.\n"
            "- Damage: (attacker_stat * tier_mult) - (defender_stat * 0.5 * tier_mult).\n\n"
            "Respond in this exact format:\n"
            "ACTION: <train|combat|explore|flee|recover|transform>\n"
            "TARGET: <specific target/location>\n"
            "PRIORITY: <1-10>\n"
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

        logger.debug(
            "Parsed LLM response: action=%s target=%s priority=%d reasoning=%s",
            action,
            target,
            priority,
            reasoning[:60],
        )
        return StrategyDecision(
            action=action,
            target=target,
            reasoning=reasoning,
            priority=priority,
        )

    # -- cache helpers ---------------------------------------------------------

    @staticmethod
    def _hash_state(gs: GameState) -> str:
        """Create a compact hash of the game state for cache keys."""
        # Simple but effective: combine key scalar fields
        key = (
            f"{gs.race}_{gs.tier}_{gs.bp}_{int(gs.health_pct * 100)}_"
            f"{int(gs.energy_pct * 100)}_{gs.current_state}_"
            f"{gs.current_transform}_{gs.location}_"
            f"{gs.combat_active}_{len(gs.nearby_entities)}"
        )
        return key

    def clear_cache(self) -> None:
        """Clear the decision cache."""
        with self._cache_lock:
            self._cache.clear()
        logger.info("LLM strategy cache cleared")

    def get_cache_stats(self) -> dict[str, int]:
        """Return cache statistics."""
        with self._cache_lock:
            return {
                "size": len(self._cache),
                "max_age_seconds": int(self._cache_ttl),
            }

    def __repr__(self) -> str:
        return f"LLMStrategist(model={self._model}, cache={self.get_cache_stats()['size']})"
