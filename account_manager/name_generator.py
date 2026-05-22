"""
Name Generator — Dragon Ball themed username generation.

Produces lore-appropriate names for each race that blend into the game's
community. Names are generated from thematic word pools with deterministic
randomness and collision avoidance via suffix rotation.
"""

from __future__ import annotations

import logging
import random
import secrets
import string
from typing import Optional

logger: logging.Logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Word pools for each race naming convention
# ---------------------------------------------------------------------------

# Saiyan names are vegetable puns
_SAIYAN_PREFIXES: list[str] = [
    "Kaka", "Vege", "Raddi", "Bro", "Para", "Bard", "Nappa",
    "Tar", "Kale", "Cauli", "Cab", "Gine", "Sel", "Onio",
    "Tsu", "Shal", "Beet", "Pin", "Leek", "Roma", "Lett",
    "Aru", "Tato", "Pum", "Col", "Mang", "Pepp", "Cilan",
    "Fenn", "Sora", "Tur", "Orac", "Musta", "Cress", "Dillo",
    "Gar", "Chard", "Endi", "Radic", "Scall", "Taro", "Yam",
]

_SAIYAN_SUFFIXES: list[str] = [
    "rot", "ta", "tz", "ly", "gus", "ock", "a", "ble",
    "le", "flower", "ba", "co", "ri", "to", "na",
    "geta", "lot", "nip", "chi", "na", "go", "han",
    "ila", "per", "tra", "zio", "by", "do", "ko",
]

# Majin names: Bibidi/Babidi/Buu theme with candy/sweet references
_MAJIN_PREFIXES: list[str] = [
    "Bib", "Bab", "Bu", "Dab", "Evi", "Maj", "Boo", "KID",
    "Fat", "Super", "Evi", "Pur", "Tox", "Slim", "Goo",
    "Crea", "Absor", "Inno", "Ka", "Da", "Me", "Mi",
    "Uub", "Migh", "De", "Lu", "Bu", "Pa", "Choco",
]

_MAJIN_SUFFIXES: list[str] = [
    "idi", "idi", "u", "ura", "in", "o", "zu", "ble",
    "buu", "uu", "uu", "bble", "ckle", "ddle", "ffle",
    "m", "n", "p", "ng", "t", "v", "w",
]

# Frieza race: cold-themed names
_FRIEZA_PREFIXES: list[str] = [
    "Fros", "Chil", "I", "Co", "Fri", "Kra", "Gla",
    "Bli", "Sno", "Bliz", "Hail", "Sleet", "Ice", "Fros",
    "Ark", "Cryo", "Polar", "Win", "Fro", "Cool",
    "King", "Emper", "Lord", "Arc", "Niv", "Gel",
]

_FRIEZA_SUFFIXES: list[str] = [
    "st", "l", "cer", "ld", "eza", "z", "cier",
    "zzard", "ter", "zar", "d", "r", "t",
    "o", "us", "id", "ire", "a", "or",
]

# Human names: normal-sounding with martial arts flair
_HUMAN_FIRST: list[str] = [
    "Goku", "Krillin", "Tien", "Yamcha", "Chiaotzu", "Roshi",
    "Gohan", "Goten", "Trunks", "Pan", "Uub", "Hercule",
    "Videl", "Bulma", "Chi", "Lauch", "Puar", "Oolong",
    "Master", "Jackie", "Ox", "King", "Sharpner", "Erasa",
    "Marc", "Tom", "Ken", "Ryu", "Hiro", "Tak", "Shin",
    "Jun", "Kai", "Ren", "Aki", "Daigo", "Koji", "Tatsu",
    "Marron", "Eighter", "Nam", "Bora", "Upa", "Android",
]

_HUMAN_LAST: list[str] = [
    "Son", "Brief", "Tao", "Roshi", "Chun", "Satan",
    "Muscle", "Kai", "Shin", "North", "South", "East", "West",
    "Grand", "Elder", "Supreme", "King", "Prince",
    "Fighter", "Warrior", "Sage", "Monk", "Crane",
    "Turtle", "Wolf", "Bear", "Tiger", "Dragon",
]

