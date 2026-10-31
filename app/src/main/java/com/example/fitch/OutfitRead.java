package com.example.fitch;

import java.util.List;

public class OutfitRead {
    private int id;
    private String outfit_name;
    private List<Integer> item_ids;
    private String created_at;

    public int getId() {
        return id;
    }

    public String getOutfitName() {
        return outfit_name;
    }

    public List<Integer> getItemIds() {
        return item_ids;
    }

    public String getCreatedAt() {
        return created_at;
    }
}
