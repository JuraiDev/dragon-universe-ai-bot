"""
Character Manager — Multi-character management across accounts.

Manages character creation, build optimization, progression tracking,
and skill learning across a pool of accounts. Uses a SQLite database
for persistence and provides strategy-aware character selection.
"""

from __future__ import annotations

import json
import logging
import random
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger: logging.Logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Race and build data
# ---------------------------------------------------------------------------

RACE_STRATEGIES: dict[str, list[str]] = {
    "fast_level": ["Saiyan", "Majin", "Demi-God"],
    "pvp": ["Saiyan", "Alien", "Bio-Android"],
    "tank": ["Frost Lord", "Majin"],
    "ki_spam": ["Majin", "Demi-God", "Shadow Dragon"],
    "balanced": ["Saiyan", "Alien"],
    "grinder": ["Human", "Namekian", "Alien"],
    "boss_killer": ["Saiyan", "Frost Lord", "Shadow Dragon"],
    "farming": ["Majin", "Human", "Bio-Android"],
}

# Optimal stat builds for each strategy (7 stat points to distribute)
# Stats: STR (strength), DUR (durability), FORCE, RES (resistance),
#        SPD (speed), OFF (offense), DEF (defense)
BUILDS: dict[str, dict[str, int]] = {
    "fast_level": {
        "str": 3, "dur": 3, "force": 6, "res": 3,
        "speed": 6, "off": 3, "def": 3,
    },
    "pvp": {
        "str": 6, "dur": 4, "force": 3, "res": 4,
        "speed": 6, "off": 6, "def": 4,
    },
    "tank": {
        "str": 3, "dur": 6, "force": 3, "res": 6,
        "speed": 3, "off": 3, "def": 6,
    },
    "ki_spam": {
        "str": 2, "dur": 3, "force": 6, "res": 4,
        "speed": 5, "off": 6, "def": 3,
    },
    "balanced": {
        "str": 4, "dur": 4, "force": 4, "res": 4,
        "speed": 4, "off": 4, "def": 4,
    },
    "grinder": {
        "str": 5, "dur": 5, "force": 3, "res": 5,
        "speed": 4, "off": 4, "def": 3,
    },
    "boss_killer": {
        "str": 6, "dur": 4, "force": 5, "res": 3,
        "speed": 4, "off": 6, "def": 3,
    },
    "farming": {
        "str": 4, "dur": 4, "force": 4, "res": 4,
        "speed": 5, "off": 5, "def": 3,
    },
}

# Race-specific stat modifiers (additive)
RACE_MODIFIERS: dict[str, dict[str, int]] = {
    "Saiyan": {"str": 1, "speed": 1, "force": 0, "dur": -1},
    "Majin": {"dur": 1, "res": 1, "force": 1, "speed": -1},
    "Frost Lord": {"res": 2, "def": 1, "speed": 0, "str": -1},
    "Human": {"str": 0, "dur": 0, "speed": 0, "force": 0, "off": 1},
    "Alien": {"speed": 1, "off": 1, "force": 0, "res": -1},
    "Bio-Android": {"force": 1, "res": 1, "str": 0, "dur": -1},
    "Shadow Dragon": {"force": 2, "str": 0, "dur": -1, "def": -1},
    "Namekian": {"dur": 1, "res": 1, "def": 1, "speed": -1},
    "Demi-God": {"force": 1, "res": 1, "def": 1, "str": -1},
}

# All valid races
ALL_RACES: list[str] = [
    "Saiyan", "Human", "Alien", "Majin", "Frost Lord",
    "Bio-Android", "Shadow Dragon", "Namekian", "Demi-God",
    "Android", "Half-Saiyan", "Dragon",
]

# All valid builds
ALL_BUILDS: list[str] = list(BUILDS.keys())


# ---------------------------------------------------------------------------
# Character dataclass
# ---------------------------------------------------------------------------


