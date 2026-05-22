"""
Input module for Dragon Universe AI Automation System.

Provides human-like keyboard and mouse input via PyDirectInput with
safety checks, window verification, and emergency stop support.
"""

from input.controller import (
    DU_KEYS,
    InputController,
)

__all__ = [
    "DU_KEYS",
    "InputController",
]
