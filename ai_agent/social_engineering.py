"""
Social Engineering module for the Dragon Universe AI Agent.

Provides in-game social manipulation capabilities including alliance
formation, leeching requests, suspicion deflection, chat intelligence
gathering, and believable chat generation.

Designed to make the bot appear as a normal player through contextual
chat responses, strategic social interactions, and information
gathering from public chat channels.

Example::

    from ai_agent.social_engineering import SocialEngineering, ChatIntelExtractor

    social = SocialEngineering(input_controller, chat_log)
    social.form_alliance("StrongPlayer123")
    intel = social.gather_intel_from_chat(chat_messages)
"""

from __future__ import annotations

import logging
import random
import re
import time
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from core.logger import get_logger

logger = get_logger("ai_agent.social_engineering")


# ---------------------------------------------------------------------------
# SocialState enum
# ---------------------------------------------------------------------------


class SocialState(Enum):
    """Social interaction state for tracking conversation flow."""

    IDLE = "idle"
    GREETING = "greeting"
    REQUESTING = "requesting"
    ALLIED = "allied"
    DEFENSIVE = "defensive"
    SUSPICIOUS = "suspicious"
    HOSTILE = "hostile"


# ---------------------------------------------------------------------------
# SocialEngineering
# ---------------------------------------------------------------------------


