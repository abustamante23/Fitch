package com.example.fitch;

import com.google.gson.annotations.SerializedName;
import java.io.Serializable;
import java.util.List;

public class OutfitRecommendation implements Serializable {
    @SerializedName("score")
    private double score;

    @SerializedName("item_ids")
    private List<Integer> itemIds;

    @SerializedName("items")
    private List<ScoredOutfitItem> items;

    @SerializedName("top")
    private String top;

    @SerializedName("bottom")
    private String bottom;

    @SerializedName("shoes")
    private String shoes;

    @SerializedName("top_id")
    private Integer topId;

    @SerializedName("bottom_id")
    private Integer bottomId;

    @SerializedName("shoes_id")
    private Integer shoesId;

    public OutfitRecommendation() {
    }

    public double getScore() {
        return score;
    }

    public List<Integer> getItemIds() {
        return itemIds;
    }

    public List<ScoredOutfitItem> getItems() {
        return items;
    }

    public void setItems(List<ScoredOutfitItem> items) {
        this.items = items;
    }

    public String getTop() {
        return top;
    }

    public String getBottom() {
        return bottom;
    }

    public String getShoes() {
        return shoes;
    }

    public Integer getTopId() {
        return topId;
    }

    public Integer getBottomId() {
        return bottomId;
    }

    public Integer getShoesId() {
        return shoesId;
    }
}
