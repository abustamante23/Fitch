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

    # Generate all candidates
    candidates = []
    for top in tops:
        for bottom in bottoms:
            for shoe in shoes:
                score = score_outfit(top, bottom, shoe)
                candidates.append({
                    "top": top.name,
                    "bottom": bottom.name,
                    "shoes": shoe.name,
                    "score": score,
                })

    # Sort by score descending (highest first)
    candidates.sort(key=lambda x: x["score"], reverse=True)

    # Return top N
    top_outfits = candidates[:top_n]
    
    # Remove scores from output if not requested
    if not include_scores:
        for outfit in top_outfits:
            del outfit["score"]
    
    return top_outfits