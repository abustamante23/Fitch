package com.example.fitch;

import com.google.gson.annotations.SerializedName;
import java.io.Serializable;

public class ClothingItem implements Serializable {
    private int id;
    private String name;
    private String category;
    private String primary_color;
    private String pattern;
    private int formality;
    private int warmth;
    private boolean waterproof;
    private String status;
    private String created_at;

    @SerializedName("image_uri")
    private String imageUri;

    // Constructor for creating a new item (sent to backend)
    public ClothingItem(String name, String category, String primary_color, String pattern, int formality, int warmth, boolean waterproof) {
        this.name = name;
        this.category = category;
        this.primary_color = primary_color;
        this.pattern = pattern;
        this.formality = formality;
        this.warmth = warmth;
        this.waterproof = waterproof;
        this.status = "CLEAN";
        this.imageUri = "";
    }

    public void setImageUri(String uri) { this.imageUri = uri; }
    public String getImageUri() { return imageUri; }

    // Getters
    public int getId() { return id; }
    public String getItemName() { return name; } // Used in your adapter/search
    public String getCategory() { return category; }
    public String getPrimaryColor() { return primary_color; }
    public String getPattern() { return pattern; }
    public int getFormality() { return formality; }
    public int getWarmth() { return warmth; }
    public boolean isWaterproof() { return waterproof; }
    public String getStatus() { return status; }
}
