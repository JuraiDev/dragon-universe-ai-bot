"""
Smart Decision Router for the Dragon Universe AI Automation System.

Routes decisions between the rule-based finite state machine (FSM) and the
LLM strategist based on confidence thresholds, scenario complexity, and
timing requirements. Implements a three-tier decision system:

- **Tier 1 (Reflex, < 50ms)**: State machine handles combat, fleeing, healing.
- **Tier 2 (Tactical, < 500ms)**: Cached LLM for training methods, target selection.
- **Tier 3 (Strategic, < 5s)**: Live LLM for build planning, major decisions.

When both systems contribute, decisions are merged with weighted confidence.

Example::

    router = DecisionRouter(llm_agent=llm_strategist, state_machine=fsm)
    decision = router.route(game_state, context={"in_combat": True})
    action = decision.to_action()
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

from brain.game_state import Action, CombatDecision, Entity, GameState

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# DecisionTier enum
# ---------------------------------------------------------------------------


class DecisionTier(Enum):
    """Decision latency tier — determines which engine handles the decision."""

    REFLEX = "reflex"        # < 50ms  — state machine only
    TACTICAL = "tactical"    # < 500ms — cached LLM + FSM merge
    STRATEGIC = "strategic"  # < 5s    — live LLM


# ---------------------------------------------------------------------------
# Decision dataclass
# ---------------------------------------------------------------------------


@dataclass
class Decision:
    """A unified decision produced by the router.

    May contain contributions from both the FSM and LLM engines,
    along with routing metadata.

    Attributes:
        action: Primary action to execute.
        target: Target of the action (entity, location, etc.).
        reasoning: Human-readable explanation.
        priority: Urgency 1-10 (higher = act now).
        tier: Which latency tier produced this decision.
        source: Which engine(s) contributed: "fsm", "llm", or "merged".
        fsm_action: The raw FSM action (if applicable).
        llm_action: The raw LLM action (if applicable).
        confidence: Overall confidence in this decision (0.0-1.0).
        timestamp: When the decision was made.
    """

    action: str = "idle"
    target: str = ""
    reasoning: str = ""
    priority: int = 1
    tier: DecisionTier = DecisionTier.REFLEX
    source: str = "fsm"
    fsm_action: Optional[Action] = None
    llm_action: Optional[Action] = None
    confidence: float = 0.5
    timestamp: float = field(default_factory=time.time)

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
                "tier": self.tier.value,
                "source": self.source,
                "confidence": self.confidence,
            },
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a dictionary for logging/telemetry."""
        return {
            "action": self.action,
            "target": self.target,
            "reasoning": self.reasoning,
            "priority": self.priority,
            "tier": self.tier.value,
            "source": self.source,
            "confidence": round(self.confidence, 3),
            "timestamp": self.timestamp,
        }


# ---------------------------------------------------------------------------
# Tier threshold configuration
# ---------------------------------------------------------------------------


@dataclass
class TierConfig:
    """Timing thresholds for each decision tier (in seconds)."""

    reflex_ms: float = 50.0
    tactical_ms: float = 500.0
    strategic_ms: float = 5000.0

    @property
    def reflex_s(self) -> float:
        return self.reflex_ms / 1000.0

    @property
    def tactical_s(self) -> float:
        return self.tactical_ms / 1000.0

    @property
    def strategic_s(self) -> float:
        return self.strategic_ms / 1000.0


# ---------------------------------------------------------------------------
# DecisionRouter
# ---------------------------------------------------------------------------


