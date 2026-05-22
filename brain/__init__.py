"""
Brain module — decision making for the Dragon Universe AI Automation System.

Exports:
    GameState         — unified game state snapshot (dataclass)
    Entity            — detected entity (player/npc/enemy)
    CombatDecision    — structured combat evaluation result
    Action            — concrete action for the input controller
    GameStateMachine  — finite state machine for fast reflex decisions
    LLMStrategist     — LLM-backed strategic advisor
"""

from brain.decision_router import Decision, DecisionRouter, DecisionTier
from brain.game_state import Action, CombatDecision, Entity, GameState
from brain.llm_agent import LLMStrategist, StrategyDecision
from brain.state_machine import GameStateMachine

__all__ = [
    "Action",
    "CombatDecision",
    "Decision",
    "DecisionRouter",
    "DecisionTier",
    "Entity",
    "GameState",
    "GameStateMachine",
    "LLMStrategist",
    "StrategyDecision",
]