# Alien / misc race names
_ALIEN_PREFIXES: list[str] = [
    "Zar", "Gin", "Pui", "Dod", "Zar", "Gul", "Reco",
    "Bur", "Jeic", "Giny", "App", "Cap", "Buj",
    "Tap", "Pika", "Maju", "Janem", "Hirude",
    "Boj", "Cool", "Slug", "Tur", "Lord",
]

_ALIEN_SUFFIXES: list[str] = [
    "gon", "yu", "pui", "oria", "bon", "do", "me",
    "ter", "le", "ne", "ba", "tain", "in", "ack",
    "ock", "ar", "an", "or", "as", "ik", "un",
]

# Bio-Android naming: genetic/tech themed
_BIO_PREFIXES: list[str] = [
    "Cell", "Perf", "Semi", "Imperf", "Larv", "Cicad",
    "Gen", "Bio", "Synth", "Clon", "Mut", "Hybr",
    "DNA", "Helix", "Nucle", "Chrom", "Prote", "Enz",
    "Vira", "Bacte", "Patho", "Toxi", "Meta",
]

_BIO_SUFFIXES: list[str] = [
    " Jr", " Jr", " Jr", "", "", "", " Jr",
    "oid", "ling", "mate", "ant", "id",
    "x", "z", "on", "a", "us", "um",
]

# Shadow Dragon names: dragon ball corruption themed
_SHADOW_PREFIXES: list[str] = [
    "Syn", "Omega", "Nuova", "Eis", "Rage", "Oceanus",
    "Haze", "Natur", "Thorn", "Dark", "Crim", "Shadow",
    "Venom", "Toxic", "Blaze", "Frost", "Storm",
]

_SHADOW_SUFFIXES: list[str] = [
    " Shenron", "ron", "va", " Shenron", " Shenron",
    "g", "x", "drake", "wyrm", "fang", "claw",
    "scale", "wing", "tail", "horn", "fire",
]

# Namekian names: instrument/slug themed
_NAMEK_PREFIXES: list[str] = [
    "Picco", "Kami", "Nail", "Dende", "Guru", "Slug",
    "Lord", "Carg", "Mool", "Tsum", "Nev", "Esca",
    "Pirina", "Saon", "Namek", "Porunga", "Moori",
    "Tsun", "Katas", "Nail", "Cargo",
]

_NAMEK_SUFFIXES: list[str] = [
    "lo", "", "", "", "a", "", "o", "i",
    "iano", "olo", "et", "one", "ar", "ello",
    "ung", "unga", "ori", "uku", "asan",
]

_RACE_MAP: dict[str, tuple[list[str], list[str]]] = {
    "saiyan": (_SAIYAN_PREFIXES, _SAIYAN_SUFFIXES),
    "majin": (_MAJIN_PREFIXES, _MAJIN_SUFFIXES),
    "frieza": (_FRIEZA_PREFIXES, _FRIEZA_SUFFIXES),
    "human": (_HUMAN_FIRST, _HUMAN_LAST),
    "alien": (_ALIEN_PREFIXES, _ALIEN_SUFFIXES),
    "bio-android": (_BIO_PREFIXES, _BIO_SUFFIXES),
    "shadow_dragon": (_SHADOW_PREFIXES, _SHADOW_SUFFIXES),
    "namekian": (_NAMEK_PREFIXES, _NAMEK_SUFFIXES),
}

# Valid race identifiers (normalized)
_RACE_ALIASES: dict[str, str] = {
    "saiyan": "saiyan",
    "ssj": "saiyan",
    "super saiyan": "saiyan",
    "majin": "majin",
    "buu": "majin",
    "frieza": "frieza",
    "frost": "frieza",
    "frost lord": "frieza",
    "icer": "frieza",
    "human": "human",
    "earthling": "human",
    "alien": "alien",
    "bio-android": "bio-android",
    "bio": "bio-android",
    "android": "bio-android",
    "shadow dragon": "shadow_dragon",
    "shadow": "shadow_dragon",
    "demi-god": "namekian",
    "demigod": "namekian",
    "namekian": "namekian",
    "namek": "namekian",
}