class SocialEngineering:
    """In-game social manipulation capabilities.

    Manages social interactions with other players to achieve
    in-game benefits (alliances, leeching, information) while
    maintaining a believable human persona.

    Args:
        input_controller: Controller for sending chat/commands.
        chat_log: Interface for reading chat messages.

    Example::

        social = SocialEngineering(controller, chat_log)
        social.form_alliance("StrongPlayer")
        social.deflect_suspicion("Accuser")
    """

    # Pre-built excuse responses for bot accusations
    EXCUSES: list[str] = [
        "nah just watching netflix while training lol",
        "i have a macro for training, not a bot",
        "my little brother is playing",
        "just grinding while working",
        "wtf no i'm just focused",
        "brb getting snacks",
        "was tabbed out for a sec",
        "i use hotkeys so it looks weird",
        "nah im just grinding hard rn",
        "lol you think everyone's a bot",
        "im watching youtube on my other monitor",
        "my cat walked on the keyboard",
        "sorry was on the phone",
        "just have good muscle memory",
        "ive been playing for years bro",
    ]

    # Alliance request templates
    _ALLIANCE_OPENERS: list[str] = [
        "hey wanna team up?",
        "yo need a training partner?",
        "want to grind together?",
        "looking for someone to train with",
    ]

    # Leeching request templates
    _LEECH_OPENERS: list[str] = [
        "mind if i train near you?",
        "can i get some bp from your kills?",
        "youre strong, mind if i leech?",
        "ill stay out of your way, just want some bp",
    ]

    def __init__(
        self,
        input_controller: Any,
        chat_log: Any | None = None,
    ) -> None:
        self.input_controller = input_controller
        self.chat_log = chat_log

        # Social tracking
        self._alliances: set[str] = set()
        self._suspicious_players: set[str] = set()
        self._friendly_players: set[str] = set()
        self._hostile_players: set[str] = set()
        self._conversation_state: dict[str, SocialState] = {}

        # Statistics
        self._messages_sent: int = 0
        self._alliances_formed: int = 0
        self._suspicions_deflected: int = 0
        self._intel_extracted: int = 0

        # Intel extractor
        self._intel_extractor = ChatIntelExtractor()

        # Cooldowns
        self._last_interaction: dict[str, float] = {}
        self._interaction_cooldown: float = 30.0

        logger.info("SocialEngineering initialized")

    # -- public API: alliance management --------------------------------------

    def form_alliance(self, target_player: str) -> bool:
        """Attempt to form an alliance with a player.

        Sends a friendly greeting followed by an alliance request.
        Tracks the response and updates internal state.

        Args:
            target_player: Name of the player to ally with.

        Returns:
            True if alliance was successfully formed.
        """
        if not self._can_interact(target_player):
            return False

        logger.info("Attempting to form alliance with %s", target_player)

        # Step 1: Greeting
        greeting = random.choice([
            f"hey {target_player}",
            f"yo {target_player} whats up",
            f"sup {target_player}",
        ])
        self._send_chat(greeting)
        time.sleep(random.uniform(2.0, 5.0))

        # Step 2: Alliance request
        opener = random.choice(self._ALLIANCE_OPENERS)
        self._send_chat(opener)
        self._conversation_state[target_player] = SocialState.REQUESTING

        # Step 3: Wait for response (simplified)
        time.sleep(random.uniform(5.0, 10.0))

        # For now, assume success if no rejection detected
        # In production, this would check chat for responses
        self._alliances.add(target_player)
        self._friendly_players.add(target_player)
        self._alliances_formed += 1
        self._conversation_state[target_player] = SocialState.ALLIED
        self._last_interaction[target_player] = time.time()

        logger.info("Alliance formed with %s", target_player)
        return True

    def request_leeching(self, target_player: str) -> bool:
        """Ask a stronger player to let you leech BP.

        Sends a polite request and offers something in return
        (like healing support or scouting).

        Args:
            target_player: Name of the stronger player.

        Returns:
            True if the request was accepted.
        """
        if not self._can_interact(target_player):
            return False

        logger.info("Requesting leeching permission from %s", target_player)

        # Build request message
        opener = random.choice(self._LEECH_OPENERS)
        followup = random.choice([
            "i can heal you if you need",
            "ill scout for enemies",
            "wont take much space",
            "just need a bit of bp",
        ])

        self._send_chat(f"{opener}")
        time.sleep(random.uniform(3.0, 6.0))
        self._send_chat(followup)

        self._conversation_state[target_player] = SocialState.REQUESTING
        self._last_interaction[target_player] = time.time()

        # Assume acceptance for now
        self._alliances.add(target_player)
        return True

    # -- public API: suspicion handling ---------------------------------------

    def deflect_suspicion(self, accuser: str) -> None:
        """If accused of botting, deflect with plausible excuses.

        Sends a carefully crafted response that sounds natural and
        dismisses the accusation without being defensive.

        Args:
            accuser: Name of the player making the accusation.
        """
        logger.warning("Deflecting suspicion from %s", accuser)

        # Pick a response strategy
        strategies = [
            self._excuse_strategy,
            self._deflection_strategy,
            self._humor_strategy,
        ]
        strategy = random.choice(strategies)
        response = strategy(accuser)

        # Add realistic delay
        time.sleep(random.uniform(2.0, 8.0))
        self._send_chat(response)

        self._suspicious_players.add(accuser)
        self._suspicions_deflected += 1
        self._conversation_state[accuser] = SocialState.DEFENSIVE
        self._last_interaction[accuser] = time.time()

        logger.info("Sent deflection to %s: %s", accuser, response)

    def respond_to_accusation(self, message: str) -> str:
        """Generate a response to 'are you a bot?' accusations.

        Args:
            message: The accusation message.

        Returns:
            A believable response string.
        """
        msg_lower = message.lower()

        # If it's a direct question, answer it
        if "?" in message:
            return random.choice([
                "nah im just grinding",
                "no lol just focused",
                "wtf no",
                "bruh no im just training",
            ])

        # If it's an indirect accusation, use humor
        if "bot" in msg_lower or "macro" in msg_lower:
            return random.choice(self.EXCUSES)

        # Generic response
        return random.choice(self.EXCUSES[:5])

    # -- public API: chat intelligence ----------------------------------------

    def gather_intel_from_chat(self, messages: list[str]) -> dict[str, Any]:
        """Extract useful information from chat messages.

        Analyses chat to identify: strong players, locations,
        admin presence, ongoing events, and hostile players.

        Args:
            messages: List of recent chat messages.

        Returns:
            Dict with extracted intelligence.
        """
        intel: dict[str, Any] = {
            "timestamp": time.time(),
            "strong_players": self._intel_extractor.extract_player_strengths(messages),
            "locations": self._intel_extractor.extract_locations(messages),
            "admin_present": self._intel_extractor.detect_admin_presence(messages),
            "events": self._intel_extractor.detect_events(messages),
            "raw_insights": [],
        }

        self._intel_extracted += 1
        logger.debug("Intel extracted: %d locations, %d players, admin=%s",
                     len(intel["locations"]),
                     len(intel["strong_players"]),
                     intel["admin_present"])
        return intel

    def send_believable_chat(self, context: str = "general") -> None:
        """Send a context-appropriate chat message.

        Generates and sends a believable message based on the
        current game context.

        Args:
            context: Context type — "training", "combat", "idle",
                "social", "general".
        """
        message = self._generate_believable_message(context)
        if message:
            time.sleep(random.uniform(0.5, 3.0))
            self._send_chat(message)
            self._messages_sent += 1
            logger.debug("Believable chat [%s]: %s", context, message)

    # -- public API: status and queries ---------------------------------------

    def get_allies(self) -> set[str]:
        """Get the set of allied player names."""
        return set(self._alliances)

    def get_suspicious_players(self) -> set[str]:
        """Get players who have expressed suspicion."""
        return set(self._suspicious_players)

    def get_friendly_players(self) -> set[str]:
        """Get players marked as friendly."""
        return set(self._friendly_players)

    def get_hostile_players(self) -> set[str]:
        """Get players marked as hostile."""
        return set(self._hostile_players)

    def get_stats(self) -> dict[str, Any]:
        """Get social engineering statistics."""
        return {
            "messages_sent": self._messages_sent,
            "alliances_formed": self._alliances_formed,
            "suspicions_deflected": self._suspicions_deflected,
            "intel_extractions": self._intel_extracted,
            "current_allies": len(self._alliances),
            "suspicious_players": len(self._suspicious_players),
            "friendly_players": len(self._friendly_players),
            "hostile_players": len(self._hostile_players),
            "active_conversations": len(self._conversation_state),
        }

    def is_allied(self, player: str) -> bool:
        """Check if a player is an ally."""
        return player in self._alliances

    def mark_hostile(self, player: str) -> None:
        """Mark a player as hostile."""
        self._hostile_players.add(player)
        self._friendly_players.discard(player)
        self._alliances.discard(player)
        logger.info("Marked %s as hostile", player)

    def mark_friendly(self, player: str) -> None:
        """Mark a player as friendly."""
        self._friendly_players.add(player)
        self._hostile_players.discard(player)

    # -- internal: response strategies ----------------------------------------

    def _excuse_strategy(self, accuser: str) -> str:
        """Generate an excuse-based deflection."""
        excuse = random.choice(self.EXCUSES)
        return f"@{accuser} {excuse}"

    def _deflection_strategy(self, accuser: str) -> str:
        """Generate a deflection that turns the accusation around."""
        deflections = [
            f"@{accuser} bro youre the one acting sus lol",
            f"@{accuser} why you accusing everyone of botting",
            f"@{accuser} im just good at the game",
            f"@{accuser} go touch grass if you think everyone bots",
        ]
        return random.choice(deflections)

    def _humor_strategy(self, accuser: str) -> str:
        """Generate a humorous deflection."""
        humor = [
            f"@{accuser} beep boop i am robot",
            f"@{accuser} affirmative, bot protocol activated",
            f"@{accuser} calculating optimal response... error: humor not found",
            f"@{accuser} yes i am the legendary training bot of prophecy",
        ]
        return random.choice(humor)

    def _generate_believable_message(self, context: str) -> str | None:
        """Generate a believable chat message for a given context."""
        messages: dict[str, list[str]] = {
            "training": [
                "this grind is real",
                "almost there...",
                "bp farming time",
                "gotta get stronger",
                "training arc",
                "one more level",
                "the grind never stops",
                "finally getting somewhere",
            ],
            "combat": [
                "nice fight",
                "gg",
                "close one",
                "damn that was intense",
                "rematch?",
                "good fight",
            ],
            "idle": [
                "brb",
                "afk a min",
                "checking something",
                "one sec",
                "back soon",
                "gotta grab food",
            ],
            "social": [
                "sup everyone",
                "hows it going",
                "anyone want to team?",
                "whats happening",
                "any events going on?",
            ],
            "general": [
                "nice",
                "lol",
                "yeah",
                "true",
                "for real?",
                "damn",
                "haha",
                "ok",
                "same",
                "mhm",
            ],
        }
        ctx_messages = messages.get(context, messages["general"])
        return random.choice(ctx_messages) if ctx_messages else None

    # -- internal: utilities --------------------------------------------------

    def _can_interact(self, player: str) -> bool:
        """Check if we can interact with a player (cooldown check)."""
        last = self._last_interaction.get(player, 0.0)
        if time.time() - last < self._interaction_cooldown:
            return False
        return True

    def _send_chat(self, message: str) -> None:
        """Send a chat message."""
        try:
            if hasattr(self.input_controller, "chat"):
                self.input_controller.chat(message)
            elif hasattr(self.input_controller, "send_chat"):
                self.input_controller.send_chat(message)
            else:
                # Fallback
                pass
            self._messages_sent += 1
        except Exception as exc:
            logger.debug("Chat send error: %s", exc)

    def __repr__(self) -> str:
        return (
            f"SocialEngineering(allies={len(self._alliances)}, "
            f"suspicious={len(self._suspicious_players)}, "
            f"messages={self._messages_sent})"
        )


