"""
Learning module for the Dragon Universe AI Agent.

Implements Q-learning for combat and training decisions, plus a
combat strategy learner that tracks win rates against different
enemy builds and recommends optimal strategies.

The QLearningAgent uses a sparse dictionary-based Q-table that grows
as new state-action pairs are encountered, making it memory-efficient
for large state spaces.

Example::

    from ai_agent.learning import QLearningAgent, CombatLearner

    # Q-learning for action selection
    agent = QLearningAgent(state_size=10, action_size=5)
    action = agent.get_action(state, epsilon=0.1)
    agent.update(state, action, reward=1.0, next_state=next_state)

    # Combat strategy learning
    learner = CombatLearner()
    learner.record_combat(my_build, enemy_build, won=True)
    should_fight = learner.should_fight(my_build, enemy_build)
"""

from __future__ import annotations

import json
import logging
import os
import pickle
import random
import time
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.logger import get_logger

logger = get_logger("ai_agent.learning")


# ---------------------------------------------------------------------------
# QLearningAgent
# ---------------------------------------------------------------------------


class QLearningAgent:
    """Q-learning agent for combat and training decisions.

    Uses a sparse dictionary-based Q-table where keys are state tuples
    and values are dictionaries mapping actions to Q-values. This avoids
    allocating a full state x action matrix for large or continuous spaces.

    Implements epsilon-greedy exploration with configurable decay.

    Args:
        state_size: Number of state features (for info only).
        action_size: Number of possible actions (for info only).
        learning_rate: Alpha — how aggressively to update Q-values.
        discount: Gamma — how much to value future rewards.
        epsilon_decay: How much to decay epsilon after each update.
        epsilon_min: Minimum epsilon value.

    Example::

        agent = QLearningAgent(state_size=8, action_size=6)
        state = (5, 1000, 1)  # (tier, bp, health_level)
        action = agent.get_action(state, epsilon=0.1)
        agent.update(state, action, reward=10.0, next_state=new_state)
    """

    def __init__(
        self,
        state_size: int,
        action_size: int,
        learning_rate: float = 0.1,
        discount: float = 0.95,
        epsilon_decay: float = 0.995,
        epsilon_min: float = 0.01,
    ) -> None:
        self.state_size = state_size
        self.action_size = action_size
        self.learning_rate = learning_rate
        self.discount = discount
        self.epsilon_decay = epsilon_decay
        self.epsilon_min = epsilon_min

        # Sparse Q-table: state_tuple -> {action: q_value}
        self.q_table: dict[tuple, dict[int, float]] = {}

        # Visit counts for exploration bonus
        self.visit_counts: dict[tuple, dict[int, int]] = {}

        # Statistics
        self._update_count: int = 0
        self._total_reward: float = 0.0
        self._episode_rewards: list[float] = []
        self._current_episode_reward: float = 0.0

        logger.info(
            "QLearningAgent created (state_size=%d, action_size=%d, lr=%.3f, gamma=%.3f)",
            state_size, action_size, learning_rate, discount,
        )

    # -- public API -----------------------------------------------------------

    def get_action(self, state: tuple, epsilon: float = 0.1) -> int:
        """Select an action using epsilon-greedy policy.

        With probability epsilon, selects a random action (exploration).
        Otherwise, selects the action with the highest Q-value (exploitation).

        Args:
            state: State tuple (must be hashable).
            epsilon: Exploration probability (0.0 = pure greedy).

        Returns:
            Selected action index.
        """
        state_key = self._make_state_key(state)

        # Exploration
        if random.random() < epsilon:
            action = random.randint(0, self.action_size - 1)
            logger.debug("Exploring: selected random action %d", action)
            return action

        # Exploitation — get best known action
        q_values = self.q_table.get(state_key, {})
        if not q_values:
            return random.randint(0, self.action_size - 1)

        max_q = max(q_values.values())
        best_actions = [a for a, q in q_values.items() if abs(q - max_q) < 1e-6]
        return random.choice(best_actions)

    def update(
        self,
        state: tuple,
        action: int,
        reward: float,
        next_state: tuple,
    ) -> None:
        """Update Q-value using the Bellman equation.

        Q(s,a) += alpha * (r + gamma * max Q(s') - Q(s,a))

        Args:
            state: Previous state tuple.
            action: Action that was taken.
            reward: Reward received.
            next_state: State transitioned to.
        """
        state_key = self._make_state_key(state)
        next_state_key = self._make_state_key(next_state)

        # Ensure Q-table entries exist
        if state_key not in self.q_table:
            self.q_table[state_key] = {}
        if next_state_key not in self.q_table:
            self.q_table[next_state_key] = {}

        # Current Q-value
        current_q = self.q_table[state_key].get(action, 0.0)

        # Max Q for next state
        next_q_values = self.q_table[next_state_key]
        max_next_q = max(next_q_values.values()) if next_q_values else 0.0

        # Q-learning update
        new_q = current_q + self.learning_rate * (reward + self.discount * max_next_q - current_q)
        self.q_table[state_key][action] = new_q

        # Update visit count
        if state_key not in self.visit_counts:
            self.visit_counts[state_key] = {}
        self.visit_counts[state_key][action] = self.visit_counts[state_key].get(action, 0) + 1

        # Track statistics
        self._update_count += 1
        self._total_reward += reward
        self._current_episode_reward += reward

        logger.debug(
            "Q-update: s=%s a=%d r=%.2f | Q: %.3f -> %.3f",
            state_key, action, reward, current_q, new_q,
        )

    def end_episode(self) -> None:
        """Mark the end of an episode and record the reward."""
        if self._current_episode_reward != 0:
            self._episode_rewards.append(self._current_episode_reward)
            if len(self._episode_rewards) > 1000:
                self._episode_rewards = self._episode_rewards[-500:]
        self._current_episode_reward = 0.0

    def get_q_value(self, state: tuple, action: int) -> float:
        """Get the Q-value for a specific state-action pair.

        Args:
            state: State tuple.
            action: Action index.

        Returns:
            Q-value, or 0.0 if not yet explored.
        """
        state_key = self._make_state_key(state)
        return self.q_table.get(state_key, {}).get(action, 0.0)

    def get_best_action(self, state: tuple) -> int:
        """Get the best action for a state (pure exploitation, no epsilon).

        Args:
            state: State tuple.

        Returns:
            Best action index, or random if state unseen.
        """
        state_key = self._make_state_key(state)
        q_values = self.q_table.get(state_key, {})
        if not q_values:
            return random.randint(0, self.action_size - 1)
        return max(q_values, key=q_values.get)

    def get_q_table_stats(self) -> dict[str, Any]:
        """Get statistics about the Q-table.

        Returns:
            Dict with exploration metrics and Q-value statistics.
        """
        total_states = len(self.q_table)
        total_entries = sum(len(actions) for actions in self.q_table.values())

        all_values: list[float] = []
        for actions in self.q_table.values():
            all_values.extend(actions.values())

        if not all_values:
            return {
                "states_explored": 0,
                "total_entries": 0,
                "updates": self._update_count,
                "avg_q_value": 0.0,
                "max_q_value": 0.0,
                "min_q_value": 0.0,
                "total_reward": self._total_reward,
                "avg_episode_reward": 0.0,
            }

        recent_rewards = self._episode_rewards[-100:] if self._episode_rewards else []

        return {
            "states_explored": total_states,
            "total_entries": total_entries,
            "updates": self._update_count,
            "avg_q_value": round(sum(all_values) / len(all_values), 4),
            "max_q_value": round(max(all_values), 4),
            "min_q_value": round(min(all_values), 4),
            "total_reward": round(self._total_reward, 2),
            "avg_episode_reward": round(sum(recent_rewards) / len(recent_rewards), 2) if recent_rewards else 0.0,
        }

    # -- persistence ----------------------------------------------------------

    def save(self, path: str) -> None:
        """Save the Q-table to a file.

        Args:
            path: Destination file path (.pkl or .json).
        """
        data = {
            "q_table": {str(k): v for k, v in self.q_table.items()},
            "visit_counts": {str(k): v for k, v in self.visit_counts.items()},
            "state_size": self.state_size,
            "action_size": self.action_size,
            "learning_rate": self.learning_rate,
            "discount": self.discount,
            "update_count": self._update_count,
            "total_reward": self._total_reward,
            "episode_rewards": self._episode_rewards,
        }

        Path(path).parent.mkdir(parents=True, exist_ok=True)

        if path.endswith(".json"):
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
        else:
            with open(path, "wb") as fh:
                pickle.dump(data, fh)

        logger.info("Q-table saved to %s (%d states)", path, len(self.q_table))

    def load(self, path: str) -> bool:
        """Load a Q-table from a file.

        Args:
            path: File path to load from.

        Returns:
            True if loaded successfully.
        """
        if not os.path.exists(path):
            logger.warning("Q-table file not found: %s", path)
            return False

        try:
            if path.endswith(".json"):
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                # Convert string keys back to tuples
                self.q_table = {
                    self._parse_state_key(k): {int(a): float(q) for a, q in v.items()}
                    for k, v in data.get("q_table", {}).items()
                }
                self.visit_counts = {
                    self._parse_state_key(k): {int(a): int(c) for a, c in v.items()}
                    for k, v in data.get("visit_counts", {}).items()
                }
            else:
                with open(path, "rb") as fh:
                    data = pickle.load(fh)
                self.q_table = data.get("q_table", {})
                self.visit_counts = data.get("visit_counts", {})

            self._update_count = data.get("update_count", 0)
            self._total_reward = data.get("total_reward", 0.0)
            self._episode_rewards = data.get("episode_rewards", [])

            logger.info("Q-table loaded from %s (%d states)", path, len(self.q_table))
            return True

        except Exception as exc:
            logger.error("Failed to load Q-table from %s: %s", path, exc)
            return False

    # -- internal helpers -----------------------------------------------------

    @staticmethod
    def _make_state_key(state: tuple) -> tuple:
        """Convert a state to a hashable tuple key.

        Handles common state formats: tuples, lists, dicts, scalars.
        """
        if isinstance(state, (tuple, str)):
            return state if isinstance(state, tuple) else (state,)
        if isinstance(state, list):
            return tuple(state)
        if isinstance(state, dict):
            # Sort by key for consistent ordering
            return tuple(sorted(state.items()))
        return (state,)

    @staticmethod
    def _parse_state_key(key_str: str) -> tuple:
        """Parse a state key from its string representation."""
        try:
            return eval(key_str)  # Safe for our own serialized keys
        except Exception:
            return (key_str,)

    def __repr__(self) -> str:
        return (
            f"QLearningAgent(states={len(self.q_table)}, "
            f"updates={self._update_count}, "
            f"avg_reward={self.get_q_table_stats().get('avg_episode_reward', 0)})"
        )


