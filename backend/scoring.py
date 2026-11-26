"""
Outfit scoring system with color harmony, pattern, formality, and recency analysis.
"""
from typing import Tuple, List, Dict, Optional
import colorsys
from datetime import datetime, timedelta, timezone
from functools import lru_cache

# ==============================================================================
# COLOR CONVERSION & ANALYSIS
# ==============================================================================

@lru_cache(maxsize=1024)  # pure function of a short string; called 3 times per combination
def hex_to_hsl(hex_color: Optional[str]) -> Tuple[float, float, float]:
    """
    Convert hex color (#RRGGBB) to HSL (hue, saturation, lightness).
    
    Args:
        hex_color: Hex string like "#0A2342"
        
    Returns:
        Tuple of (hue [0-360], saturation [0-1], lightness [0-1])
    """
    if not hex_color:
        return (0, 0, 0.5)  # Unknown color (see backend/colors.py): same gray default as below
    hex_color = hex_color.lstrip('#').lower()
    if len(hex_color) != 6:
        return (0, 0, 0.5)  # Default to gray
    
    try:
        r = int(hex_color[0:2], 16) / 255.0
        g = int(hex_color[2:4], 16) / 255.0
        b = int(hex_color[4:6], 16) / 255.0
    except ValueError:
        return (0, 0, 0.5)
    
    # Convert RGB to HSV first (Python's colorsys uses HSV)
    h_hsv, s_hsv, v = colorsys.rgb_to_hsv(r, g, b)
    
    # Convert HSV to HSL manually
    # HSV -> RGB -> HSL is standard
    l = v * (1 - s_hsv / 2)
    if l == 0 or l == 1:
        s = 0
    else:
        s = (v - l) / min(l, 1 - l)
    
    h = h_hsv * 360  # Convert to degrees
    return (h, s, l)


def is_neutral(h: float, s: float, l: float) -> bool:
    """
    Classify a color as neutral based on saturation and lightness.
    
    Neutral if:
    - saturation < 0.15 (very gray-like), or
    - lightness < 0.15 (near black), or
    - lightness > 0.85 (near white)
    """
    return s < 0.15 or l < 0.15 or l > 0.85


def hue_distance(h1: float, h2: float) -> float:
    """
    Compute shortest angular distance between two hues (in degrees).
    Result in range [0, 180].
    """
    d = abs(h1 - h2)
    return min(d, 360 - d)


def score_color_harmony(top_hex: str, bottom_hex: str, shoes_hex: str) -> float:
    """
    Score color harmony for a top-bottom-shoes outfit.
    
    Scoring logic:
    - Bonus if items are neutral or use complementary/analogous hues
    - Penalty for awkward hue clashes or too many saturated colors
    - Bonus for good saturation control (mostly neutrals with 1 accent)
    
    Returns:
        float score (positive is good, negative is bad)
    """
    h_top, s_top, l_top = hex_to_hsl(top_hex)
    h_bot, s_bot, l_bot = hex_to_hsl(bottom_hex)
    h_shoe, s_shoe, l_shoe = hex_to_hsl(shoes_hex)
    
    neutral_top = is_neutral(h_top, s_top, l_top)
    neutral_bot = is_neutral(h_bot, s_bot, l_bot)
    neutral_shoe = is_neutral(h_shoe, s_shoe, l_shoe)
    
    score = 0.0
    
    # Count neutrals and saturated items
    neutrals_count = sum([neutral_top, neutral_bot, neutral_shoe])
    saturated_items = [(h_top, s_top), (h_bot, s_bot), (h_shoe, s_shoe)]
    high_sat_count = sum(1 for h, s in saturated_items if not is_neutral(h, s, 0.5) and s > 0.4)
    
    # --- Saturation control ---
    if neutrals_count == 3:
        # All neutral → boring but safe
        score += 5
    elif neutrals_count == 2:
        # One accent, two neutrals → very good
        score += 15
    elif neutrals_count == 1:
        # Two accents, one neutral → acceptable
        score += 8
    elif neutrals_count == 0:
        # All saturated
        if high_sat_count >= 3:
            # Three highly saturated colors → risky
            score -= 20
        else:
            # Moderate saturation across all → okay
            score += 2
    
    # --- Hue harmony analysis (only for non-neutrals) ---
    non_neutral_items = []
    if not neutral_top:
        non_neutral_items.append(("top", h_top, s_top))
    if not neutral_bot:
        non_neutral_items.append(("bottom", h_bot, s_bot))
    if not neutral_shoe:
        non_neutral_items.append(("shoe", h_shoe, s_shoe))
    
    if len(non_neutral_items) >= 2:
        for i in range(len(non_neutral_items)):
            for j in range(i + 1, len(non_neutral_items)):
                name1, h1, s1 = non_neutral_items[i]
                name2, h2, s2 = non_neutral_items[j]
                d = hue_distance(h1, h2)
                
                # Analogous: within ~35°
                if d <= 35:
                    score += 10
                # Complementary: ~180° apart
                elif abs(d - 180) <= 25:
                    score += 12
                # Triadic-ish: ~120° apart
                elif 100 <= d <= 130:
                    score += 8
                # Awkward clash zone: 55-85° with high saturation
                elif 55 <= d <= 85 and s1 > 0.4 and s2 > 0.4:
                    score -= 15
                # Other distances → slightly negative
                else:
                    score -= 3
    
    return score


