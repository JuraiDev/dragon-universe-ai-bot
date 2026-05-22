"""
Compatibility shim for older pip / build environments.

All project configuration lives in ``pyproject.toml``.  This file is only
needed for legacy consumers that still expect a ``setup.py`` to be present.
"""

from __future__ import annotations

from setuptools import setup

setup()