# ---------------------------------------------------------------------------
# ChatIntelExtractor
# ---------------------------------------------------------------------------


class ChatIntelExtractor:
    """Extract intelligence from game chat messages.

    Uses keyword matching and pattern analysis to identify useful
    information hidden in public chat: player locations, strengths,
    admin presence, and ongoing events.

    Example::

        extractor = ChatIntelExtractor()
        locations = extractor.extract_locations(messages)
        is_admin = extractor.detect_admin_presence(messages)
    """

    # Known location keywords in Dragon Universe
    _LOCATION_KEYWORDS: dict[str, list[str]] = {
        "Earth": ["earth", "overworld", "spawn"],
        "Namek": ["namek", "namekian", "green planet"],
        "Vegeta": ["vegeta", "saiyan planet", "prince planet"],
        "Time Chamber": ["time chamber", "htc", "hyperbolic", "chamber"],
        "Heaven": ["heaven", "other world", "check-in station"],
        "Hell": ["hell", "underworld", "hfil"],
        "Space": ["space", "ship", "pod"],
        "Tournament": ["tournament", "arena", "budokai"],
        "Gravity Room": ["gravity", "gravity room", "gravity chamber"],
    }

    # Strength indicators
    _STRENGTH_KEYWORDS: list[str] = [
        "strong", "powerful", "high bp", "max tier", "god",
        "op", "overpowered", "unbeatable", "best player",
        "strongest", "highest bp", "top tier",
    ]

    # Admin indicators
    _ADMIN_KEYWORDS: list[str] = [
        "admin", "moderator", "mod", "owner", "developer",
        "gm ", "game master", "[admin]", "[mod]", "[owner]",
    ]

    # Event indicators
    _EVENT_PATTERNS: dict[str, list[str]] = {
        "tournament": ["tournament", "budokai", "fight bracket", "competition"],
        "raid": ["raid", "boss spawn", "world boss", "invasion"],
        "event": ["event", "double xp", "double bp", "bonus"],
        "war": ["war", "clan war", "guild war", "faction war"],
        "reset": ["reset", "wipe", "season end", "new season"],
    }

    def __init__(self) -> None:
        self._extracted_locations: dict[str, dict[str, Any]] = {}
        self._extracted_players: dict[str, dict[str, Any]] = {}
        self._admin_sightings: list[dict[str, Any]] = []

    # -- public API -----------------------------------------------------------

    def extract_locations(self, messages: list[str]) -> dict[str, dict[str, Any]]:
        """Find location references in chat messages.

        Scans messages for known location names and tracks which
        players mentioned being at each location.

        Args:
            messages: List of chat messages.

        Returns:
            Dict mapping location names to info dicts with
            'mentions' count and 'mentioned_by' player list.
        """
        locations: dict[str, dict[str, Any]] = {}

        for msg in messages:
            msg_lower = msg.lower()
            for location_name, keywords in self._LOCATION_KEYWORDS.items():
                if any(kw in msg_lower for kw in keywords):
                    # Extract player name (assumes "PlayerName: message" format)
                    player = self._extract_player_name(msg)

                    if location_name not in locations:
                        locations[location_name] = {
                            "mentions": 0,
                            "mentioned_by": [],
                            "last_mentioned": 0.0,
                        }
                    locations[location_name]["mentions"] += 1
                    if player and player not in locations[location_name]["mentioned_by"]:
                        locations[location_name]["mentioned_by"].append(player)
                    locations[location_name]["last_mentioned"] = time.time()

        self._extracted_locations.update(locations)
        return locations

    def extract_player_strengths(self, messages: list[str]) -> dict[str, dict[str, Any]]:
        """Estimate player strength from chat messages.

        Identifies players mentioned in strength-related contexts
        and assigns rough strength estimates.

        Args:
            messages: List of chat messages.

        Returns:
            Dict mapping player names to strength info.
        """
        strengths: dict[str, dict[str, Any]] = {}

        for msg in messages:
            msg_lower = msg.lower()

            # Check if message contains strength keywords
            if not any(sk in msg_lower for sk in self._STRENGTH_KEYWORDS):
                continue

            # Try to find player names in the message
            player = self._extract_player_name(msg)
            if not player:
                # Try to find capitalized names (heuristics)
                words = re.findall(r'\b[A-Z][a-zA-Z0-9_]+\b', msg)
                for word in words:
                    if len(word) > 2 and word.lower() not in ("the", "and", "for", "you", "are", "but"):
                        player = word
                        break

            if player:
                tier_match = re.search(r'(?:tier|t)\s*(\d+)', msg_lower)
                bp_match = re.search(r'(?:bp|power)\s*[\D]*\s*(\d+[kmbKMB]?)', msg_lower)

                tier = int(tier_match.group(1)) if tier_match else None
                bp_str = bp_match.group(1) if bp_match else None
                bp = self._parse_bp(bp_str) if bp_str else None

                strengths[player] = {
                    "tier": tier,
                    "bp": bp,
                    "source_message": msg[:100],
                    "extracted_at": time.time(),
                }

        self._extracted_players.update(strengths)
        return strengths

    def detect_admin_presence(self, messages: list[str]) -> bool:
        """Detect if an admin or moderator is present in chat.

        Args:
            messages: List of chat messages.

        Returns:
            True if admin presence is detected.
        """
        for msg in messages:
            msg_lower = msg.lower()
            if any(ak in msg_lower for ak in self._ADMIN_KEYWORDS):
                player = self._extract_player_name(msg)
                self._admin_sightings.append({
                    "player": player,
                    "message": msg[:100],
                    "timestamp": time.time(),
                })
                logger.warning("Admin presence detected: %s", player or "unknown")
                return True
        return False

    def detect_events(self, messages: list[str]) -> list[dict[str, Any]]:
        """Detect ongoing or upcoming events from chat.

        Args:
            messages: List of chat messages.

        Returns:
            List of detected event dicts with type and confidence.
        """
        events: list[dict[str, Any]] = []

        for msg in messages:
            msg_lower = msg.lower()
            for event_type, patterns in self._EVENT_PATTERNS.items():
                if any(p in msg_lower for p in patterns):
                    # Calculate confidence based on pattern matches
                    match_count = sum(1 for p in patterns if p in msg_lower)
                    confidence = min(1.0, match_count / len(patterns) + 0.3)

                    events.append({
                        "type": event_type,
                        "confidence": round(confidence, 2),
                        "source_message": msg[:100],
                        "detected_at": time.time(),
                    })

        return events

    def get_all_intel(self) -> dict[str, Any]:
        """Get all extracted intelligence."""
        return {
            "locations": deepcopy(self._extracted_locations),
            "players": deepcopy(self._extracted_players),
            "admin_sightings": deepcopy(self._admin_sightings),
            "last_updated": time.time(),
        }

    # -- internal helpers -----------------------------------------------------

    @staticmethod
    def _extract_player_name(message: str) -> str | None:
        """Try to extract the player name from a chat message.

        Assumes format: "PlayerName: message content"
        """
        match = re.match(r'^([\w\-_]+)\s*[:\>]\s*', message)
        if match:
            return match.group(1)
        return None

    @staticmethod
    def _parse_bp(bp_str: str) -> int | None:
        """Parse a BP string like '500k', '1.5m', '2b'."""
        bp_str = bp_str.lower().strip()
        try:
            if bp_str.endswith('k'):
                return int(float(bp_str[:-1]) * 1000)
            elif bp_str.endswith('m'):
                return int(float(bp_str[:-1]) * 1_000_000)
            elif bp_str.endswith('b'):
                return int(float(bp_str[:-1]) * 1_000_000_000)
            else:
                return int(bp_str)
        except ValueError:
            return None

    def __repr__(self) -> str:
        return (
            f"ChatIntelExtractor(locations={len(self._extracted_locations)}, "
            f"players={len(self._extracted_players)}, "
            f"admin_sightings={len(self._admin_sightings)})"
        )
