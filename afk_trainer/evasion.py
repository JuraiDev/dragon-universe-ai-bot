"""
AFK Detection Evasion for Dragon Universe AI Automation System.

Sophisticated evasion techniques to avoid AFK detection systems:
- Micro-movements and random lookarounds
- Contextual chat responses
- Human-like training pattern variation
- Occasional believable chat messages
- Menu interactions
- Typing simulation

Designed to mimic real player behaviour with randomised timing,
plausible excuses, and context-aware responses.

Example::

    from afk_trainer.evasion import AFKEvasion, ChatResponder

    evasion = AFKEvasion(input_controller, config={"heartbeat_interval": 30.0})
    evasion.heartbeat()  # Run all evasion techniques
"""

from __future__ import annotations

import logging
import random
import string
import threading
import time
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.logger import get_logger

logger = get_logger("afk_trainer.evasion")


# ---------------------------------------------------------------------------
# EvasionConfig
# ---------------------------------------------------------------------------


@dataclass
class EvasionConfig:
    """Configuration for AFK evasion behaviour.

    All timing values are in seconds. Random jitter is applied on top
    of base intervals to prevent predictable patterns.

    Attributes:
        heartbeat_interval: Base seconds between heartbeat checks.
        micro_movement_chance: Probability of micro-movement per heartbeat (0-1).
        lookaround_chance: Probability of random lookaround per heartbeat (0-1).
        emote_chance: Probability of random emote per heartbeat (0-1).
        chat_chance: Probability of sending chat per heartbeat (0-1).
        menu_open_chance: Probability of opening a menu per heartbeat (0-1).
        typing_sim_chance: Probability of simulating typing per heartbeat (0-1).
        max_evaded_log: Maximum evasion events to keep in history.
        response_cooldown: Minimum seconds between chat responses.
        max_daily_messages: Maximum chat messages per day.
        enable_all: Whether all evasion techniques are enabled.
    """

    heartbeat_interval: float = 30.0
    micro_movement_chance: float = 0.15
    lookaround_chance: float = 0.08
    emote_chance: float = 0.03
    chat_chance: float = 0.05
    menu_open_chance: float = 0.02
    typing_sim_chance: float = 0.04
    max_evaded_log: int = 1000
    response_cooldown: float = 10.0
    max_daily_messages: int = 50
    enable_all: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EvasionConfig":
        """Create config from a dictionary, ignoring unknown keys."""
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)

    def to_dict(self) -> dict[str, Any]:
        """Serialize config to a dictionary."""
        return {
            "heartbeat_interval": self.heartbeat_interval,
            "micro_movement_chance": self.micro_movement_chance,
            "lookaround_chance": self.lookaround_chance,
            "emote_chance": self.emote_chance,
            "chat_chance": self.chat_chance,
            "menu_open_chance": self.menu_open_chance,
            "typing_sim_chance": self.typing_sim_chance,
            "max_evaded_log": self.max_evaded_log,
            "response_cooldown": self.response_cooldown,
            "max_daily_messages": self.max_daily_messages,
            "enable_all": self.enable_all,
        }


# ---------------------------------------------------------------------------
# AFKEvasion
# ---------------------------------------------------------------------------


