package com.example.fitch;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;

import com.google.gson.Gson;

import org.junit.Test;

public class ClothingItemTest {

    @Test
    public void testGsonDeserializesImageUriCorrectly() {
        String json = "{" +
                "\"id\": 42," +
                "\"name\": \"Blue Jeans\"," +
                "\"category\": \"BOTTOM\"," +
                "\"primary_color\": \"Blue\"," +
                "\"pattern\": \"SOLID\"," +
                "\"formality\": 5," +
                "\"warmth\": 5," +
                "\"waterproof\": false," +
                "\"status\": \"CLEAN\"," +
                "\"image_uri\": \"/items/42/image?v=abc123\"" +
                "}";

        Gson gson = new Gson();
        ClothingItem item = gson.fromJson(json, ClothingItem.class);

        assertNotNull(item);
        assertEquals(42, item.getId());
        assertEquals("Blue Jeans", item.getItemName());
        assertEquals("/items/42/image?v=abc123", item.getImageUri());
    }
}
