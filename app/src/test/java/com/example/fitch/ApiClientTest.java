package com.example.fitch;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

import org.junit.Before;
import org.junit.Test;

import retrofit2.Retrofit;

public class ApiClientTest {

    @Before
    public void setUp() {
        ApiClient.resetClient();
    }

    @Test
    public void testBaseUrlIsConfigured() {
        String baseUrl = ApiClient.getBaseUrl();
        assertNotNull("BASE_URL should not be null", baseUrl);
        assertTrue("BASE_URL should start with http:// or https://",
                baseUrl.startsWith("http://") || baseUrl.startsWith("https://"));
        assertTrue("BASE_URL should end with a trailing slash", baseUrl.endsWith("/"));
    }

    @Test
    public void testGetClientReturnsValidRetrofitInstance() {
        Retrofit retrofit = ApiClient.getClient(null);
        assertNotNull("Retrofit instance should not be null", retrofit);
        assertEquals("Retrofit base URL should match configured BASE_URL",
                ApiClient.getBaseUrl(), retrofit.baseUrl().toString());
    }

    @Test
    public void testGetAbsoluteUrlResolvesRelativePaths() {
        String relativeUri = "/items/42/image?v=123";
        String expectedUrl = ApiClient.getBaseUrl() + "items/42/image?v=123";
        assertEquals(expectedUrl, ApiClient.getAbsoluteUrl(relativeUri));
    }

    @Test
    public void testGetAbsoluteUrlPreservesFullUrls() {
        String fullUrl = "https://api.fitch.live/items/42/image?v=123";
        assertEquals(fullUrl, ApiClient.getAbsoluteUrl(fullUrl));
    }

    @Test
    public void testImageUploadResponseModel() {
        ImageUploadResponse response = new ImageUploadResponse(42, "/items/42/image?v=123");
        assertEquals(42, response.getItemId());
        assertEquals("/items/42/image?v=123", response.getImageUri());
    }
}
