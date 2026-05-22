"""
Plugin: Discord Webhook — Send notifications to Discord.

Posts rich embed messages to a Discord webhook URL for important events:
level-ups, deaths, combat milestones, and periodic status updates.

Requires:
    - ``requests`` library (or falls back to urllib).
    - ``DISCORD_WEBHOOK_URL`` environment variable or config.

Hooks:
    - on_level_up: Post level-up celebration.
    - on_combat_end: Post combat results.
    - on_state_change: Post major state changes.
    - on_shutdown: Post shutdown notice.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, Optional

from core.plugin_system import Plugin

logger = logging.getLogger(__name__)


class DiscordWebhookPlugin(Plugin):
    """Send DU bot events to a Discord channel via webhook.

    Configuration:
        Set the ``DISCORD_WEBHOOK_URL`` environment variable to your
        Discord webhook URL, or pass it via the ``webhook_url`` kwarg.

    Args:
        webhook_url: Discord webhook URL. If None, reads from env var.
        notify_level_up: Whether to post level-up messages.
        notify_combat: Whether to post combat end summaries.
        notify_state_changes: Whether to post state changes.
        status_interval_minutes: How often to post status updates (0=off).
    """

    def __init__(
        self,
        webhook_url: str | None = None,
        notify_level_up: bool = True,
        notify_combat: bool = True,
        notify_state_changes: bool = False,
        status_interval_minutes: float = 0.0,
    ) -> None:
        self._enabled = True
        self._webhook_url = webhook_url or os.environ.get("DISCORD_WEBHOOK_URL", "")
        self._notify_level_up = notify_level_up
        self._notify_combat = notify_combat
        self._notify_state_changes = notify_state_changes
        self._status_interval_minutes = status_interval_minutes
        self._last_status_post: float = 0.0
        self._combat_start_time: float = 0.0
        self._combat_kills: int = 0
        self._session_start: float = time.time()

    @property
    def name(self) -> str:
        return "discord_webhook"

    @property
    def description(self) -> str:
        return "Send bot event notifications to Discord"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def author(self) -> str:
        return "DU Bot Team"

    @property
    def hooks(self) -> list[str]:
        hooks = [
            "on_level_up",
            "on_combat_start",
            "on_combat_end",
            "on_shutdown",
        ]
        if self._notify_state_changes:
            hooks.append("on_state_change")
        if self._status_interval_minutes > 0:
            hooks.append("on_tick")
        return hooks

    # -- hook implementations -------------------------------------------------

    def on_level_up(self, tier: int, game_state: Any) -> None:
        """Post a level-up celebration to Discord."""
        if not self._notify_level_up or not self._webhook_url:
            return

        bp = getattr(game_state, "bp", 0)
        race = getattr(game_state, "race", "Unknown")
        location = getattr(game_state, "location", "Unknown")

        embed = {
            "title": f"Level Up! Tier {tier}",
            "description": f"{race} has reached Tier {tier:,} at {location}!",
            "color": 0x00FF00,  # Green
            "fields": [
                {"name": "Battle Power", "value": f"{bp:,}", "inline": True},
                {"name": "Race", "value": race, "inline": True},
                {"name": "Location", "value": location, "inline": True},
            ],
            "timestamp": self._iso_timestamp(),
        }

        self._send_embed(embed)
        self.log("info", "Posted level-up notification: Tier %d", tier)

    def on_combat_start(self, game_state: Any) -> None:
        """Record combat start time."""
        self._combat_start_time = time.time()
        self._combat_kills = 0

    def on_combat_end(self, game_state: Any) -> None:
        """Post combat summary to Discord."""
        if not self._notify_combat or not self._webhook_url:
            return

        combat_duration = time.time() - self._combat_start_time
        hp_pct = getattr(game_state, "health_pct", 0.0)
        bp = getattr(game_state, "bp", 0)

        # Determine outcome colour
        if hp_pct > 0:
            color = 0x3498DB  # Blue (victory)
            outcome = "Victory"
        else:
            color = 0xE74C3C  # Red (defeat)
            outcome = "Defeat"

        embed = {
            "title": f"Combat Ended — {outcome}",
            "description": f"Combat lasted {combat_duration:.1f}s",
            "color": color,
            "fields": [
                {"name": "Health Remaining", "value": f"{hp_pct:.0%}", "inline": True},
                {"name": "Current BP", "value": f"{bp:,}", "inline": True},
                {"name": "Duration", "value": f"{combat_duration:.1f}s", "inline": True},
            ],
            "timestamp": self._iso_timestamp(),
        }

        self._send_embed(embed)

    def on_state_change(
        self, old_state: str, new_state: str, game_state: Any
    ) -> None:
        """Post major state changes to Discord."""
        if not self._webhook_url:
            return

        # Only notify for important transitions
        important_transitions = {
            ("IDLE", "COMBAT"),
            ("EXPLORING", "COMBAT"),
            ("COMBAT", "FLEEING"),
            ("TRAINING", "COMBAT"),
            ("DEAD", "IDLE"),
        }

        if (old_state, new_state) not in important_transitions:
            return

        embed = {
            "title": "State Change",
            "description": f"{old_state} -> {new_state}",
            "color": 0xF39C12,  # Orange
            "fields": [
                {
                    "name": "Location",
                    "value": getattr(game_state, "location", "Unknown"),
                    "inline": True,
                },
            ],
            "timestamp": self._iso_timestamp(),
        }

        self._send_embed(embed)

    def on_tick(self, game_state: Any) -> None:
        """Post periodic status updates."""
        if self._status_interval_minutes <= 0:
            return

        now = time.time()
        interval_s = self._status_interval_minutes * 60
        if now - self._last_status_post < interval_s:
            return

        self._last_status_post = now
        self._post_status_update(game_state)

    def on_shutdown(self) -> None:
        """Post shutdown notice."""
        if not self._webhook_url:
            return

        uptime = time.time() - self._session_start
        embed = {
            "title": "Bot Shutdown",
            "description": f"Session ended after {uptime / 60:.1f} minutes",
            "color": 0x95A5A6,  # Grey
            "timestamp": self._iso_timestamp(),
        }
        self._send_embed(embed)

    # -- internal methods -----------------------------------------------------

    def _send_embed(self, embed: Dict[str, Any]) -> None:
        """Send a rich embed to the Discord webhook."""
        if not self._webhook_url:
            return

        payload = {"embeds": [embed]}

        try:
            import requests
            response = requests.post(
                self._webhook_url,
                json=payload,
                timeout=5,
                headers={"Content-Type": "application/json"},
            )
            response.raise_for_status()
        except ImportError:
            # Fallback to urllib
            self._send_urllib(payload)
        except Exception as exc:
            self.log("warning", "Discord webhook error: %s", exc)

    def _send_urllib(self, payload: Dict[str, Any]) -> None:
        """Fallback webhook sender using urllib."""
        import json as json_mod
        import urllib.request

        data = json_mod.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self._webhook_url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=5)
        except Exception as exc:
            self.log("warning", "Discord urllib error: %s", exc)

    def _post_status_update(self, game_state: Any) -> None:
        """Post a periodic status update embed."""
        uptime = time.time() - self._session_start
        bp = getattr(game_state, "bp", 0)
        tier = getattr(game_state, "tier", 0)
        race = getattr(game_state, "race", "Unknown")
        location = getattr(game_state, "location", "Unknown")
        state = getattr(game_state, "current_state", "Unknown")
        hp_pct = getattr(game_state, "health_pct", 0.0)

        embed = {
            "title": "Status Update",
            "description": f"{race} — Tier {tier:,} — {location}",
            "color": 0x9B59B6,  # Purple
            "fields": [
                {"name": "State", "value": state, "inline": True},
                {"name": "Health", "value": f"{hp_pct:.0%}", "inline": True},
                {"name": "BP", "value": f"{bp:,}", "inline": True},
                {"name": "Uptime", "value": f"{uptime / 60:.1f} min", "inline": True},
            ],
            "timestamp": self._iso_timestamp(),
        }
        self._send_embed(embed)

    @staticmethod
    def _iso_timestamp() -> str:
        """Return current UTC time as ISO 8601 string."""
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
