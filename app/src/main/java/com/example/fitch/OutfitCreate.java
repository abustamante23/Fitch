package com.example.fitch;

import java.util.List;

public class OutfitCreate {
    private String outfit_name;
    private List<Integer> item_ids;

    public OutfitCreate(String outfit_name, List<Integer> item_ids) {
        this.outfit_name = outfit_name;
        this.item_ids = item_ids;
    }

    public String getOutfitName() {
        return outfit_name;
    }

    public List<Integer> getItemIds() {
        return item_ids;
    }
}
