package com.example.fitch;

import com.google.gson.annotations.SerializedName;

public class ImageUploadResponse {
    @SerializedName("item_id")
    private int itemId;

    @SerializedName("image_uri")
    private String imageUri;

    public ImageUploadResponse() {
    }

    public ImageUploadResponse(int itemId, String imageUri) {
        this.itemId = itemId;
        this.imageUri = imageUri;
    }

    public int getItemId() {
        return itemId;
    }

    public String getImageUri() {
        return imageUri;
    }
}
