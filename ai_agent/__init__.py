"""
AI Agent module for Dragon Universe AI Automation System.

Provides fully autonomous AI gameplay using behavior trees, Q-learning,
goal-oriented hierarchies, and social engineering. Designed to work with
or without an LLM API — rule-based fallbacks ensure continuous operation.

Example::

    from ai_agent import AutonomousAgent

    agent = AutonomousAgent(
        state_extractor=extractor,
        knowledge_db=knowledge_db,
        input_controller=controller,
        llm_strategist=llm_agent,
    )
    agent.run()  # Blocking main loop

Submodules:
    - agent: Core autonomous agent with perceive-think-decide-act-learn loop
    - behavior_tree: Hierarchical behavior trees for complex decision making
    - learning: Q-learning and combat strategy learning
    - social_engineering: In-game social manipulation and chat intelligence
"""

from __future__ import annotations

from ai_agent.agent import (
    AutonomousAgent,
    GoalHierarchy,
    AgentMemory,
    Action,
)
from ai_agent.behavior_tree import (
    BehaviorTree,
    BTNode,
    Selector,
    Sequence,
    Parallel,
    Inverter,
    Repeater,
    Timeout,
    Action as BTAction,
    Condition,
    DUBehaviorTrees,
    Status,
)
from ai_agent.learning import QLearningAgent, CombatLearner
from ai_agent.social_engineering import SocialEngineering, ChatIntelExtractor

__all__ = [
    "AutonomousAgent",
    "GoalHierarchy",
    "AgentMemory",
    "Action",
    "BehaviorTree",
    "BTNode",
    "Selector",
    "Sequence",
    "Parallel",
    "Inverter",
    "Repeater",
    "Timeout",
    "BTAction",
    "Condition",
    "DUBehaviorTrees",
    "Status",
    "QLearningAgent",
    "CombatLearner",
    "SocialEngineering",
    "ChatIntelExtractor",
]
