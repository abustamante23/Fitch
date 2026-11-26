"""Resolve stored ``primary_color`` values to canonical ``#RRGGBB`` hex for outfit scoring.

Wardrobe items store ``primary_color`` exactly as the client sent it: the Android app sends
color names ("Blue"), other clients send hex. The scoring engine needs hex, so values are
resolved when they are read; stored values are never rewritten.

Accepted values (see README "Outfit generation"):
- ``#RGB`` and ``#RRGGBB`` in any case, e.g. ``#fff`` or ``#2f6fed``.
- ``RRGGBB`` without ``#`` (six hex digits only), which the scoring engine already accepted
  before names were supported.
- The color names in ``NAMED_COLORS`` and the aliases in ``ALIASES``. Matching ignores case,
  surrounding and repeated whitespace, and treats ``-`` and ``_`` as spaces; the word "grey" is
  read as "gray".

Anything else resolves to ``None``: there is no fuzzy matching, and scoring then uses its
neutral-gray fallback.
"""

import re
from functools import lru_cache
from typing import Optional

# Canonical clothing color names and their hex values.
NAMED_COLORS = {
    # Neutrals
    "black": "#000000",
    "white": "#FFFFFF",
    "off white": "#FAF9F6",
    "ivory": "#FFFFF0",
    "cream": "#FFFDD0",
    "beige": "#F5F5DC",
    "tan": "#D2B48C",
    "camel": "#C19A6B",
    "khaki": "#C3B091",
    "brown": "#8B4513",
    "dark brown": "#5C4033",
    "gray": "#808080",
    "light gray": "#D3D3D3",
    "dark gray": "#404040",
    "charcoal": "#36454F",
    "silver": "#C0C0C0",
    # Blues
    "navy": "#000080",
    "blue": "#0000FF",
    "light blue": "#ADD8E6",
    "sky blue": "#87CEEB",
    "royal blue": "#4169E1",
    "denim": "#1560BD",
    "teal": "#008080",
    "turquoise": "#40E0D0",
    # Greens
    "green": "#008000",
    "dark green": "#006400",
    "olive": "#808000",
    "mint": "#98FF98",
    "lime": "#32CD32",
    # Yellows and oranges
    "yellow": "#FFFF00",
    "mustard": "#FFDB58",
    "gold": "#FFD700",
    "orange": "#FFA500",
    "rust": "#B7410E",
    "coral": "#FF7F50",
    # Reds and pinks
    "red": "#FF0000",
    "burgundy": "#800020",
    "maroon": "#800000",
    "pink": "#FFC0CB",
    "hot pink": "#FF69B4",
    # Purples
    "purple": "#800080",
    "lavender": "#E6E6FA",
}

# Alternative names, after normalization, mapped to a canonical name above. ("Grey" spellings
# need no entry: normalization already reads the word "grey" as "gray".)
ALIASES = {
    "offwhite": "off white",
    "navy blue": "navy",
    "baby blue": "light blue",
    "wine": "burgundy",
    "fuchsia": "hot pink",
}

_HEX6 = re.compile(r"#?([0-9a-fA-F]{6})")
_HEX3 = re.compile(r"#([0-9a-fA-F]{3})")
_SEPARATORS = re.compile(r"[\s_-]+")


def normalize_color_name(value: str) -> str:
    """Lowercase, treat "-" and "_" as spaces, collapse whitespace, and read "grey" as "gray"."""
    words = _SEPARATORS.sub(" ", value.strip().lower()).strip().split(" ")
    return " ".join("gray" if word == "grey" else word for word in words)


@lru_cache(maxsize=1024)
def resolve_color_hex(value: Optional[str]) -> Optional[str]:
    """Return the canonical "#RRGGBB" for a stored color, or None if it isn't recognized."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    match = _HEX6.fullmatch(text)
    if match:
        return "#" + match.group(1).upper()
    match = _HEX3.fullmatch(text)
    if match:
        return "#" + "".join(digit * 2 for digit in match.group(1)).upper()
    name = normalize_color_name(text)
    name = ALIASES.get(name, name)
    return NAMED_COLORS.get(name)
