"""
AFK Trainer module for Dragon Universe AI Automation System.

Provides unattended AFK training with detection evasion, intelligent routing,
and session management. Works in tandem with the ai_agent module for fully
autonomous play.

Example::

    from afk_trainer import AFKEngine, TrainingRoute, TRAINING_ROUTES

    engine = AFKEngine(controller, extractor, knowledge_db, anti_ban)
    engine.start_afk_training(method="auto", duration_hours=8.0)

    # ... hours later ...
    stats = engine.get_session_stats()
    engine.stop_afk_training()
"""

from __future__ import annotations

from afk_trainer.engine import (
    AFKEngine,
    TrainingRoute,
    TrainingStep,
    TRAINING_ROUTES,
)
from afk_trainer.evasion import AFKEvasion, ChatResponder

__all__ = [
    "AFKEngine",
    "AFKEvasion",
    "ChatResponder",
    "TrainingRoute",
    "TrainingStep",
    "TRAINING_ROUTES",
]
