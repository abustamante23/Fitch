def generate_outfits(items):
    tops = [item for item in items if item.category == "TOP" and item.status == "CLEAN"]
    bottoms = [item for item in items if item.category == "BOTTOM" and item.status == "CLEAN"]
    shoes = [item for item in items if item.category == "SHOES" and item.status == "CLEAN"]

    outfits = []
    for top in tops:
        for bottom in bottoms:
            for shoe in shoes:
                outfits.append({
                    "top": top.name,
                    "bottom": bottom.name,
                    "shoes": shoe.name
                })

    return outfits