# ==============================================================================
# PATTERN SCORING
# ==============================================================================

def score_pattern_harmony(top_pattern: str, bottom_pattern: str, shoe_pattern: str) -> float:
    """
    Score pattern harmony based on loudness and count.
    
    Loud patterns: PLAID, STRIPES, GEOMETRIC, FLORAL, GRAPHIC
    Quiet patterns: SOLID, DOTTED, SUBTLE
    
    Scoring:
    - Bonus if only one patterned item
    - Penalty if multiple loud patterns
    - Bonus if all solid or mostly solid
    """
    loud_patterns = {"PLAID", "STRIPES", "GEOMETRIC", "FLORAL", "GRAPHIC"}
    quiet_patterns = {"DOTTED", "SUBTLE", "HERRINGBONE"}
    
    patterns = [top_pattern, bottom_pattern, shoe_pattern]
    loud_count = sum(1 for p in patterns if p in loud_patterns)
    patterned_count = sum(1 for p in patterns if p != "SOLID")
    
    score = 0.0
    
    # All solid → great
    if patterned_count == 0:
        score += 20
    # Exactly one pattern → good
    elif patterned_count == 1:
        if loud_count == 1:
            score += 15
        else:
            score += 12
    # Two patterns
    elif patterned_count == 2:
        if loud_count == 2:
            score -= 15  # Two loud patterns = visual conflict
        elif loud_count == 1:
            score += 2   # One loud, one quiet = manageable
        else:
            score += 8   # Both quiet = fine
    # Three patterns
    else:
        if loud_count >= 2:
            score -= 20
        else:
            score -= 5
    
    return score


# ==============================================================================
# FORMALITY SCORING
# ==============================================================================

def score_formality_alignment(top_formality: int, bottom_formality: int, shoe_formality: int) -> float:
    """
    Score formality alignment (1-10 scale, where 10 is most formal).
    
    Penalty if shoe formality differs too much from top/bottom.
    """
    avg_formality = (top_formality + bottom_formality) / 2.0
    formality_gap = abs(shoe_formality - avg_formality)
    
    score = 0.0
    
    if formality_gap <= 2:
        # Shoes match well
        score += 10
    elif formality_gap <= 4:
        # Slight mismatch but tolerable
        score += 3
    else:
        # Major formality mismatch
        score -= 15
    
    return score


# ==============================================================================
# RECENCY SCORING
# ==============================================================================

def score_recency(top_last_worn: Optional[datetime], 
                  bottom_last_worn: Optional[datetime],
                  shoe_last_worn: Optional[datetime]) -> float:
    """
    Penalty if any item was worn very recently (same day).
    Bonus if items haven't been worn in a while.
    """
    # Naive UTC, like the stored last_worn_at values (datetime.utcnow() is deprecated).
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    score = 0.0
    
    for item_name, last_worn in [("top", top_last_worn), ("bottom", bottom_last_worn), ("shoe", shoe_last_worn)]:
        if last_worn is None:
            # Never worn → bonus (fresh item)
            score += 5
        else:
            days_ago = (now - last_worn).days
            if days_ago == 0:
                # Worn today → penalty
                score -= 20
            elif days_ago == 1:
                # Worn yesterday → small penalty
                score -= 8
            elif days_ago >= 14:
                # Not worn in 2+ weeks → bonus (variety)
                score += 10
            elif days_ago >= 7:
                # Not worn in a week → small bonus
                score += 5
    
    return score


# ==============================================================================
# COMBINED OUTFIT SCORING
# ==============================================================================

def score_outfit(top, bottom, shoes) -> float:
    """
    Compute total outfit score.
    
    Combines:
    - Color harmony (0-40 pts)
    - Pattern harmony (0-40 pts)
    - Formality alignment (0-20 pts)
    - Recency variety (0-20 pts)
    
    Returns:
        float score (higher is better)
    """
    color_score = score_color_harmony(top.color_hex, bottom.color_hex, shoes.color_hex)
    pattern_score = score_pattern_harmony(top.pattern, bottom.pattern, shoes.pattern)
    formality_score = score_formality_alignment(top.formality, bottom.formality, shoes.formality)
    recency_score = score_recency(top.last_worn_at, bottom.last_worn_at, shoes.last_worn_at)
    
    total = color_score + pattern_score + formality_score + recency_score
    return total


# ==============================================================================
# DEBUG / DETAIL SCORING
# ==============================================================================

def score_outfit_detailed(top, bottom, shoes) -> Dict[str, float]:
    """
    Return detailed breakdown of outfit scoring for debugging.
    """
    return {
        "color_harmony": score_color_harmony(top.color_hex, bottom.color_hex, shoes.color_hex),
        "pattern_harmony": score_pattern_harmony(top.pattern, bottom.pattern, shoes.pattern),
        "formality_alignment": score_formality_alignment(top.formality, bottom.formality, shoes.formality),
        "recency_variety": score_recency(top.last_worn_at, bottom.last_worn_at, shoes.last_worn_at),
        "total": score_outfit(top, bottom, shoes),
    }
