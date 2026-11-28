package com.example.fitch;

import com.google.gson.annotations.SerializedName;
import java.io.Serializable;

public class ScoredOutfitItem implements Serializable {
    @SerializedName("id")
    private int id;

    @SerializedName("name")
    private String name;

    @SerializedName("category")
    private String category;

    @SerializedName("primary_color")
    private String primaryColor;

    @SerializedName("color_hex")
    private String colorHex;

    @SerializedName("pattern")
    private String pattern;

    @SerializedName("image_uri")
    private String imageUri;

    public ScoredOutfitItem() {
    }

    public int getId() {
        return id;
    }

    public String getName() {
        return name;
    }

    public String getCategory() {
        return category;
    }

    public String getPrimaryColor() {
        return primaryColor;
    }

    public String getColorHex() {
        return colorHex;
    }

    public String getPattern() {
        return pattern;
    }

    public String getImageUri() {
        return imageUri;
    }

    public void setId(int id) {
        this.id = id;
    }

    public void setName(String name) {
        this.name = name;
    }

    public void setCategory(String category) {
        this.category = category;
    }

    public void setPrimaryColor(String primaryColor) {
        this.primaryColor = primaryColor;
    }

    public void setColorHex(String colorHex) {
        this.colorHex = colorHex;
    }

    public void setImageUri(String imageUri) {
        this.imageUri = imageUri;
    }
}
