"""
Outfit generation engine with deterministic scoring.
"""
import heapq
from types import SimpleNamespace

from .scoring import score_outfit

# Outfits are always one TOP, one BOTTOM and one SHOES item. OUTERWEAR is a valid wardrobe
# category but is not part of generation.
GENERATED_CATEGORIES = ("TOP", "BOTTOM", "SHOES")
MAX_RECOMMENDATIONS = 10
# Used for scoring when a legacy row has no formality (the column allows NULL); same as the
# column and request defaults. The stored value is not changed.
DEFAULT_FORMALITY = 5


def _normalized(value):
    return value.strip().upper() if isinstance(value, str) else value


def _scoring_input(item):
    """The attributes the scoring engine reads, taken once per item instead of once per combination."""
    return SimpleNamespace(
        color_hex=item.color_hex,
        pattern=item.pattern,
        formality=DEFAULT_FORMALITY if item.formality is None else item.formality,
        last_worn_at=item.last_worn_at,
    )


def rank_outfits(items, top_n=MAX_RECOMMENDATIONS):
    """Return up to top_n (score, top, bottom, shoes) tuples, best first.

    Only CLEAN items whose category is TOP, BOTTOM or SHOES are used (both compared ignoring
    case and surrounding whitespace). Ties on score are broken by top, bottom and shoes id,
    ascending, so the same wardrobe always gives the same result. Combinations are scored
    lazily and only the best top_n are kept, never a list of every combination.
    """
    pools = {category: [] for category in GENERATED_CATEGORIES}
    for item in items:
        category = _normalized(item.category)
        if category in pools and _normalized(item.status) == "CLEAN":
            pools[category].append((item, _scoring_input(item)))

    candidates = (
        (score_outfit(top[1], bottom[1], shoes[1]), top[0], bottom[0], shoes[0])
        for top in pools["TOP"]
        for bottom in pools["BOTTOM"]
        for shoes in pools["SHOES"]
    )
    return heapq.nlargest(
        top_n,
        candidates,
        key=lambda candidate: (candidate[0], -candidate[1].id, -candidate[2].id, -candidate[3].id),
    )


def generate_outfits(items, top_n=MAX_RECOMMENDATIONS):
    """Return up to top_n outfit recommendations, best first (see README "Outfit generation").

    Each recommendation has the raw score, the item ids and items in TOP, BOTTOM, SHOES order,
    and the original top/bottom/shoes name and id fields.
    """
    return [
        {
            "score": score,
            "item_ids": [top.id, bottom.id, shoes.id],
            "items": [top, bottom, shoes],
            "top": top.name,
            "bottom": bottom.name,
            "shoes": shoes.name,
            "top_id": top.id,
            "bottom_id": bottom.id,
            "shoes_id": shoes.id,
        }
        for score, top, bottom, shoes in rank_outfits(items, top_n)
    ]