class NameGenerator:
    """Generate Dragon Ball themed names that look legitimate.

    Provides race-appropriate name generation using thematic word pools.
    Names are designed to blend into the DU community naturally.

    Example:
        >>> ng = NameGenerator()
        >>> ng.generate_saiyan_name()
        'Kakarot'
        >>> ng.generate_username()
        'FrostWeaver_42'
    """

    def __init__(self, seed: Optional[int] = None) -> None:
        """Initialize the name generator.

        Args:
            seed: Optional random seed for reproducible name generation.
        """
        self._rng: random.Random = random.Random(seed)
        self._used_names: set[str] = set()

    # -- Race-specific generators -------------------------------------------

    def generate_saiyan_name(self) -> str:
        """Generate a Saiyan name (vegetable pun).

        Saiyan naming follows the Toriyama vegetable convention:
        Kakarot (carrot), Vegeta (vegetable), Raditz (radish), etc.

        Returns:
            A lore-appropriate Saiyan name string.
        """
        prefix = self._rng.choice(_SAIYAN_PREFIXES)
        suffix = self._rng.choice(_SAIYAN_SUFFIXES)
        name = f"{prefix}{suffix}"
        # Occasionally add a number suffix for variety (like Nappa's elites)
        if self._rng.random() < 0.15:
            name += f"{self._rng.randint(1, 99)}"
        return name

    def generate_majin_name(self) -> str:
        """Generate a Majin name (Bibidi/Babidi/Buu theme).

        Returns:
            A Majin-themed name string.
        """
        prefix = self._rng.choice(_MAJIN_PREFIXES)
        suffix = self._rng.choice(_MAJIN_SUFFIXES)
        name = f"{prefix}{suffix}"
        # Majin names often have repetition
        if self._rng.random() < 0.2 and len(name) < 8:
            name = name + name[-2:] if len(name) >= 2 else name + name
        return name

    def generate_frieza_name(self) -> str:
        """Generate a Frieza race name (cold-themed).

        Frieza race names follow cold/refrigeration themes:
        Frost, Chilled, Cooler, King Cold, etc.

        Returns:
            A cold-themed Frieza race name.
        """
        style = self._rng.choice(["simple", "compound", "title"])
        if style == "simple":
            prefix = self._rng.choice(_FRIEZA_PREFIXES)
            suffix = self._rng.choice(_FRIEZA_SUFFIXES)
            return f"{prefix}{suffix}"
        elif style == "compound":
            p1 = self._rng.choice(_FRIEZA_PREFIXES)
            p2 = self._rng.choice(_FRIEZA_PREFIXES)
            while p2 == p1:
                p2 = self._rng.choice(_FRIEZA_PREFIXES)
            return f"{p1}{p2}"
        else:  # title
            titles = ["Lord", "Emperor", "King", "Prince", "Duke"]
            prefix = self._rng.choice(_FRIEZA_PREFIXES)
            return f"{self._rng.choice(titles)} {prefix}"

    def generate_human_name(self) -> str:
        """Generate a human name with Dragon Ball flair.

        Returns:
            A human-sounding name, optionally with title.
        """
        style = self._rng.choice(["first_only", "full_name", "title"])
        first = self._rng.choice(_HUMAN_FIRST)

        if style == "first_only":
            return first
        elif style == "full_name":
            last = self._rng.choice(_HUMAN_LAST)
            return f"{first} {last}"
        else:
            titles = ["Master", "Sensei", "Sage", "Chief", "Captain"]
            return f"{self._rng.choice(titles)} {first}"

    def generate_alien_name(self) -> str:
        """Generate an Alien race name.

        Returns:
            An alien-sounding name.
        """
        prefix = self._rng.choice(_ALIEN_PREFIXES)
        suffix = self._rng.choice(_ALIEN_SUFFIXES)
        return f"{prefix}{suffix}"

    def generate_bio_android_name(self) -> str:
        """Generate a Bio-Android name.

        Returns:
            A bio-android themed name.
        """
        prefix = self._rng.choice(_BIO_PREFIXES)
        suffix = self._rng.choice(_BIO_SUFFIXES)
        return f"{prefix}{suffix}"

    def generate_shadow_dragon_name(self) -> str:
        """Generate a Shadow Dragon name.

        Returns:
            A Shadow Dragon themed name.
        """
        prefix = self._rng.choice(_SHADOW_PREFIXES)
        suffix = self._rng.choice(_SHADOW_SUFFIXES)
        return f"{prefix}{suffix}"

    def generate_namekian_name(self) -> str:
        """Generate a Namekian name.

        Returns:
            A Namekian themed name.
        """
        prefix = self._rng.choice(_NAMEK_PREFIXES)
        suffix = self._rng.choice(_NAMEK_SUFFIXES)
        return f"{prefix}{suffix}"

    # -- Generic generators -------------------------------------------------

    def generate_name_for_race(self, race: str) -> str:
        """Generate a race-appropriate name.

        Args:
            race: Race identifier (e.g., 'saiyan', 'majin', 'human').

        Returns:
            A name appropriate for the specified race.

        Raises:
            ValueError: If the race identifier is not recognized.
        """
        normalized = race.lower().strip()
        race_key = _RACE_ALIASES.get(normalized, normalized)

        method_map: dict[str, callable] = {  # type: ignore[type-arg]
            "saiyan": self.generate_saiyan_name,
            "majin": self.generate_majin_name,
            "frieza": self.generate_frieza_name,
            "human": self.generate_human_name,
            "alien": self.generate_alien_name,
            "bio-android": self.generate_bio_android_name,
            "shadow_dragon": self.generate_shadow_dragon_name,
            "namekian": self.generate_namekian_name,
        }

        if race_key not in method_map:
            raise ValueError(
                f"Unknown race '{race}'. "
                f"Known races: {list(method_map.keys())}"
            )

        return method_map[race_key]()

    def generate_username(self, base: Optional[str] = None) -> str:
        """Generate a unique username with optional base and random suffix.

        Produces a game-appropriate username that looks natural.
        If *base* is provided, it is used as the prefix with a random
        suffix appended. Otherwise a fully random name is generated.

        Args:
            base: Optional base string for the username.

        Returns:
            A unique username string.
        """
        if base:
            prefix = base
        else:
            # Pick a random race and generate a name
            race = self._rng.choice(list(_RACE_MAP.keys()))
            prefix = self.generate_name_for_race(race)

        # Clean the prefix: remove spaces, keep alphanumeric
        prefix = "".join(c for c in prefix if c.isalnum())

        if not prefix:
            prefix = "Player"

        # Add suffix strategy
        suffix_style = self._rng.choice(["number", "short_tag", "none"])
        if suffix_style == "number":
            suffix = f"{self._rng.randint(1, 999):03d}"
            username = f"{prefix}{suffix}"
        elif suffix_style == "short_tag":
            tags = ["DB", "Z", "GT", "SSJ", "Majin", "FZ", "Hero", "XD"]
            tag = self._rng.choice(tags)
            sep = self._rng.choice(["", "_", "x"])
            username = f"{prefix}{sep}{tag}"
        else:
            username = prefix

        # Track and deduplicate
        if username in self._used_names:
            username = f"{prefix}{self._rng.randint(1, 9999):04d}"

        self._used_names.add(username)
        return username

    def generate_unique_usernames(
        self, count: int, race: Optional[str] = None
    ) -> list[str]:
        """Generate multiple unique usernames.

        Args:
            count: Number of usernames to generate.
            race: If specified, restrict to this race's naming theme.

        Returns:
            List of unique username strings.
        """
        names: list[str] = []
        for _ in range(count):
            if race:
                base = self.generate_name_for_race(race)
                name = self.generate_username(base=base)
            else:
                name = self.generate_username()
            names.append(name)
        return names

    @staticmethod
    def is_valid_username(name: str, max_length: int = 20) -> bool:
        """Check if a username meets game naming requirements.

        Args:
            name: The username to validate.
            max_length: Maximum allowed length.

        Returns:
            True if the username is valid.
        """
        if not name:
            return False
        if len(name) > max_length:
            return False
        # Most games allow alphanumeric + underscore
        allowed = set(string.ascii_letters + string.digits + "_-")
        return all(c in allowed for c in name)

    @staticmethod
    def normalize_username(name: str) -> str:
        """Normalize a username for consistent storage.

        Removes leading/trailing whitespace and converts to
        a standard format.

        Args:
            name: The raw username.

        Returns:
            Normalized username string.
        """
        return name.strip()