class DecisionRouter:
    """Routes decisions between rule-based FSM and LLM based on confidence/scenario.

    The router analyses the current game state and context to determine:

    1. Which decision tier is appropriate (reflex/tactical/strategic).
    2. Whether the FSM alone can handle it, or if LLM input is needed.
    3. How to merge inputs when both systems contribute.

    Args:
        llm_agent: The LLM strategist instance (optional — if None, all
            decisions fall back to FSM).
        state_machine: The finite state machine instance (optional).
        tier_config: Override default tier timing thresholds.
        fsm_weight: Weight given to FSM decisions in merges (0.0-1.0).
        llm_weight: Weight given to LLM decisions in merges (0.0-1.0).

    Example::

        router = DecisionRouter(llm_agent=strategist, state_machine=fsm)
        decision = router.route(game_state, context={"scenario": "ambush"})
        if decision.priority >= 8:
            execute_immediately(decision)
    """

    # Scenarios that always trigger LLM involvement
    LLM_ALWAYS_SCENARIOS: Tuple[str, ...] = (
        "build_planning",
        "race_selection",
        "first_login",
        "major_transformation",
        "pvp_strategy",
        "guild_decision",
    )

    # Scenarios that never need LLM (pure reflex)
    FSM_ONLY_SCENARIOS: Tuple[str, ...] = (
        "combat_melee",
        "low_health",
        "fleeing",
        "menu_navigation",
        "respawn",
    )

    def __init__(
        self,
        llm_agent: Any | None = None,
        state_machine: Any | None = None,
        tier_config: TierConfig | None = None,
        fsm_weight: float = 0.7,
        llm_weight: float = 0.3,
    ) -> None:
        self.llm_agent = llm_agent
        self.state_machine = state_machine
        self.tier_config = tier_config or TierConfig()
        self.fsm_weight = max(0.0, min(1.0, fsm_weight))
        self.llm_weight = max(0.0, min(1.0, llm_weight))

        # Decision timing statistics
        self._decision_times_ms: Dict[DecisionTier, List[float]] = {
            DecisionTier.REFLEX: [],
            DecisionTier.TACTICAL: [],
            DecisionTier.STRATEGIC: [],
        }
        self._total_decisions: int = 0
        self._fsm_only_count: int = 0
        self._llm_only_count: int = 0
        self._merged_count: int = 0

        # Cached tactical decisions (state_hash -> Decision)
        self._tactical_cache: Dict[str, Tuple[Decision, float]] = {}
        self._tactical_cache_ttl: float = 10.0  # seconds

        logger.info(
            "DecisionRouter initialised (fsm_weight=%.2f, llm_weight=%.2f)",
            self.fsm_weight,
            self.llm_weight,
        )

    # -- public API -----------------------------------------------------------

    def route(self, game_state: GameState, context: Dict[str, Any] | None = None) -> Decision:
        """Decide which decision engine to use and route accordingly.

        This is the main entry point. It evaluates the game state and context
        to determine the appropriate decision tier and engine(s), then returns
        a unified :class:`Decision`.

        Args:
            game_state: Current snapshot of the game world.
            context: Optional routing context dict. Relevant keys:
                - ``scenario``: Named scenario (e.g. "ambush", "build_planning").
                - ``force_tier``: Override tier ("reflex", "tactical", "strategic").
                - ``time_budget_ms``: Available time for decision-making.
                - ``llm_available``: Whether LLM is currently reachable.

        Returns:
            A :class:`Decision` with unified action, priority, and metadata.
        """
        ctx = context or {}
        start_time = time.perf_counter()

        # Determine tier
        tier = self._determine_tier(game_state, ctx)
        if "force_tier" in ctx:
            tier = DecisionTier(ctx["force_tier"])

        # Get FSM action (always available, fast)
        fsm_action = self._get_fsm_action(game_state)

        # Route based on tier and scenario
        if tier == DecisionTier.REFLEX:
            decision = self._route_reflex(game_state, fsm_action, ctx)
        elif tier == DecisionTier.TACTICAL:
            decision = self._route_tactical(game_state, fsm_action, ctx)
        else:
            decision = self._route_strategic(game_state, fsm_action, ctx)

        # Record timing
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        self._decision_times_ms[tier].append(elapsed_ms)
        # Keep only last 100 timing samples
        if len(self._decision_times_ms[tier]) > 100:
            self._decision_times_ms[tier].pop(0)

        self._total_decisions += 1
        decision.timestamp = time.time()

        logger.debug(
            "Decision routed: tier=%s source=%s action=%s priority=%d (%.1fms)",
            decision.tier.value,
            decision.source,
            decision.action,
            decision.priority,
            elapsed_ms,
        )

        return decision

    def get_stats(self) -> Dict[str, Any]:
        """Return routing statistics for telemetry/dashboard.

        Returns:
            Dictionary with decision counts, timing averages, and cache stats.
        """
        stats: Dict[str, Any] = {
            "total_decisions": self._total_decisions,
            "fsm_only": self._fsm_only_count,
            "llm_only": self._llm_only_count,
            "merged": self._merged_count,
        }

        for tier, times in self._decision_times_ms.items():
            if times:
                stats[f"{tier.value}_avg_ms"] = round(sum(times) / len(times), 2)
                stats[f"{tier.value}_max_ms"] = round(max(times), 2)
            else:
                stats[f"{tier.value}_avg_ms"] = 0.0
                stats[f"{tier.value}_max_ms"] = 0.0

        stats["tactical_cache_size"] = len(self._tactical_cache)
        return stats

    def clear_cache(self) -> None:
        """Clear the tactical decision cache."""
        self._tactical_cache.clear()
        logger.info("DecisionRouter tactical cache cleared")

    # -- internal routing logic -----------------------------------------------

    def _determine_tier(
        self, game_state: GameState, context: Dict[str, Any]
    ) -> DecisionTier:
        """Determine which decision tier is appropriate.

        Uses a combination of game-state urgency indicators and explicit
        context overrides.
        """
        # Check explicit time budget
        time_budget_ms = context.get("time_budget_ms", None)
        if time_budget_ms is not None:
            if time_budget_ms < self.tier_config.reflex_ms:
                return DecisionTier.REFLEX
            elif time_budget_ms < self.tier_config.tactical_ms:
                return DecisionTier.TACTICAL

        # Critical situations = reflex
        if self._is_critical(game_state):
            return DecisionTier.REFLEX

        # Combat = reflex (FSM handles it)
        if game_state.combat_active:
            return DecisionTier.REFLEX

        # Fleeing = reflex
        if game_state.current_state == "FLEEING":
            return DecisionTier.REFLEX

        # Low health = reflex
        if game_state.health_pct < 0.3:
            return DecisionTier.REFLEX

        # Menu open = reflex (simple dismiss)
        if game_state.in_menu:
            return DecisionTier.REFLEX

        # Strategic scenarios (build planning, etc.) = strategic tier
        scenario = context.get("scenario", "")
        if scenario in self.LLM_ALWAYS_SCENARIOS:
            return DecisionTier.STRATEGIC

        # Training decisions = tactical (cached LLM can help optimize)
        if game_state.current_state == "TRAINING":
            return DecisionTier.TACTICAL

        # Exploring with no clear target = tactical
        if game_state.current_state == "EXPLORING":
            return DecisionTier.TACTICAL

        # Default: tactical for idle states
        return DecisionTier.TACTICAL

    def _route_reflex(
        self,
        game_state: GameState,
        fsm_action: Action,
        context: Dict[str, Any],
    ) -> Decision:
        """Tier 1 routing: pure FSM, < 50ms."""
        self._fsm_only_count += 1
        return Decision(
            action=fsm_action.type_,
            target=fsm_action.params.get("target", ""),
            reasoning=f"FSM reflex: state={game_state.current_state}",
            priority=fsm_action.params.get("priority", 5),
            tier=DecisionTier.REFLEX,
            source="fsm",
            fsm_action=fsm_action,
            confidence=0.9,
        )

    def _route_tactical(
        self,
        game_state: GameState,
        fsm_action: Action,
        context: Dict[str, Any],
    ) -> Decision:
        """Tier 2 routing: FSM + cached LLM merge, < 500ms."""
        llm_available = context.get("llm_available", self.llm_agent is not None)

        if not llm_available:
            self._fsm_only_count += 1
            return Decision(
                action=fsm_action.type_,
                target=fsm_action.params.get("target", ""),
                reasoning="FSM only (LLM unavailable)",
                priority=fsm_action.params.get("priority", 5),
                tier=DecisionTier.TACTICAL,
                source="fsm",
                fsm_action=fsm_action,
                confidence=0.7,
            )

        # Check tactical cache
        state_hash = self._hash_state(game_state)
        cached = self._tactical_cache.get(state_hash)
        if cached is not None:
            decision, cache_time = cached
            if (time.time() - cache_time) < self._tactical_cache_ttl:
                logger.debug("Tactical cache hit for state %s", state_hash[:8])
                # Re-merge with fresh FSM action
                return self._combine_decisions(fsm_action, decision, confidence=0.75)

        # Get LLM decision (may use cached/cheap path)
        llm_decision = self._get_llm_decision(game_state, context)

        if llm_decision is None:
            self._fsm_only_count += 1
            return Decision(
                action=fsm_action.type_,
                target=fsm_action.params.get("target", ""),
                reasoning="FSM only (LLM returned None)",
                priority=fsm_action.params.get("priority", 5),
                tier=DecisionTier.TACTICAL,
                source="fsm",
                fsm_action=fsm_action,
                confidence=0.6,
            )

        # Merge and cache
        merged = self._combine_decisions(fsm_action, llm_decision, confidence=0.7)
        self._tactical_cache[state_hash] = (merged, time.time())

        # Prune old cache entries
        self._prune_tactical_cache()

        self._merged_count += 1
        return merged

    def _route_strategic(
        self,
        game_state: GameState,
        fsm_action: Action,
        context: Dict[str, Any],
    ) -> Decision:
        """Tier 3 routing: live LLM with FSM fallback, < 5s."""
        llm_available = context.get("llm_available", self.llm_agent is not None)
        scenario = context.get("scenario", "")

        if not llm_available:
            self._fsm_only_count += 1
            return Decision(
                action=fsm_action.type_,
                target=fsm_action.params.get("target", ""),
                reasoning=f"FSM fallback (LLM unavailable) for scenario={scenario}",
                priority=fsm_action.params.get("priority", 5),
                tier=DecisionTier.STRATEGIC,
                source="fsm",
                fsm_action=fsm_action,
                confidence=0.5,
            )

        # Live LLM call
        llm_decision = self._get_llm_decision(game_state, context, force_live=True)

        if llm_decision is None:
            self._fsm_only_count += 1
            return Decision(
                action=fsm_action.type_,
                target=fsm_action.params.get("target", ""),
                reasoning="FSM fallback (LLM call failed)",
                priority=fsm_action.params.get("priority", 5),
                tier=DecisionTier.STRATEGIC,
                source="fsm",
                fsm_action=fsm_action,
                confidence=0.4,
            )

        self._llm_only_count += 1
        # For strategic decisions, LLM takes precedence but we include FSM context
        return Decision(
            action=llm_decision.action,
            target=llm_decision.target,
            reasoning=llm_decision.reasoning,
            priority=llm_decision.priority,
            tier=DecisionTier.STRATEGIC,
            source="llm",
            fsm_action=fsm_action,
            llm_action=llm_decision.to_action(),
            confidence=llm_decision.confidence if hasattr(llm_decision, "confidence") else 0.7,
        )

    # -- decision source helpers ----------------------------------------------

    def _get_fsm_action(self, game_state: GameState) -> Action:
        """Get the current action from the FSM/state machine."""
        if self.state_machine is not None:
            try:
                return self.state_machine.get_priority_action()
            except Exception as exc:
                logger.debug("FSM action error: %s", exc)

        # Default safe action
        return Action(
            type_="idle",
            params={"reason": "no_state_machine", "priority": 1},
        )

    def _get_llm_decision(
        self,
        game_state: GameState,
        context: Dict[str, Any],
        force_live: bool = False,
    ) -> Decision | None:
        """Get a decision from the LLM agent.

        Args:
            game_state: Current game state.
            context: Routing context.
            force_live: If True, bypass cache and call LLM directly.

        Returns:
            A Decision from the LLM, or None if unavailable/error.
        """
        if self.llm_agent is None:
            return None

        try:
            # The LLM agent returns a StrategyDecision-like object
            result = self.llm_agent.get_strategy(
                game_state,
                history=context.get("history", []),
            )

            if result is None:
                return None

            # Convert StrategyDecision (or similar) to our Decision format
            return Decision(
                action=getattr(result, "action", "idle"),
                target=getattr(result, "target", ""),
                reasoning=getattr(result, "reasoning", ""),
                priority=getattr(result, "priority", 5),
                tier=DecisionTier.TACTICAL,
                source="llm",
                confidence=0.7,
            )
        except Exception as exc:
            logger.warning("LLM decision error: %s", exc)
            return None

    # -- merge logic ----------------------------------------------------------

    def _combine_decisions(
        self,
        fsm_action: Action,
        llm_decision: Decision,
        confidence: float,
    ) -> Decision:
        """Weighted merge when both systems contribute.

        Uses action-type-specific rules to decide how to blend FSM and LLM
        recommendations. The FSM typically wins on combat/reflex actions,
        while the LLM influences target selection and long-term planning.

        Args:
            fsm_action: The FSM's recommended action.
            llm_decision: The LLM's recommended decision.
            confidence: Base confidence level.

        Returns:
            A merged Decision.
        """
        fsm_type = fsm_action.type_
        llm_type = llm_decision.action

        # If actions agree, boost confidence
        if fsm_type == llm_type:
            return Decision(
                action=fsm_type,
                target=llm_decision.target or fsm_action.params.get("target", ""),
                reasoning=f"Agreed: {llm_decision.reasoning} (FSM: {fsm_type})",
                priority=max(
                    fsm_action.params.get("priority", 5),
                    llm_decision.priority,
                ),
                tier=llm_decision.tier,
                source="merged",
                fsm_action=fsm_action,
                llm_action=llm_decision.to_action(),
                confidence=min(1.0, confidence + 0.15),
            )

        # Action conflict: use priority-weighted merge
        fsm_priority = fsm_action.params.get("priority", 5)
        llm_priority = llm_decision.priority

        # FSM wins on reflex actions (combat, flee)
        if fsm_type in ("combat", "flee", "transform"):
            fsm_priority += 2

        # LLM wins on strategic actions
        if llm_type in ("train", "explore", "interact"):
            llm_priority += 1

        if fsm_priority >= llm_priority:
            return Decision(
                action=fsm_type,
                target=fsm_action.params.get("target", ""),
                reasoning=f"FSM wins ({fsm_priority} vs {llm_priority}): {fsm_action.params.get('reason', '')}",
                priority=fsm_priority,
                tier=llm_decision.tier,
                source="merged",
                fsm_action=fsm_action,
                llm_action=llm_decision.to_action(),
                confidence=confidence,
            )
        else:
            return Decision(
                action=llm_type,
                target=llm_decision.target,
                reasoning=f"LLM wins ({llm_priority} vs {fsm_priority}): {llm_decision.reasoning}",
                priority=llm_priority,
                tier=llm_decision.tier,
                source="merged",
                fsm_action=fsm_action,
                llm_action=llm_decision.to_action(),
                confidence=confidence,
            )

    # -- scenario evaluation --------------------------------------------------

    def _is_critical(self, game_state: GameState) -> bool:
        """Return True if the game state requires immediate reflex action."""
        if not game_state.is_alive:
            return True
        if game_state.health_pct < 0.15:
            return True
        if game_state.combat_active and game_state.health_pct < 0.25:
            return True
        return False

    def _should_use_llm(
        self, game_state: GameState, context: Dict[str, Any]
    ) -> bool:
        """Determine if the LLM should be consulted for this scenario.

        LLM is used for: strategy changes, build planning, unfamiliar situations.
        Rule-based for: combat reflexes, healing, fleeing, basic training.
        """
        scenario = context.get("scenario", "")

        # Always use LLM for certain scenarios
        if scenario in self.LLM_ALWAYS_SCENARIOS:
            return True

        # Never use LLM for pure reflex scenarios
        if scenario in self.FSM_ONLY_SCENARIOS:
            return False

        # Use LLM if no state machine is available
        if self.state_machine is None:
            return True

        # Use LLM for non-combat states when we have time
        if not game_state.combat_active and game_state.health_pct > 0.5:
            return True

        return False

    # -- cache management -----------------------------------------------------

    def _hash_state(self, game_state: GameState) -> str:
        """Create a compact hash of the game state for cache keys."""
        return (
            f"{game_state.race}_{game_state.tier}_{game_state.bp}_"
            f"{int(game_state.health_pct * 100)}_{game_state.current_state}_"
            f"{game_state.location}_{game_state.combat_active}"
        )

    def _prune_tactical_cache(self) -> None:
        """Remove expired entries from the tactical cache."""
        now = time.time()
        expired = [
            k for k, (_, t) in self._tactical_cache.items()
            if (now - t) > self._tactical_cache_ttl
        ]
        for k in expired:
            del self._tactical_cache[k]

    def __repr__(self) -> str:
        return (
            f"DecisionRouter(total={self._total_decisions}, "
            f"fsm={self._fsm_only_count}, llm={self._llm_only_count}, "
            f"merged={self._merged_count})"
        )