class AFKEvasion:
    """Evade AFK detection with sophisticated techniques.

    Runs a set of human-like behaviours at configurable intervals
    to avoid triggering AFK detection systems. All actions are
    weighted by probability and include random timing jitter.

    Args:
        input_controller: Controller for sending game input.
        config: EvasionConfig instance or dict of overrides.

    Example::

        evasion = AFKEvasion(controller, config={"heartbeat_interval": 45.0})

        # Run in a loop
        while training:
            evasion.heartbeat()
            time.sleep(evasion.config.heartbeat_interval)
    """

    # Direction keys for lookaround
    _DIRECTIONS: Tuple[str, ...] = ("north", "south", "east", "west",
                                      "northeast", "northwest", "southeast", "southwest")

    # Emote list
    _EMOTES: Tuple[str, ...] = (
        "stretch", "yawn", "look", "sit", "stand", "nod",
        "scratch", "laugh", "sigh", "stretch arms",
    )

    def __init__(
        self,
        input_controller: Any,
        config: dict[str, Any] | EvasionConfig | None = None,
    ) -> None:
        self.input_controller = input_controller
        self.config = (
            config if isinstance(config, EvasionConfig)
            else EvasionConfig.from_dict(config or {})
        )

        # Evasion tracking
        self._evaded_count: int = 0
        self._evasion_log: list[dict[str, Any]] = []
        self._last_chat_time: float = 0.0
        self._daily_message_count: int = 0
        self._last_day_reset: float = time.time()

        # Chat responder
        self._chat_responder = ChatResponder()

        # Thread safety
        self._lock = threading.Lock()

        # Statistics
        self._stats: dict[str, int] = {
            "micro_movements": 0,
            "lookarounds": 0,
            "emotes": 0,
            "chat_messages": 0,
            "menu_opens": 0,
            "typing_sims": 0,
        }

        logger.info("AFKEvasion initialized (heartbeat=%.1fs)", self.config.heartbeat_interval)

    # -- public API: evasion techniques ---------------------------------------

    def micro_movement(self) -> None:
        """Tiny, barely noticeable movement to prevent AFK kick.

        Sends a very short movement input in a random direction.
        The movement is small enough to not disrupt training but
        enough to register as player activity.
        """
        if not self.config.enable_all:
            return

        direction = random.choice(self._DIRECTIONS)
        duration = random.uniform(0.05, 0.2)

        try:
            self._send_input(f"move {direction}", duration)
            self._record_evasion("micro_movement", {"direction": direction, "duration": duration})
            self._stats["micro_movements"] += 1
            logger.debug("Micro-movement: %s for %.2fs", direction, duration)
        except Exception as exc:
            logger.debug("Micro-movement error: %s", exc)

    def random_lookaround(self) -> None:
        """Occasionally look in a random direction.

        Simulates a player looking around their surroundings.
        Uses two quick directional inputs to appear natural.
        """
        if not self.config.enable_all:
            return

        dir1 = random.choice(self._DIRECTIONS)
        dir2 = random.choice([d for d in self._DIRECTIONS if d != dir1])

        try:
            self._send_input(f"face {dir1}", 0.1)
            time.sleep(random.uniform(0.3, 0.8))
            self._send_input(f"face {dir2}", 0.1)
            time.sleep(random.uniform(0.2, 0.5))
            self._record_evasion("lookaround", {"dirs": [dir1, dir2]})
            self._stats["lookarounds"] += 1
            logger.debug("Lookaround: %s -> %s", dir1, dir2)
        except Exception as exc:
            logger.debug("Lookaround error: %s", exc)

    def random_emote(self) -> None:
        """Send a random emote occasionally.

        Uses a curated list of common emotes that real players use
        while idling or training.
        """
        if not self.config.enable_all:
            return

        emote = random.choice(self._EMOTES)

        try:
            self._send_input(emote, 0.5)
            self._record_evasion("emote", {"emote": emote})
            self._stats["emotes"] += 1
            logger.debug("Emote: %s", emote)
        except Exception as exc:
            logger.debug("Emote error: %s", exc)

    def respond_to_ping(self, player_name: str, message: str) -> None:
        """Respond when someone mentions the player by name.

        Generates a contextual response using the ChatResponder
        and sends it with a realistic delay.

        Args:
            player_name: The bot's player name (to detect pings).
            message: The chat message to check for pings.
        """
        if not self.config.enable_all:
            return

        if player_name.lower() not in message.lower():
            return

        # Check cooldown
        if time.time() - self._last_chat_time < self.config.response_cooldown:
            return

        response = self._chat_responder.generate_response(message, {})
        if response:
            # Realistic typing delay
            time.sleep(random.uniform(1.0, 3.0))
            self._send_chat(response)
            self._last_chat_time = time.time()
            self._daily_message_count += 1
            self._stats["chat_messages"] += 1
            self._record_evasion("ping_response", {"message": message, "response": response})
            logger.debug("Responded to ping: %s", response)

    def vary_training_pattern(self) -> None:
        """Add human variation to training rhythm.

        Instead of training with perfect timing, this introduces
        random pauses, intensity changes, and brief stops that
        mimic a real player's inconsistent attention.
        """
        if not self.config.enable_all:
            return

        variations = [
            ("pause", random.uniform(1.0, 5.0)),
            ("speed_change", random.uniform(0.7, 1.4)),
            ("brief_stop", random.uniform(0.5, 3.0)),
        ]
        action, value = random.choice(variations)

        try:
            if action == "pause":
                time.sleep(value)
            elif action == "speed_change":
                self._send_input(f"train speed {value:.1f}", 0.1)
            elif action == "brief_stop":
                self._send_input("stop_training", 0.1)
                time.sleep(value)
                self._send_input("start_training", 0.1)

            self._record_evasion("pattern_variation", {"action": action, "value": value})
            logger.debug("Training pattern variation: %s = %.2f", action, value)
        except Exception as exc:
            logger.debug("Pattern variation error: %s", exc)

    def occasional_chat(self) -> None:
        """Send occasional believable chat messages.

        Uses the ChatResponder to generate context-appropriate
        messages. Respects daily message limits and cooldowns.
        """
        if not self.config.enable_all:
            return

        # Check daily limit
        self._reset_daily_count_if_needed()
        if self._daily_message_count >= self.config.max_daily_messages:
            return

        # Check cooldown
        if time.time() - self._last_chat_time < self.config.response_cooldown:
            return

        # Only chat occasionally
        if random.random() > self.config.chat_chance:
            return

        contexts = ["training", "idle", "afk", "general"]
        context = random.choice(contexts)
        message = self._chat_responder.generate_believable_chat(context)

        if message:
            time.sleep(random.uniform(0.5, 2.0))
            self._send_chat(message)
            self._last_chat_time = time.time()
            self._daily_message_count += 1
            self._stats["chat_messages"] += 1
            self._record_evasion("occasional_chat", {"message": message, "context": context})
            logger.debug("Occasional chat: %s", message)

    def simulate_typing(self) -> None:
        """Simulate typing in chat box without sending.

        Opens the chat box, types random characters, then closes it.
        This registers as player activity without sending messages.
        """
        if not self.config.enable_all:
            return

        try:
            # Open chat
            self._send_input("open_chat", 0.1)
            time.sleep(random.uniform(0.3, 0.8))

            # Type random characters
            chars = random.choices(string.ascii_lowercase + " ", k=random.randint(3, 15))
            fake_text = "".join(chars).strip()

            for char in fake_text:
                self._send_input(f"type {char}", 0.05)
                time.sleep(random.uniform(0.05, 0.2))

            # Close without sending (ESC or Enter+Backspace pattern)
            if random.random() < 0.5:
                self._send_input("cancel_chat", 0.1)
            else:
                # "Send" then immediately follow up (looks like a typo correction)
                pass

            time.sleep(random.uniform(0.2, 0.5))
            self._record_evasion("typing_sim", {"length": len(fake_text)})
            self._stats["typing_sims"] += 1
            logger.debug("Typing simulation: %d chars", len(fake_text))
        except Exception as exc:
            logger.debug("Typing simulation error: %s", exc)

    def random_menu_open(self) -> None:
        """Occasionally open and close a menu.

        Simulates a player checking their stats, inventory, or
        skills — common behaviour during long training sessions.
        """
        if not self.config.enable_all:
            return

        menus = ["stats", "skills", "inventory", "map", "options", "help"]
        menu = random.choice(menus)

        try:
            # Open menu
            self._send_input(f"menu {menu}", 0.5)
            time.sleep(random.uniform(1.0, 4.0))

            # Close menu
            self._send_input("menu close", 0.2)
            time.sleep(random.uniform(0.3, 0.7))

            self._record_evasion("menu_open", {"menu": menu})
            self._stats["menu_opens"] += 1
            logger.debug("Menu open/close: %s", menu)
        except Exception as exc:
            logger.debug("Menu open error: %s", exc)

    # -- public API: main loop ------------------------------------------------

    def heartbeat(self) -> None:
        """Run all evasion techniques on schedule. Main entry point.

        Should be called periodically (e.g., every heartbeat_interval
        seconds) while the bot is running. Each technique has its own
        probability of firing, so not all run every call.
        """
        self._reset_daily_count_if_needed()

        # Micro-movement
        if random.random() < self.config.micro_movement_chance:
            self.micro_movement()

        # Random lookaround
        if random.random() < self.config.lookaround_chance:
            self.random_lookaround()

        # Random emote
        if random.random() < self.config.emote_chance:
            self.random_emote()

        # Occasional chat
        if random.random() < self.config.chat_chance:
            self.occasional_chat()

        # Random menu open
        if random.random() < self.config.menu_open_chance:
            self.random_menu_open()

        # Typing simulation
        if random.random() < self.config.typing_sim_chance:
            self.simulate_typing()

        self._evaded_count += 1
        logger.debug("Heartbeat complete (#%d)", self._evaded_count)

    def run_async(self, stop_event: threading.Event) -> None:
        """Run heartbeat in a loop until stop_event is set.

        Args:
            stop_event: Threading event to signal stopping.
        """
        logger.info("AFKEvasion async loop started")
        while not stop_event.is_set():
            self.heartbeat()
            # Add jitter to the interval
            jitter = random.uniform(0.8, 1.3)
            interval = self.config.heartbeat_interval * jitter
            stop_event.wait(timeout=interval)
        logger.info("AFKEvasion async loop stopped")

    # -- public API: statistics -----------------------------------------------

    def get_evaded_count(self) -> int:
        """Return how many AFK check heartbeats have been successfully run."""
        return self._evaded_count

    def get_stats(self) -> dict[str, Any]:
        """Return detailed evasion statistics."""
        return {
            "evaded_count": self._evaded_count,
            "daily_messages": self._daily_message_count,
            "max_daily_messages": self.config.max_daily_messages,
            **deepcopy(self._stats),
            "recent_evasions": self._get_recent_evasions(10),
        }

    def get_recent_evasions(self, count: int = 20) -> list[dict[str, Any]]:
        """Get the most recent evasion events."""
        return self._get_recent_evasions(count)

    # -- internal helpers -----------------------------------------------------

    def _send_input(self, command: str, duration: float = 0.1) -> None:
        """Send an input command via the controller."""
        try:
            if hasattr(self.input_controller, "send"):
                self.input_controller.send(command)
            elif hasattr(self.input_controller, "send_command"):
                self.input_controller.send_command(command)
            elif hasattr(self.input_controller, "press_key"):
                self.input_controller.press_key(command, duration)
        except Exception as exc:
            logger.debug("Input send error: %s", exc)

    def _send_chat(self, message: str) -> None:
        """Send a chat message via the controller."""
        try:
            if hasattr(self.input_controller, "chat"):
                self.input_controller.chat(message)
            elif hasattr(self.input_controller, "send_chat"):
                self.input_controller.send_chat(message)
            else:
                self._send_input(f"say {message}")
        except Exception as exc:
            logger.debug("Chat send error: %s", exc)

    def _record_evasion(self, technique: str, details: dict[str, Any]) -> None:
        """Record an evasion event to the log."""
        with self._lock:
            event = {
                "technique": technique,
                "timestamp": time.time(),
                **details,
            }
            self._evasion_log.append(event)
            if len(self._evasion_log) > self.config.max_evaded_log:
                self._evasion_log.pop(0)

    def _get_recent_evasions(self, count: int) -> list[dict[str, Any]]:
        """Get the N most recent evasion events."""
        with self._lock:
            return deepcopy(self._evasion_log[-count:])

    def _reset_daily_count_if_needed(self) -> None:
        """Reset the daily message counter if a day has passed."""
        elapsed = time.time() - self._last_day_reset
        if elapsed >= 86400:  # 24 hours
            self._daily_message_count = 0
            self._last_day_reset = time.time()
            logger.debug("Daily message count reset")

    def __repr__(self) -> str:
        return f"AFKEvasion(evaded={self._evaded_count}, messages_today={self._daily_message_count})"


