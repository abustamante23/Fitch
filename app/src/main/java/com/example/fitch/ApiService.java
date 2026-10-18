package com.example.fitch;

import java.util.List;
import retrofit2.Call;
import retrofit2.http.Body;
import retrofit2.http.DELETE;
import retrofit2.http.GET;
import retrofit2.http.POST;
import retrofit2.http.PUT;
import retrofit2.http.Path;
import retrofit2.http.Query;

public interface ApiService {
    @GET("items")
    Call<List<ClothingItem>> getItems(@Query("status") String status);

    @POST("items")
    Call<ClothingItem> addItem(@Body ClothingItem item);

    @PUT("items/{id}")
    Call<ClothingItem> updateItem(@Path("id") int itemId, @Body ClothingItem item);

    @DELETE("items/{id}")
    Call<Void> deleteItem(@Path("id") int itemId);
}