# ---------------------------------------------------------------------------
# CombatLearner
# ---------------------------------------------------------------------------


class CombatLearner:
    """Learn optimal combat strategies through experience.

    Tracks win rates against different enemy builds and uses this
    data to recommend whether to fight or flee, and which build
    works best against specific enemies.

    The combat key is a tuple of (my_race, my_tier, enemy_race, enemy_tier)
    which allows for race/tier-specific strategy learning.

    Example::

        learner = CombatLearner()
        learner.record_combat(my_build, enemy_build, won=True)
        should_fight = learner.should_fight(my_build, enemy_build)
        best_build = learner.get_best_build_against("Saiyan", 25)
    """

    def __init__(self) -> None:
        # (my_race, my_tier, enemy_race, enemy_tier) -> {"wins": int, "losses": int, "total": int}
        self.win_rates: dict[tuple[str, int, str, int], dict[str, int]] = {}

        # Strategy effectiveness: combat_key -> {strategy_name: win_rate}
        self._strategy_effectiveness: dict[tuple[str, int, str, int], dict[str, list[bool]]] = {}

        # Race-specific counters
        self._race_counters: dict[str, str] = {}

        # Build recommendations: combat_key -> recommended_build
        self._build_recommendations: dict[tuple[str, int, str, int], dict[str, Any]] = {}

        # Statistics
        self._total_combats: int = 0
        self._total_wins: int = 0
        self._total_losses: int = 0

    # -- public API -----------------------------------------------------------

    def record_combat(
        self,
        my_build: dict[str, Any],
        enemy: dict[str, Any],
        won: bool,
        strategy: str = "default",
    ) -> None:
        """Record the outcome of a combat encounter.

        Args:
            my_build: Dict with keys: race, tier, bp, transformation.
            enemy: Dict with keys: race, tier, bp, name.
            won: True if we won, False if we lost.
            strategy: Name of the strategy used.
        """
        key = self._make_combat_key(my_build, enemy)

        if key not in self.win_rates:
            self.win_rates[key] = {"wins": 0, "losses": 0, "total": 0}

        self.win_rates[key]["total"] += 1
        if won:
            self.win_rates[key]["wins"] += 1
            self._total_wins += 1
        else:
            self.win_rates[key]["losses"] += 1
            self._total_losses += 1

        self._total_combats += 1

        # Track strategy effectiveness
        if key not in self._strategy_effectiveness:
            self._strategy_effectiveness[key] = {}
        if strategy not in self._strategy_effectiveness[key]:
            self._strategy_effectiveness[key][strategy] = []
        self._strategy_effectiveness[key][strategy].append(won)

        logger.debug(
            "Combat recorded: %s vs %s — %s (strategy=%s)",
            key[0], key[2], "WON" if won else "LOST", strategy,
        )

    def get_best_build_against(self, enemy_race: str, enemy_tier: int) -> dict[str, Any]:
        """Get the best build configuration against a specific enemy type.

        Analyses historical win rates to recommend the optimal race,
        tier range, and strategy against the given enemy.

        Args:
            enemy_race: Enemy race name.
            enemy_tier: Enemy tier level.

        Returns:
            Dict with recommended build parameters.
        """
        # Find all matching combat records
        matching: list[tuple[tuple, dict[str, int]]] = [
            (key, stats) for key, stats in self.win_rates.items()
            if key[2] == enemy_race and abs(key[3] - enemy_tier) <= 5
        ]

        if not matching:
            return {"race": "Any", "strategy": "balanced", "confidence": 0.0}

        # Sort by win rate
        matching.sort(
            key=lambda x: x[1]["wins"] / max(1, x[1]["total"]),
            reverse=True,
        )

        best_key, best_stats = matching[0]
        win_rate = best_stats["wins"] / max(1, best_stats["total"])

        # Get best strategy for this matchup
        strategies = self._strategy_effectiveness.get(best_key, {})
        best_strategy = "default"
        best_strat_rate = 0.0
        for strat, results in strategies.items():
            if results:
                rate = sum(results) / len(results)
                if rate > best_strat_rate:
                    best_strat_rate = rate
                    best_strategy = strat

        return {
            "race": best_key[0],
            "tier_range": (best_key[1] - 2, best_key[1] + 2),
            "enemy_race": enemy_race,
            "enemy_tier": enemy_tier,
            "win_rate": round(win_rate, 3),
            "confidence": min(1.0, best_stats["total"] / 10.0),
            "sample_size": best_stats["total"],
            "strategy": best_strategy,
            "strategy_win_rate": round(best_strat_rate, 3),
        }

    def should_fight(
        self,
        my_build: dict[str, Any],
        enemy: dict[str, Any],
        threshold: float = 0.4,
    ) -> bool:
        """Predict win probability and decide to fight or flee.

        Args:
            my_build: Dict with race, tier, bp.
            enemy: Dict with race, tier, bp.
            threshold: Minimum win probability to choose fight (0-1).

        Returns:
            True if we should fight, False to flee.
        """
        win_prob = self._predict_win_probability(my_build, enemy)

        logger.debug(
            "Fight decision: win_prob=%.2f, threshold=%.2f -> %s",
            win_prob, threshold, "FIGHT" if win_prob >= threshold else "FLEE",
        )

        return win_prob >= threshold

    def get_win_rate_against(
        self,
        my_race: str,
        my_tier: int,
        enemy_race: str,
        enemy_tier: int,
    ) -> float:
        """Get the historical win rate for a specific matchup.

        Args:
            my_race: Our race.
            my_tier: Our tier.
            enemy_race: Enemy race.
            enemy_tier: Enemy tier.

        Returns:
            Win rate as a float (0.0-1.0), or 0.5 if no data.
        """
        key = (my_race, my_tier, enemy_race, enemy_tier)
        stats = self.win_rates.get(key)
        if not stats or stats["total"] == 0:
            return 0.5
        return stats["wins"] / stats["total"]

    def get_stats(self) -> dict[str, Any]:
        """Get combat learning statistics."""
        total_matchups = len(self.win_rates)
        avg_win_rate = (
            self._total_wins / max(1, self._total_combats)
        )

        # Best and worst matchups
        if self.win_rates:
            sorted_matchups = sorted(
                self.win_rates.items(),
                key=lambda x: x[1]["wins"] / max(1, x[1]["total"]),
                reverse=True,
            )
            best = sorted_matchups[0]
            worst = sorted_matchups[-1]
        else:
            best = worst = None

        return {
            "total_combats": self._total_combats,
            "total_wins": self._total_wins,
            "total_losses": self._total_losses,
            "win_rate": round(avg_win_rate, 3),
            "unique_matchups": total_matchups,
            "best_matchup": {
                "key": best[0] if best else None,
                "rate": round(best[1]["wins"] / max(1, best[1]["total"]), 3) if best else 0,
            },
            "worst_matchup": {
                "key": worst[0] if worst else None,
                "rate": round(worst[1]["wins"] / max(1, worst[1]["total"]), 3) if worst else 0,
            },
        }

    def save(self, path: str) -> None:
        """Save combat learning data to a file."""
        data = {
            "win_rates": {str(k): v for k, v in self.win_rates.items()},
            "strategy_effectiveness": {
                str(k): {s: r for s, r in v.items()}
                for k, v in self._strategy_effectiveness.items()
            },
            "total_combats": self._total_combats,
            "total_wins": self._total_wins,
            "total_losses": self._total_losses,
        }
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        logger.info("Combat learner data saved to %s", path)

    def load(self, path: str) -> bool:
        """Load combat learning data from a file."""
        if not os.path.exists(path):
            return False
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)

            self.win_rates = {
                eval(k): v for k, v in data.get("win_rates", {}).items()
            }
            self._strategy_effectiveness = {
                eval(k): v for k, v in data.get("strategy_effectiveness", {}).items()
            }
            self._total_combats = data.get("total_combats", 0)
            self._total_wins = data.get("total_wins", 0)
            self._total_losses = data.get("total_losses", 0)

            logger.info("Combat learner data loaded from %s", path)
            return True
        except Exception as exc:
            logger.error("Failed to load combat learner data: %s", exc)
            return False

    # -- internal helpers -----------------------------------------------------

    @staticmethod
    def _make_combat_key(
        my_build: dict[str, Any],
        enemy: dict[str, Any],
    ) -> tuple[str, int, str, int]:
        """Create a combat lookup key from build info."""
        return (
            str(my_build.get("race", "Unknown")),
            int(my_build.get("tier", 1)),
            str(enemy.get("race", "Unknown")),
            int(enemy.get("tier", 1)),
        )

    def _predict_win_probability(
        self,
        my_build: dict[str, Any],
        enemy: dict[str, Any],
    ) -> float:
        """Predict win probability based on historical data and heuristics."""
        key = self._make_combat_key(my_build, enemy)

        # Check exact matchup history
        stats = self.win_rates.get(key)
        if stats and stats["total"] >= 3:
            return stats["wins"] / stats["total"]

        # Check similar tier matchups
        my_race, my_tier, enemy_race, enemy_tier = key
        similar = [
            stats for k, stats in self.win_rates.items()
            if k[0] == my_race and k[2] == enemy_race
            and abs(k[1] - my_tier) <= 3 and abs(k[3] - enemy_tier) <= 3
        ]
        if similar:
            total_wins = sum(s["wins"] for s in similar)
            total = sum(s["total"] for s in similar)
            if total >= 3:
                return total_wins / total

        # Heuristic: compare BP
        my_bp = my_build.get("bp", 0)
        enemy_bp = enemy.get("bp", 0)
        if my_bp > 0 and enemy_bp > 0:
            bp_ratio = my_bp / enemy_bp
            # Sigmoid-like mapping
            import math
            return 1.0 / (1.0 + math.exp(-2.0 * (bp_ratio - 1.0)))

        return 0.5  # Unknown

    def __repr__(self) -> str:
        return (
            f"CombatLearner(combats={self._total_combats}, "
            f"wins={self._total_wins}, "
            f"matchups={len(self.win_rates)})"
        )