# ---------------------------------------------------------------------------
# ChatResponder
# ---------------------------------------------------------------------------


class ChatResponder:
    """Intelligent chat response system for AFK evasion.

    Generates contextual, believable chat responses based on message
    content and conversation context. Uses keyword matching and
    response templates with random selection.

    Example::

        responder = ChatResponder()
        if responder.should_respond("hey are you there?", "SomePlayer"):
            reply = responder.generate_response("hey are you there?", {})
            print(reply)  # "yeah sup SomePlayer"
    """

    # Response categories
    RESPONSES: dict[str, list[str]] = {
        "greeting": [
            "hey", "hi", "yo", "sup", "hello",
            "hey there", "hi hi", "yo yo", "what's up", "howdy",
        ],
        "afk_excuse": [
            "brb", "afk a sec", "gotta check something", "one min",
            "be right back", "sec", "hold on", "back in a bit",
            "sorry was afk", "yeah im back", "was getting food",
        ],
        "training": [
            "training", "grinding bp", "leveling up",
            "just grinding", "trying to get stronger", "farming bp",
            "working on my build", "training right now",
        ],
        "helpful": [
            "try shadow spar", "leech from stronger players",
            "time chamber is best", "grind mobs on earth",
            "do zenkai training", "transform for more bp",
            "train with a partner", "use meditation for safe gains",
        ],
        "vague": [
            "lol", "nice", "yeah", "ok", "haha",
            "true", "for real", "same", "same here", "mhm",
            "uh huh", "yep", "nah", "maybe", "kinda",
        ],
        "question": [
            "what do you mean?", "why?", "for real?",
            "since when?", "how so?", "what happened?",
        ],
        "compliment": [
            "nice build", "strong af", "youre cracked",
            "damn thats good", "not bad", "pretty good",
        ],
    }

    # Context-specific believable chat messages
    BELIEVABLE_CHATS: dict[str, list[str]] = {
        "training": [
            "this grind is real",
            "almost there...",
            "bp farming time",
            "gotta get stronger",
            "training arc",
            "one more level",
        ],
        "idle": [
            "brb",
            "afk a min",
            "checking something",
            "one sec",
            "back soon",
        ],
        "afk": [
            "sorry was afk",
            "yeah im here",
            "was away",
            "back",
            "whatd i miss",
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
        ],
    }

    # Keywords for message classification
    _KEYWORD_PATTERNS: dict[str, list[str]] = {
        "greeting": ["hi ", "hey ", "hello ", "sup ", "yo ", "what's up", "howdy"],
        "question": ["?", "what", "why", "how", "when", "where", "who"],
        "compliment": ["nice", "good", "strong", "cracked", "pro", "damn"],
        "accusation": ["bot", "afk", "macro", "script", "cheat", "hacker"],
        "training": ["train", "grind", "bp", "level", "strong", "power"],
        "help": ["help", "how do", "how to", "tip", "advice", "what should"],
    }

    def __init__(self) -> None:
        self._response_history: list[dict[str, Any]] = []
        self._consecutive_responses: int = 0
        self._last_response_time: float = 0.0
        self._response_cooldown: float = 5.0

    # -- public API -----------------------------------------------------------

    def generate_response(self, message: str, context: dict[str, Any]) -> str | None:
        """Generate a contextual response to a chat message.

        Analyses the message content and context to select an
        appropriate response category, then picks a random
        response from that category.

        Args:
            message: The chat message text.
            context: Additional context (sender, location, etc.).

        Returns:
            Response text, or None if no response should be sent.
        """
        msg_lower = message.lower()
        sender = context.get("sender", "")

        # Determine response category
        category = self._classify_message(msg_lower)

        # Handle accusations specially
        if category == "accusation":
            return self._generate_accusation_response(msg_lower, sender)

        # Get responses for category
        responses = self.RESPONSES.get(category, self.RESPONSES["vague"])

        # Add sender name occasionally for natural feel
        response = random.choice(responses)
        if random.random() < 0.3 and sender:
            response = f"{response} {sender}"

        self._record_response(message, response, category)
        return response

    def should_respond(self, message: str, sender: str) -> bool:
        """Decide if the bot should respond to a message.

        Limits response rate to avoid appearing overly chatty
        or suspicious. Considers cooldown, consecutive responses,
        and message importance.

        Args:
            message: The chat message text.
            sender: Name of the player who sent the message.

        Returns:
            True if a response should be sent.
        """
        # Always respond to accusations
        msg_lower = message.lower()
        if any(w in msg_lower for w in ("bot", "macro", "script")):
            return True

        # Always respond to name pings
        # (name check is done externally)

        # Check cooldown
        if time.time() - self._last_response_time < self._response_cooldown:
            return False

        # Limit consecutive responses
        if self._consecutive_responses >= 3:
            return False

        # Random factor — don't respond to everything
        base_chance = 0.4
        if "?" in message:
            base_chance = 0.7  # Higher chance for questions

        # Reduce chance if we've been chatty
        base_chance -= self._consecutive_responses * 0.1

        return random.random() < max(0.1, base_chance)

    def generate_believable_chat(self, context: str = "general") -> str | None:
        """Generate a context-appropriate chat message.

        Used for occasional proactive chat messages during AFK.

        Args:
            context: Context type — "training", "idle", "afk", "general".

        Returns:
            Chat message text, or None.
        """
        messages = self.BELIEVABLE_CHATS.get(context, self.BELIEVABLE_CHATS["general"])
        return random.choice(messages) if messages else None

    # -- internal -----------------------------------------------------------

    def _classify_message(self, message: str) -> str:
        """Classify a message into a response category."""
        for category, keywords in self._KEYWORD_PATTERNS.items():
            if any(kw in message for kw in keywords):
                return category
        return "vague"

    def _generate_accusation_response(self, message: str, sender: str) -> str:
        """Generate a response to botting accusations."""
        excuses = [
            "nah just watching netflix while training lol",
            "i have a macro for training, not a bot",
            "my little brother is playing",
            "just grinding while working",
            f"wtf no i'm just focused {sender}",
            "brb getting snacks",
            "was tabbed out for a sec",
            "i use hotkeys so it looks weird",
            "nah im just grinding hard rn",
            f"lol {sender} you think everyone's a bot",
        ]
        return random.choice(excuses)

    def _record_response(self, message: str, response: str, category: str) -> None:
        """Record a response to history."""
        self._response_history.append({
            "message": message,
            "response": response,
            "category": category,
            "timestamp": time.time(),
        })
        self._last_response_time = time.time()
        self._consecutive_responses += 1

        # Trim history
        if len(self._response_history) > 100:
            self._response_history = self._response_history[-50:]

    def __repr__(self) -> str:
        return f"ChatResponder(history={len(self._response_history)}, cooldown_active={time.time() - self._last_response_time < self._response_cooldown})"
