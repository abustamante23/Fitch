"""
Outfit generation engine with deterministic scoring.
"""
from .scoring import score_outfit


def generate_outfits(items, top_n=10, include_scores=False):
    """
    Generate outfit candidates and return top N by score.

    Args:
        items: List of ClothingItem objects
        top_n: Number of top-scoring outfits to return (default 10)
        include_scores: If True, include score breakdown in output

    Returns:
        List of top-scoring outfit dicts, sorted by score descending
    """
    tops = [item for item in items if item.category == "TOP" and item.status == "CLEAN"]
    bottoms = [item for item in items if item.category == "BOTTOM" and item.status == "CLEAN"]
    shoes = [item for item in items if item.category == "SHOES" and item.status == "CLEAN"]

    candidates = []
    for top in tops:
        for bottom in bottoms:
            for shoe in shoes:
                score = score_outfit(top, bottom, shoe)
                outfit = {
                    "top": top.name,
                    "bottom": bottom.name,
                    "shoes": shoe.name,
                    "top_id": top.id,
                    "bottom_id": bottom.id,
                    "shoes_id": shoe.id,
                    "item_ids": [top.id, bottom.id, shoe.id],
                    "score": score,
                }
                candidates.append(outfit)

    candidates.sort(key=lambda x: x["score"], reverse=True)

    top_outfits = candidates[:top_n]
    if not include_scores:
        for outfit in top_outfits:
            outfit.pop("score", None)

    return top_outfits