@dataclass
class Character:
    """Represents a game character with stats and progression."""

    char_id: str
    account: str
    name: str
    race: str
    build_type: str
    stats: dict[str, int] = field(default_factory=dict)
    skills: list[str] = field(default_factory=list)
    power_level: int = 0
    tier: str = "F"
    level: int = 1
    experience: int = 0
    status: str = "active"
    strategy: str = "balanced"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dictionary."""
        return {
            "char_id": self.char_id,
            "account": self.account,
            "name": self.name,
            "race": self.race,
            "build_type": self.build_type,
            "stats": self.stats,
            "skills": self.skills,
            "power_level": self.power_level,
            "tier": self.tier,
            "level": self.level,
            "experience": self.experience,
            "status": self.status,
            "strategy": self.strategy,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Character":
        """Deserialize from a dictionary."""
        return cls(
            char_id=data["char_id"],
            account=data["account"],
            name=data["name"],
            race=data["race"],
            build_type=data["build_type"],
            stats=data.get("stats", {}),
            skills=data.get("skills", []),
            power_level=data.get("power_level", 0),
            tier=data.get("tier", "F"),
            level=data.get("level", 1),
            experience=data.get("experience", 0),
            status=data.get("status", "active"),
            strategy=data.get("strategy", "balanced"),
            created_at=data.get("created_at", time.time()),
            updated_at=data.get("updated_at", time.time()),
            metadata=data.get("metadata", {}),
        )


# ---------------------------------------------------------------------------
# CharacterManager
# ---------------------------------------------------------------------------


class CharacterManager:
    """Manage multiple characters across accounts.

    Provides character creation, build optimization, progression tracking,
    and strategy-aware character selection from a SQLite database.

    Attributes:
        db_path: Path to the SQLite database file.
        _lock: Thread-level lock for safe concurrent access.
    """

    _SCHEMA: str = """
        CREATE TABLE IF NOT EXISTS characters (
            char_id TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            name TEXT NOT NULL,
            race TEXT NOT NULL,
            build_type TEXT DEFAULT 'balanced',
            stats TEXT,  -- JSON dict
            skills TEXT,  -- JSON list
            power_level INTEGER DEFAULT 0,
            tier TEXT DEFAULT 'F',
            level INTEGER DEFAULT 1,
            experience INTEGER DEFAULT 0,
            status TEXT DEFAULT 'active',
            strategy TEXT DEFAULT 'balanced',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            metadata TEXT  -- JSON dict
        );
        CREATE INDEX IF NOT EXISTS idx_account ON characters(account);
        CREATE INDEX IF NOT EXISTS idx_status ON characters(status);
        CREATE INDEX IF NOT EXISTS idx_strategy ON characters(strategy);
        CREATE INDEX IF NOT EXISTS idx_tier ON characters(tier);
    """

    def __init__(self, db_path: str = "data/characters.db") -> None:
        """Initialize the CharacterManager.

        Args:
            db_path: Path to the SQLite database.
        """
        self.db_path: str = db_path
        self._lock: threading.RLock = threading.RLock()

        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        """Open a SQLite connection with row factory."""
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """Create character tables if they do not exist."""
        with self._get_conn() as conn:
            conn.executescript(self._SCHEMA)

    def _generate_char_id(self, account: str, name: str) -> str:
        """Generate a unique character ID."""
        import hashlib

        data = f"{account}:{name}:{time.time()}"
        return hashlib.sha256(data.encode()).hexdigest()[:16]

    def _row_to_character(self, row: sqlite3.Row) -> Character:
        """Convert a database row to a Character dataclass."""
        return Character(
            char_id=row["char_id"],
            account=row["account"],
            name=row["name"],
            race=row["race"],
            build_type=row["build_type"],
            stats=json.loads(row["stats"]) if row["stats"] else {},
            skills=json.loads(row["skills"]) if row["skills"] else [],
            power_level=row["power_level"],
            tier=row["tier"],
            level=row["level"],
            experience=row["experience"],
            status=row["status"],
            strategy=row["strategy"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            metadata=json.loads(row["metadata"]) if row["metadata"] else {},
        )

    # -- Core CRUD ----------------------------------------------------------

    def create_character(
        self,
        account: str,
        name: Optional[str] = None,
        race: Optional[str] = None,
        build: str = "balanced",
        strategy: str = "balanced",
    ) -> dict[str, Any]:
        """Create a new character on an account with optimal settings.

        Args:
            account: The account username to create the character on.
            name: Character name. If None, auto-generated.
            race: Character race. If None, selected by strategy.
            build: Build type key (e.g., 'fast_level', 'pvp', 'tank').
            strategy: Overall strategy for character selection.

        Returns:
            Dict with character details.
        """
        from account_manager.name_generator import NameGenerator

        # Select race if not provided
        if race is None:
            race = self.select_race(strategy)

        # Generate name if not provided
        if name is None:
            ng = NameGenerator()
            name = ng.generate_name_for_race(race)

        # Select and apply build
        build_stats = self.select_build(race, build)
        char_id = self._generate_char_id(account, name)
        now = time.time()

        with self._get_conn() as conn:
            conn.execute(
                """
                INSERT INTO characters
                    (char_id, account, name, race, build_type, stats,
                     skills, power_level, tier, level, experience,
                     status, strategy, created_at, updated_at, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    char_id, account, name, race, build,
                    json.dumps(build_stats),
                    json.dumps([]),
                    0, "F", 1, 0,
                    "active", strategy, now, now,
                    json.dumps({"build": build}),
                ),
            )

        logger.info(
            "Created character '%s' (%s) on account '%s' with %s build",
            name, race, account, build,
        )
        return {
            "char_id": char_id,
            "account": account,
            "name": name,
            "race": race,
            "build": build,
            "stats": build_stats,
            "strategy": strategy,
        }

    def select_race(self, strategy: str = "optimal") -> str:
        """Select the best race for a given strategy.

        Args:
            strategy: Strategy name (e.g., 'fast_level', 'pvp', 'tank').

        Returns:
            The selected race name.
        """
        if strategy == "optimal":
            strategy = random.choice(list(RACE_STRATEGIES.keys()))

        available = RACE_STRATEGIES.get(strategy, ["Saiyan", "Human"])
        return random.choice(available)

    def select_build(self, race: str, strategy: str) -> dict[str, int]:
        """Select optimal stat build for a race + strategy combination.

        Args:
            race: The character race.
            strategy: Build strategy key.

        Returns:
            Dict of stat names to values.
        """
        base_build = BUILDS.get(strategy, BUILDS["balanced"]).copy()
        modifiers = RACE_MODIFIERS.get(race, {})

        # Apply race modifiers
        for stat, mod in modifiers.items():
            if stat in base_build:
                base_build[stat] = max(1, base_build[stat] + mod)

        return base_build

    def get_character(self, char_id: str) -> Optional[dict[str, Any]]:
        """Get a character by ID.

        Args:
            char_id: The character's unique ID.

        Returns:
            Character dict, or None if not found.
        """
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM characters WHERE char_id = ?", (char_id,)
            ).fetchone()

        if row is None:
            return None
        return self._row_to_character(row).to_dict()

    def list_characters(
        self,
        account: Optional[str] = None,
        active_only: bool = True,
    ) -> list[dict[str, Any]]:
        """List characters with optional filtering.

        Args:
            account: Filter by account username.
            active_only: Exclude inactive/archived characters.

        Returns:
            List of character dicts.
        """
        query = "SELECT * FROM characters WHERE 1=1"
        params: list[str] = []

        if account:
            query += " AND account = ?"
            params.append(account)
        if active_only:
            query += " AND status = 'active'"

        query += " ORDER BY power_level DESC"

        with self._get_conn() as conn:
            rows = conn.execute(query, params).fetchall()

        return [self._row_to_character(row).to_dict() for row in rows]

    def get_character_for_strategy(
        self, strategy: str
    ) -> Optional[dict[str, Any]]:
        """Get the best character for a given strategy.

        Prefers characters whose race matches the strategy's optimal
        races and who have the highest power level.

        Args:
            strategy: Strategy name.

        Returns:
            Best matching character dict, or None.
        """
        optimal_races = RACE_STRATEGIES.get(strategy, [])

        with self._get_conn() as conn:
            # First try: exact race match + active
            if optimal_races:
                placeholders = ",".join("?" for _ in optimal_races)
                row = conn.execute(
                    f"""
                    SELECT * FROM characters
                    WHERE race IN ({placeholders})
                      AND status = 'active'
                    ORDER BY power_level DESC, level DESC
                    LIMIT 1
                    """,
                    optimal_races,
                ).fetchone()
                if row:
                    return self._row_to_character(row).to_dict()

            # Fallback: any active character, highest power
            row = conn.execute(
                """
                SELECT * FROM characters
                WHERE status = 'active'
                ORDER BY power_level DESC, level DESC
                LIMIT 1
                """,
            ).fetchone()

        return self._row_to_character(row).to_dict() if row else None

    # -- Progression tracking -----------------------------------------------

    def update_progression(
        self, char_id: str, data: dict[str, Any]
    ) -> None:
        """Update character stats after training or events.

        Args:
            char_id: The character to update.
            data: Dict with fields to update (power_level, tier,
                  level, experience, stats).
        """
        now = time.time()
        fields: list[str] = []
        params: list[Any] = []

        if "power_level" in data:
            fields.append("power_level = ?")
            params.append(data["power_level"])
        if "tier" in data:
            fields.append("tier = ?")
            params.append(data["tier"])
        if "level" in data:
            fields.append("level = ?")
            params.append(data["level"])
        if "experience" in data:
            fields.append("experience = ?")
            params.append(data["experience"])
        if "stats" in data:
            fields.append("stats = ?")
            params.append(json.dumps(data["stats"]))
        if "status" in data:
            fields.append("status = ?")
            params.append(data["status"])

        fields.append("updated_at = ?")
        params.append(now)
        params.append(char_id)

        with self._get_conn() as conn:
            conn.execute(
                f"UPDATE characters SET {', '.join(fields)} WHERE char_id = ?",
                params,
            )

        logger.debug("Updated progression for character '%s'", char_id)

    def track_skill_learning(self, char_id: str, skill: str) -> None:
        """Record that a character has learned a skill.

        Args:
            char_id: The character ID.
            skill: Name of the learned skill.
        """
        char = self.get_character(char_id)
        if char is None:
            logger.warning("Character '%s' not found for skill tracking", char_id)
            return

        skills: list[str] = list(char.get("skills", []))
        if skill not in skills:
            skills.append(skill)

        now = time.time()
        with self._get_conn() as conn:
            conn.execute(
                """
                UPDATE characters
                SET skills = ?, updated_at = ?
                WHERE char_id = ?
                """,
                (json.dumps(skills), now, char_id),
            )

        logger.info("Character '%s' learned skill '%s'", char_id, skill)

    def get_optimal_character(
        self, criteria: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        """Find the best character matching given criteria.

        Args:
            criteria: Dict with optional keys:
                - race: Required race
                - min_power_level: Minimum power level
                - min_level: Minimum level
                - strategy: Preferred strategy
                - build_type: Required build type

        Returns:
            Best matching character dict, or None.
        """
        conditions: list[str] = ["status = 'active'"]
        params: list[Any] = []

        if "race" in criteria:
            conditions.append("race = ?")
            params.append(criteria["race"])
        if "min_power_level" in criteria:
            conditions.append("power_level >= ?")
            params.append(criteria["min_power_level"])
        if "min_level" in criteria:
            conditions.append("level >= ?")
            params.append(criteria["min_level"])
        if "strategy" in criteria:
            conditions.append("strategy = ?")
            params.append(criteria["strategy"])
        if "build_type" in criteria:
            conditions.append("build_type = ?")
            params.append(criteria["build_type"])

        where_clause = " AND ".join(conditions)

        with self._get_conn() as conn:
            row = conn.execute(
                f"""
                SELECT * FROM characters
                WHERE {where_clause}
                ORDER BY power_level DESC, level DESC
                LIMIT 1
                """,
                params,
            ).fetchone()

        return self._row_to_character(row).to_dict() if row else None

    def get_stats(self) -> dict[str, Any]:
        """Get aggregate statistics for the character pool.

        Returns:
            Dict with total, by_race, by_tier, average_power_level, etc.
        """
        with self._get_conn() as conn:
            total = conn.execute(
                "SELECT COUNT(*) FROM characters"
            ).fetchone()[0]
            active = conn.execute(
                "SELECT COUNT(*) FROM characters WHERE status = 'active'"
            ).fetchone()[0]
            avg_power = conn.execute(
                "SELECT AVG(power_level) FROM characters"
            ).fetchone()[0] or 0
            avg_level = conn.execute(
                "SELECT AVG(level) FROM characters"
            ).fetchone()[0] or 0

            # By race
            race_rows = conn.execute(
                """
                SELECT race, COUNT(*) as count
                FROM characters GROUP BY race
                """,
            ).fetchall()

            # By tier
            tier_rows = conn.execute(
                """
                SELECT tier, COUNT(*) as count
                FROM characters GROUP BY tier
                ORDER BY tier
                """,
            ).fetchall()

        return {
            "total": total,
            "active": active,
            "inactive": total - active,
            "average_power_level": round(avg_power, 1),
            "average_level": round(avg_level, 1),
            "by_race": {row["race"]: row["count"] for row in race_rows},
            "by_tier": {row["tier"]: row["count"] for row in tier_rows},
        }

    def archive_character(self, char_id: str) -> None:
        """Archive a character (mark as inactive).

        Args:
            char_id: The character to archive.
        """
        now = time.time()
        with self._get_conn() as conn:
            conn.execute(
                """
                UPDATE characters
                SET status = 'archived', updated_at = ?
                WHERE char_id = ?
                """,
                (now, char_id),
            )
        logger.info("Archived character '%s'", char_id)

    def delete_character(self, char_id: str) -> None:
        """Permanently delete a character.

        Args:
            char_id: The character to delete.
        """
        with self._get_conn() as conn:
            conn.execute("DELETE FROM characters WHERE char_id = ?", (char_id,))
        logger.info("Deleted character '%s'", char_id)

    def import_characters(self, data: list[dict[str, Any]]) -> int:
        """Bulk import characters from a list of dicts.

        Args:
            data: List of character dicts.

        Returns:
            Number of characters imported.
        """
        imported = 0
        for char_data in data:
            try:
                self.create_character(
                    account=char_data["account"],
                    name=char_data.get("name"),
                    race=char_data.get("race"),
                    build=char_data.get("build_type", "balanced"),
                    strategy=char_data.get("strategy", "balanced"),
                )
                imported += 1
            except Exception as exc:
                logger.warning("Failed to import character: %s", exc)

        return imported

    def export_characters(self) -> list[dict[str, Any]]:
        """Export all characters as a list of dicts.

        Returns:
            List of all character dicts.
        """
        return self.list_characters(active_only=False)


# ---------------------------------------------------------------------------
# CharacterFactory
# ---------------------------------------------------------------------------


class CharacterFactory:
    """Automate character creation with optimal builds.

    Provides one-shot character creation that selects the best race,
    generates an appropriate name, applies the optimal stat build,
    and returns a fully configured character.
    """

    def __init__(self, character_manager: CharacterManager) -> None:
        """Initialize the factory.

        Args:
            character_manager: The CharacterManager to use for persistence.
        """
        self.cm: CharacterManager = character_manager

    def create_optimal_character(
        self, account: str, strategy: str = "fast_level"
    ) -> dict[str, Any]:
        """Create a character optimized for a given strategy.

        Execution steps:
        1. Select the best race for the strategy.
        2. Generate a race-appropriate name.
        3. Select the optimal stat build.
        4. Create the character via the CharacterManager.

        Args:
            account: The account to create the character on.
            strategy: Strategy key (e.g., 'fast_level', 'pvp', 'tank').

        Returns:
            Dict with the created character's details.
        """
        from account_manager.name_generator import NameGenerator

        logger.info(
            "Creating optimal character for strategy '%s' on '%s'",
            strategy, account,
        )

        # Step 1: Select best race
        race = self.cm.select_race(strategy)
        logger.debug("Selected race: %s", race)

        # Step 2: Generate fitting name
        ng = NameGenerator()
        name = ng.generate_name_for_race(race)
        logger.debug("Generated name: %s", name)

        # Step 3: Select optimal build
        build_stats = self.cm.select_build(race, strategy)
        logger.debug("Selected build: %s", build_stats)

        # Step 4: Create character
        result = self.cm.create_character(
            account=account,
            name=name,
            race=race,
            build=strategy,
            strategy=strategy,
        )

        logger.info(
            "Optimal character created: '%s' (%s, %s) for %s strategy",
            name, race, strategy, strategy,
        )
        return result

    def create_team(
        self,
        account: str,
        strategies: list[str],
    ) -> list[dict[str, Any]]:
        """Create a team of characters with complementary strategies.

        Args:
            account: The account to create characters on.
            strategies: List of strategy keys for each team member.

        Returns:
            List of created character dicts.
        """
        team: list[dict[str, Any]] = []
        for strategy in strategies:
            char = self.create_optimal_character(account, strategy)
            team.append(char)

        logger.info(
            "Created team of %d characters on '%s'", len(team), account
        )
        return team

    def reroll_character(
        self, char_id: str, keep_race: bool = False
    ) -> Optional[dict[str, Any]]:
        """Delete and recreate a character with new stats.

        Args:
            char_id: The character to reroll.
            keep_race: If True, keep the same race.

        Returns:
            The new character dict, or None if original not found.
        """
        old_char = self.cm.get_character(char_id)
        if old_char is None:
            return None

        account = old_char["account"]
        race = old_char["race"] if keep_race else None
        strategy = old_char.get("strategy", "balanced")

        # Delete old character
        self.cm.delete_character(char_id)

        # Create new one
        return self.create_optimal_character(account, strategy)


# ---------------------------------------------------------------------------
# Tier calculation utility
# ---------------------------------------------------------------------------


def calculate_tier(power_level: int) -> str:
    """Calculate the tier letter for a given power level.

    Args:
        power_level: The character's power level / battle power.

    Returns:
        Tier letter string (F, E, D, C, B, A, S, SS, X).
    """
    if power_level < 1000:
        return "F"
    elif power_level < 5000:
        return "E"
    elif power_level < 20000:
        return "D"
    elif power_level < 50000:
        return "C"
    elif power_level < 100000:
        return "B"
    elif power_level < 500000:
        return "A"
    elif power_level < 1000000:
        return "S"
    elif power_level < 10000000:
        return "SS"
    else:
        return "X"


def calculate_level(experience: int) -> int:
    """Calculate character level from experience points.

    Uses an exponential curve where each level requires more XP.

    Args:
        experience: Total experience points.

    Returns:
        Computed character level.
    """
    if experience <= 0:
        return 1
    import math

    # Level = floor(sqrt(xp / 100)) + 1
    return min(5000, int(math.sqrt(experience / 100)) + 1)


def xp_for_next_level(current_level: int) -> int:
    """Calculate XP needed to reach the next level.

    Args:
        current_level: Current character level.

    Returns:
        Experience points needed.
    """
    return ((current_level + 1) ** 2) * 100
