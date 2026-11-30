package com.example.fitch;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;

import com.google.gson.Gson;
import com.google.gson.reflect.TypeToken;

import org.junit.Test;

import java.lang.reflect.Type;
import java.util.List;

public class OutfitRecommendationTest {

    @Test
    public void testDeserializationOfOutfitRecommendationJson() {
        String json = "[\n" +
                "  {\n" +
                "    \"score\": 60.0,\n" +
                "    \"item_ids\": [12, 18, 25],\n" +
                "    \"items\": [\n" +
                "      {\n" +
                "        \"id\": 12,\n" +
                "        \"name\": \"White Tee\",\n" +
                "        \"category\": \"TOP\",\n" +
                "        \"primary_color\": \"White\",\n" +
                "        \"color_hex\": \"#FFFFFF\",\n" +
                "        \"pattern\": \"SOLID\",\n" +
                "        \"image_uri\": \"/items/12/image?v=3f2a9c1b\"\n" +
                "      },\n" +
                "      {\n" +
                "        \"id\": 18,\n" +
                "        \"name\": \"Black Jeans\",\n" +
                "        \"category\": \"BOTTOM\",\n" +
                "        \"primary_color\": \"black\",\n" +
                "        \"color_hex\": \"#000000\",\n" +
                "        \"pattern\": \"SOLID\",\n" +
                "        \"image_uri\": null\n" +
                "      },\n" +
                "      {\n" +
                "        \"id\": 25,\n" +
                "        \"name\": \"Boots\",\n" +
                "        \"category\": \"SHOES\",\n" +
                "        \"primary_color\": \"mauve\",\n" +
                "        \"color_hex\": null,\n" +
                "        \"pattern\": \"SOLID\",\n" +
                "        \"image_uri\": null\n" +
                "      }\n" +
                "    ],\n" +
                "    \"top\": \"White Tee\",\n" +
                "    \"bottom\": \"Black Jeans\",\n" +
                "    \"shoes\": \"Boots\",\n" +
                "    \"top_id\": 12,\n" +
                "    \"bottom_id\": 18,\n" +
                "    \"shoes_id\": 25\n" +
                "  }\n" +
                "]";

        Gson gson = new Gson();
        Type listType = new TypeToken<List<OutfitRecommendation>>() {}.getType();
        List<OutfitRecommendation> list = gson.fromJson(json, listType);

        assertNotNull(list);
        assertEquals(1, list.size());

        OutfitRecommendation rec = list.get(0);
        assertEquals(60.0, rec.getScore(), 0.001);
        assertNotNull(rec.getItems());
        assertEquals(3, rec.getItems().size());

        ScoredOutfitItem item1 = rec.getItems().get(0);
        assertEquals(12, item1.getId());
        assertEquals("White Tee", item1.getName());
        assertEquals("TOP", item1.getCategory());
        assertEquals("/items/12/image?v=3f2a9c1b", item1.getImageUri());
    }
}
